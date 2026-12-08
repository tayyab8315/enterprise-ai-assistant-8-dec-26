import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from enterprise_assistant import document_models
from enterprise_assistant.document_access import visible_documents, visible_chunks
from enterprise_assistant.document_ingest import ingest, revoke
from enterprise_assistant.document_parser import DocumentFailure
from enterprise_assistant.identity import Base, Role
from enterprise_assistant.provision import provision
from enterprise_assistant.security import resolve_context


class Embeddings:
    version = "a" * 64
    def encode(self, texts, **kwargs):
        return [[1.0, 0.0] for _ in texts]


class Index:
    def add(self, *args):
        pass


def test_ingest_role_scope_and_revoke():
    engine = create_engine("sqlite://")
    @event.listens_for(engine, "connect")
    def fk_on(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        a, au = provision(db, "alpha", "Alpha", "alpha@example.test", "test-password-123",
                          "BUSINESS_DB_ALPHA_URL", "mysql", ["documents:read"])
        b, bu = provision(db, "beta", "Beta", "beta@example.test", "test-password-123",
                          "BUSINESS_DB_BETA_URL", "mysql", ["documents:read"])
        ar = db.scalar(select(Role).where(Role.tenant_id == a)).id
        br = db.scalar(select(Role).where(Role.tenant_id == b)).id
        with pytest.raises(DocumentFailure, match="invalid_document_acl"):
            ingest(db, tenant_id=a, role_ids=[br], title="test.txt", data=b"Private",
                   embeddings=Embeddings(), index=Index())
        doc_id = ingest(db, tenant_id=a, role_ids=[ar], title="test.txt", data=b"Private",
                       embeddings=Embeddings(), index=Index())
        db.commit()
        alpha, beta = resolve_context(db, au), resolve_context(db, bu)
        docs = visible_documents(db, alpha)
        assert [d.id for d in docs] == [doc_id]
        assert visible_chunks(db, alpha, docs)[0].text == "Private"
        assert visible_documents(db, beta) == ()
        revoke(db, a, doc_id)
        db.commit()
        assert visible_documents(db, alpha) == ()
    engine.dispose()
