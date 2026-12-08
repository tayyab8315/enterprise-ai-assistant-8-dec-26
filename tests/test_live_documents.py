"""Disposable PostgreSQL/Qdrant integration; deterministic embeddings and LLM fixtures."""
import json
import os
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from enterprise_assistant.contracts import Intent, Question, WorkflowResult
from enterprise_assistant.database import application_engine
from enterprise_assistant.document_access import visible_documents, visible_chunks
from enterprise_assistant.document_index import VectorIndex
from enterprise_assistant.document_ingest import ingest, revoke
from enterprise_assistant.hybrid_workflow import HybridPlan, HybridReview, HybridWorkflow
from enterprise_assistant.identity import User, Role
from enterprise_assistant.llm_gateway import RequestBudget
from enterprise_assistant.prompts import load_prompts
from enterprise_assistant.provision import provision
from enterprise_assistant.rag_workflow import DocumentWorkflow, EvidenceAnswer, EvidenceReview
from enterprise_assistant.security import resolve_context
from enterprise_assistant.settings import Settings


class Embeddings:
    version = "a" * 64
    def encode(self, texts, **kwargs):
        return [[1.0, 0.0] for _ in texts]


class Gateway:
    def __init__(self):
        self.calls = []
        self.foreign_id = None
        self.reject = False
    def structured(self, **kwargs):
        schema = kwargs["schema"]
        payload = json.loads(kwargs["user"])
        self.calls.append(schema)
        if schema is EvidenceAnswer:
            assert all("CONFIDENTIAL" not in e["text"] for e in payload["evidence"])
            evidence = next(e for e in payload["evidence"] if "12 days" in e["text"])
            return EvidenceAnswer(sufficient=True, claims=[{"text":"12 days",
                "citations":[{"chunk_id":self.foreign_id or evidence["chunk_id"],"quote":"12 days"}]}])
        if schema is EvidenceReview:
            return EvidenceReview(approved=not self.reject)
        if schema is HybridPlan:
            return HybridPlan(mode="independent",requires_synthesis=False,
                database=task("database","Count staff"),documents=task("documents","Annual leave"),
                database_label="Records",document_label="Policy",unavailable_label="Unavailable",
                partial_label="Incomplete",synthesis_label="Combined")
        assert schema is HybridReview
        return HybridReview(approved=True)


def task(kind, text):
    return Intent(kind=kind,language="en",resolved_question=text,context_action="new")


def question(text):
    return Question(request_id=uuid4(),conversation_id=uuid4(),text=text)


def budget():
    return RequestBudget(12,60,50000,2000,24000)


@pytest.fixture
def live():
    url = os.getenv("CI_APPLICATION_DATABASE_URL")
    vector_url = os.getenv("CI_QDRANT_URL")
    if not url or not vector_url:
        pytest.skip("Disposable document services not configured")
    from qdrant_client import QdrantClient
    engine = application_engine(Settings(application_database_url=url))
    assert engine.url.database == "assistant_ci"
    client = QdrantClient(url=vector_url,timeout=10,check_compatibility=False)
    embeddings = Embeddings()
    index = VectorIndex(client, embeddings.version)
    collections = []
    try:
        with Session(engine) as db:
            suffix = uuid4().hex[:10]
            a, au = provision(db,"doc-a-"+suffix,"Alpha",suffix+"a@test.invalid",
                "fixture-password-12345","BUSINESS_DB_A_"+suffix.upper()+"_URL","mysql",
                ["chat:use","database:read","documents:read"])
            b, bu = provision(db,"doc-b-"+suffix,"Beta",suffix+"b@test.invalid",
                "fixture-password-12345","BUSINESS_DB_B_"+suffix.upper()+"_URL","mysql",
                ["chat:use","documents:read"])
            alpha,beta=resolve_context(db,au),resolve_context(db,bu)
            collections.extend([index.collection(alpha.document_index_id),index.collection(beta.document_index_id)])
            ar,br=db.get(User,au).role_id,db.get(User,bu).role_id
            hidden_role=Role(tenant_id=a,name="Restricted",permissions=["documents:read"])
            db.add(hidden_role)
            db.flush()
            public=ingest(db,tenant_id=a,role_ids=[ar],title="Leave.txt",
                data=b"Annual leave is 12 days.",embeddings=embeddings,index=index)
            hidden=ingest(db,tenant_id=a,role_ids=[hidden_role.id],title="Restricted.txt",
                data=b"CONFIDENTIAL 12 days.",embeddings=embeddings,index=index)
            foreign=ingest(db,tenant_id=b,role_ids=[br],title="Other.txt",
                data=b"CONFIDENTIAL 99 days.",embeddings=embeddings,index=index)
            db.commit()
            yield db,engine,alpha,beta,index,embeddings,public,hidden,foreign
    finally:
        for name in collections:
            if client.collection_exists(name):
                client.delete_collection(name)
        client.close()
        engine.dispose()


def test_live_vectors_and_document_acl(live):
    db,engine,alpha,beta,index,embeddings,public,hidden,foreign=live
    docs=visible_documents(db,alpha)
    assert [d.id for d in docs]==[public]
    chunks=visible_chunks(db,alpha,docs)
    foreign_chunks=visible_chunks(db,beta,visible_documents(db,beta))
    assert index.search(alpha.document_index_id,[public],[1.0,0.0])==(str(chunks[0].id),)
    assert not index.search(alpha.document_index_id,[foreign],[1.0,0.0])
    gateway=Gateway()
    rag=DocumentWorkflow(embeddings,index,gateway,load_prompts(),enabled=True)
    q=question("Annual leave")
    i=task("documents",q.text)
    result=rag.run(db,budget(),q,i,alpha)
    assert result.status=="ok" and result.evidence_refs==(str(chunks[0].id),)
    assert "Leave" in result.answer and "12 days" in result.answer
    gateway.foreign_id=foreign_chunks[0].id
    result=rag.run(db,budget(),q,i,alpha)
    assert result.error_code=="invalid_document_citation" and not result.evidence_refs
    gateway.foreign_id=None
    gateway.reject=True
    assert rag.run(db,budget(),q,i,alpha).error_code=="document_answer_unverified"
    revoke(db,alpha.tenant_id,public)
    db.commit()
    assert rag.run(db,budget(),q,i,alpha).error_code=="no_authorized_documents"


def test_live_document_branch_in_hybrid(live):
    db,engine,alpha,beta,index,embeddings,public,hidden,foreign=live
    class SQLFixture:
        def run(self,*args):
            return WorkflowResult(status="ok",answer="Total: 2",data_columns=("total",),
                data_rows=((2,),),semantic_review="model_approved")
    gateway=Gateway()
    rag=DocumentWorkflow(embeddings,index,gateway,load_prompts(),enabled=True)
    hybrid=HybridWorkflow(SQLFixture(),rag,gateway,load_prompts(),
        session_factory=lambda: Session(engine))
    q=question("Count staff and annual leave")
    result=hybrid.run(db,budget(),q,task("hybrid",q.text),alpha)
    assert result.status=="ok" and result.data_rows==((2,),) and result.evidence_refs
    assert "12 days" in result.answer
    revoke(db,alpha.tenant_id,public)
    db.commit()
    result=hybrid.run(db,budget(),q,task("hybrid",q.text),alpha)
    assert result.status=="partial" and result.data_rows==((2,),) and not result.evidence_refs
