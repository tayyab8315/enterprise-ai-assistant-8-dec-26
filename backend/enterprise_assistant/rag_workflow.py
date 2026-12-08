"""Hybrid retrieval with authoritative text and validated evidence."""
from collections import Counter
import json
import re
import unicodedata
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy.exc import SQLAlchemyError

from .contracts import IntentKind, StrictModel, WorkflowResult
from .document_access import visible_documents, visible_chunks, document_scope
from .document_parser import DocumentFailure
from .llm_gateway import ModelFailure
from .security import AuthorizationFailed
from .sql_workflow import md


class Citation(StrictModel):
    chunk_id: UUID
    quote: str = Field(min_length=1, max_length=900)


class Claim(StrictModel):
    text: str = Field(min_length=1, max_length=1200)
    citations: tuple[Citation, ...] = Field(min_length=1, max_length=5)


class EvidenceAnswer(StrictModel):
    sufficient: bool
    claims: tuple[Claim, ...] = Field(default=(), max_length=12)
    recovery_query: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def consistency(self):
        if self.sufficient != bool(self.claims) or (self.sufficient and self.recovery_query is not None):
            raise ValueError("Inconsistent evidence response")
        return self


class EvidenceReview(StrictModel):
    approved: bool


def terms(text):
    words = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold(), flags=re.UNICODE)
    return set(words) | {f"#{w[i:i+3]}" for w in words for i in range(len(w)-2)}


def hybrid_rank(query, chunks, dense_ids, *, limit):
    indexed = {str(c.id): c for c in chunks}
    dense = list(dict.fromkeys(str(i) for i in dense_ids if str(i) in indexed))
    query_terms = terms(query)
    lexical = []
    for cid, chunk in indexed.items():
        common = len(query_terms & terms(chunk.text))
        if common:
            lexical.append((common / max(1, len(query_terms)), cid))
    lexical.sort(key=lambda x: (-x[0], x[1]))
    score = Counter()
    for rank, cid in enumerate(dense, 1):
        score[cid] += 1 / (60 + rank)
    for rank, (_, cid) in enumerate(lexical[:max(limit * 4, 30)], 1):
        score[cid] += 1 / (60 + rank)
    return tuple(indexed[cid] for cid in sorted(score, key=lambda c: (-score[c], c))[:limit])


def validate_citations(answer, chunks):
    indexed = {c.id: c for c in chunks}
    for claim in answer.claims:
        for citation in claim.citations:
            chunk = indexed.get(citation.chunk_id)
            if chunk is None or citation.quote not in chunk.text:
                raise DocumentFailure("invalid_document_citation")


def format_answer(answer, chunks, documents):
    indexed = {c.id: c for c in chunks}
    refs = {}
    lines = []
    for claim in answer.claims:
        numbers = []
        for citation in claim.citations:
            if citation.chunk_id not in refs:
                refs[citation.chunk_id] = len(refs) + 1
            if refs[citation.chunk_id] not in numbers:
                numbers.append(refs[citation.chunk_id])
        lines.append(md(claim.text) + " " + " ".join(f"[{n}]" for n in numbers))
    sources = []
    for cid, number in refs.items():
        chunk = indexed[cid]
        sources.append(f"[{number}] {md(documents[chunk.document_id].title)} — {md(chunk.location)}")
    return "\n\n".join(lines + ["\n".join(sources)]), tuple(str(cid) for cid in refs)


class DocumentWorkflow:
    def __init__(self, embeddings, index, gateway, prompts, *, enabled=False, max_chunks=5000, top_k=8):
        self.embeddings, self.index, self.gateway, self.prompts = embeddings, index, gateway, prompts
        self.enabled, self.max_chunks, self.top_k = enabled, max_chunks, top_k

    def handlers(self, db, budget):
        return {IntentKind.DOCUMENTS: lambda q, i, t: self.run(db, budget, q, i, t)}

    def run(self, db, budget, question, intent, tenant):
        try:
            docs = visible_documents(db, tenant)
            if not docs:
                return WorkflowResult(status="unavailable", error_code="no_authorized_documents")
            if not self.enabled or self.embeddings is None or self.index is None:
                return WorkflowResult(status="unavailable", error_code="document_model_not_configured_or_approved")
            scope = tuple((str(d.id), d.content_hash, d.embedding_version) for d in docs)
            if document_scope(db, tenant) != scope:
                raise AuthorizationFailed()
            if any(d.embedding_version != self.embeddings.version for d in docs):
                return WorkflowResult(status="unavailable", error_code="document_reindex_required")
            chunks = visible_chunks(db, tenant, docs, max_chunks=self.max_chunks)
            if not chunks:
                return WorkflowResult(status="unavailable", error_code="document_text_unavailable")
            doc_map = {d.id: d for d in docs}
            search_query = intent.resolved_question
            for attempt in range(2):
                if budget.remaining <= 0:
                    raise ModelFailure("request_deadline_exceeded")
                vector = self.embeddings.encode([search_query], query=True)[0]
                dense = self.index.search(tenant.document_index_id, list(doc_map), vector,
                                          limit=min(100, self.top_k * (4 + attempt)))
                selected = hybrid_rank(search_query + "\n" + question.text, chunks, dense,
                                       limit=min(20, self.top_k * (attempt + 1)))
                if not selected:
                    if attempt == 0:
                        search_query = question.text
                        continue
                    return WorkflowResult(status="unavailable", error_code="document_evidence_insufficient")
                if document_scope(db, tenant) != scope:
                    raise AuthorizationFailed()
                evidence = [{"chunk_id": str(c.id), "document": doc_map[c.document_id].title,
                             "location": c.location, "text": c.text} for c in selected]
                payload = {"question": question.text, "intent": intent.model_dump(mode="json"), "evidence": evidence}
                answer = self.gateway.structured(system=self.prompts.rag_answer,
                    user=json.dumps(payload, ensure_ascii=False), schema=EvidenceAnswer, budget=budget)
                if document_scope(db, tenant) != scope:
                    raise AuthorizationFailed()
                if not answer.sufficient:
                    if attempt == 0:
                        search_query = answer.recovery_query or (intent.resolved_question + "\n" + question.text)
                        continue
                    return WorkflowResult(status="unavailable", error_code="document_evidence_insufficient")
                validate_citations(answer, selected)
                review = self.gateway.structured(system=self.prompts.rag_review,
                    user=json.dumps({**payload, "answer": answer.model_dump(mode="json")}, ensure_ascii=False),
                    schema=EvidenceReview, budget=budget)
                if document_scope(db, tenant) != scope:
                    raise AuthorizationFailed()
                if not review.approved:
                    return WorkflowResult(status="unavailable", error_code="document_answer_unverified")
                text, refs = format_answer(answer, selected, doc_map)
                return WorkflowResult(status="ok", answer=text, evidence_refs=refs,
                                      semantic_review="model_approved")
            return WorkflowResult(status="unavailable", error_code="document_evidence_insufficient")
        except AuthorizationFailed:
            return WorkflowResult(status="access_denied", error_code="document_authorization_failed")
        except DocumentFailure as exc:
            return WorkflowResult(status="unavailable", error_code=exc.code)
        except SQLAlchemyError:
            return WorkflowResult(status="unavailable", error_code="document_storage_unavailable")
        except ModelFailure as exc:
            return WorkflowResult(status="error", error_code=exc.code)
