# Phase 8 — Document intelligence

Install optional dependencies: python -m pip install -e '.[dev,rag]'. Run alembic upgrade head against application PostgreSQL. Configure a private Qdrant server and trusted local multilingual SentenceTransformer model with QDRANT_URL, QDRANT_API_KEY, EMBEDDING_MODEL_PATH, EMBEDDING_MODEL_VERSION. Change the version whenever model weights/configuration change; query/passage prefixes also determine index version. Local model loading disables remote code. Test model multilingual quality and token limits: character chunks can exceed model token limits.

## Trusted operator ingestion

```bash
python -m enterprise_assistant.document_ingest ingest data/policy.pdf --tenant TENANT_UUID --role ROLE_UUID
python -m enterprise_assistant.document_ingest revoke --tenant TENANT_UUID --document DOCUMENT_UUID
```

Use --ocr --ocr-language eng+urd for scanned pages with installed Tesseract language data. Review PyMuPDF licensing before deployment. PDF pages with little text require explicit OCR; mixed image/text pages and blank pages require review. PDF page numbers, DOCX paragraph/table block indices, XLSX sheet/row locations, CSV logical records and TXT line numbers are source-derived. Complex DOCX layout, headers, images and footnotes are not exhaustively parsed. XLSX formulas are indexed as formula text, not evaluated values. Size/expansion/page/text/chunk limits apply. Trusted operator parser only, not a hostile upload sandbox.

PostgreSQL is authoritative for exact chunks and role grants. Qdrant stores embeddings and document IDs, not plaintext, but vectors are still sensitive. Tenant index and embedding version isolate collections. A document becomes visible after vector indexing and application commit. Revocation hides documents from new retrievals; physical deletion and orphan cleanup are pending.

## Retrieval

RAG_ENABLE_EXTERNAL_CONTEXT is false by default. Enable only when configured external model providers are approved to receive authorized excerpts. Dense Qdrant search is filtered by visible document IDs; authoritative chunks are loaded from PostgreSQL. Unicode word/trigram lexical scoring and reciprocal rank fusion provide initial hybrid retrieval and reranking, not a learned cross-encoder. An insufficient result can trigger one expanded retrieval with a focused query. Corpora beyond RAG_MAX_CHUNKS fail closed; scalable lexical indexing remains pending.

Every answer claim must cite a retrieved chunk and exact source quote. The server derives the title/location; the model cannot invent a page number. An independent model reviews entailment, completeness and current language. Exact quote validation alone is not proof of entailment. ACL scope is checked before and after provider calls and included in conversation memory scope. Prior retrieved answers are not used as current evidence. In-flight disclosure cannot be revoked retroactively. Unverified or insufficient evidence returns a controlled status rather than fabricated content.

No public chat/upload API yet. Live model, Qdrant, PostgreSQL, OCR, scalable retrieval, parser sandboxing, retention and end-to-end acceptance remain pending. Fixture tests do not establish real-model accuracy.
