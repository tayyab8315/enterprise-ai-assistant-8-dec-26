from types import SimpleNamespace
from uuid import uuid4

import pytest

from enterprise_assistant.document_parser import DocumentFailure
from enterprise_assistant.rag_workflow import EvidenceAnswer, hybrid_rank, validate_citations, format_answer


def fixtures():
    doc = SimpleNamespace(id=uuid4(), title="Policy.pdf")
    a = SimpleNamespace(id=uuid4(), document_id=doc.id, location="page 2", text="Annual leave is 12 days.")
    b = SimpleNamespace(id=uuid4(), document_id=doc.id, location="page 3", text="Office opens at nine.")
    return doc, a, b


def test_foreign_vector_ids_never_become_evidence():
    doc, a, b = fixtures()
    foreign = uuid4()
    ranked = hybrid_rank("annual leave", (a,b), [str(foreign), str(a.id)], limit=2)
    assert ranked[0] == a
    assert all(c.id != foreign for c in ranked)


def test_exact_citation_and_authoritative_location():
    doc, a, b = fixtures()
    answer = EvidenceAnswer(sufficient=True, claims=[{"text": "12 days", "citations": [
        {"chunk_id": a.id, "quote": "12 days"}]}])
    validate_citations(answer, (a,b))
    text, refs = format_answer(answer, (a,b), {doc.id: doc})
    assert "Policy.pdf" in text and "page 2" in text
    assert refs == (str(a.id),)


@pytest.mark.parametrize("wrong_id", [True, False])
def test_fabricated_quote_or_citation_rejected(wrong_id):
    doc, a, b = fixtures()
    answer = EvidenceAnswer(sufficient=True, claims=[{"text": "99 days", "citations": [
        {"chunk_id": uuid4() if wrong_id else a.id, "quote": "99 days"}]}])
    with pytest.raises(DocumentFailure, match="invalid_document_citation"):
        validate_citations(answer, (a,b))


def test_insufficient_evidence_cannot_include_claims():
    with pytest.raises(ValueError):
        EvidenceAnswer(sufficient=False, claims=[{"text": "invented", "citations": [
            {"chunk_id": uuid4(), "quote": "invented"}]}])
