"""Trusted operator CLI. Ingestion is not exposed to untrusted HTTP uploads."""
import argparse
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import application_engine
from .document_index import LocalEmbeddings, VectorIndex
from .document_models import Document, DocumentChunk, DocumentGrant
from .document_parser import MAX_BYTES, DocumentFailure, chunk_sections, parse_document
from .identity import Role, TenantResources
from .settings import Settings


def ingest(db, *, tenant_id, role_ids, title, data, embeddings, index, ocr=False, ocr_language="eng"):
    resources = db.get(TenantResources, tenant_id)
    allowed = set(db.scalars(select(Role.id).where(Role.tenant_id == tenant_id, Role.id.in_(role_ids))))
    if resources is None or not role_ids or allowed != set(role_ids):
        raise DocumentFailure("invalid_document_acl")
    if not title or len(title) > 255 or any(ord(c) < 32 for c in title):
        raise DocumentFailure("invalid_document_title")
    chunks = chunk_sections(parse_document(title, data, ocr=ocr, ocr_language=ocr_language))
    doc_id = uuid4()
    db.add(Document(id=doc_id, tenant_id=tenant_id, index_id=resources.document_index_id,
                    title=title, content_hash=sha256(data).hexdigest(),
                    embedding_version=embeddings.version, active=False))
    db.flush()
    ids = []
    for ordinal, chunk in enumerate(chunks):
        cid = uuid4()
        ids.append(cid)
        db.add(DocumentChunk(id=cid, tenant_id=tenant_id, document_id=doc_id, ordinal=ordinal,
                             location=chunk.location, text=chunk.text))
    for role_id in allowed:
        db.add(DocumentGrant(tenant_id=tenant_id, document_id=doc_id, role_id=role_id))
    db.flush()
    for start in range(0, len(chunks), 64):
        batch = chunks[start:start+64]
        vectors = embeddings.encode([c.text for c in batch])
        index.add(resources.document_index_id, doc_id, ids[start:start+64], vectors)
    db.get(Document, doc_id).active = True
    db.flush()
    # Caller commits. Orphan vectors on failed commit are never authoritative.
    return doc_id


def revoke(db, tenant_id, document_id):
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.tenant_id == tenant_id))
    if doc is None:
        raise DocumentFailure("document_not_found")
    doc.active = False
    db.flush()


def create_components(settings):
    from qdrant_client import QdrantClient
    if not settings.qdrant_url:
        raise DocumentFailure("vector_index_not_configured")
    embeddings = LocalEmbeddings(settings.embedding_model_path, settings.embedding_model_version,
        query_prefix=settings.embedding_query_prefix, passage_prefix=settings.embedding_passage_prefix)
    client = QdrantClient(url=settings.qdrant_url,
        api_key=settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None, timeout=10)
    return embeddings, VectorIndex(client, embeddings.version)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    add = sub.add_parser("ingest")
    add.add_argument("file", type=Path)
    add.add_argument("--tenant", type=UUID, required=True)
    add.add_argument("--role", type=UUID, action="append", required=True)
    add.add_argument("--ocr", action="store_true")
    add.add_argument("--ocr-language", default="eng")
    remove = sub.add_parser("revoke")
    remove.add_argument("--tenant", type=UUID, required=True)
    remove.add_argument("--document", type=UUID, required=True)
    args = parser.parse_args()
    settings = Settings()
    engine = application_engine(settings)
    if engine is None:
        parser.error("Application database not configured")
    try:
        with Session(engine) as db:
            if args.action == "revoke":
                revoke(db, args.tenant, args.document)
                db.commit()
                print("Document revoked")
            else:
                with args.file.open("rb") as stream:
                    data = stream.read(MAX_BYTES + 1)
                embeddings, index = create_components(settings)
                try:
                    doc_id = ingest(db, tenant_id=args.tenant, role_ids=args.role,
                        title=args.file.name, data=data, embeddings=embeddings, index=index,
                        ocr=args.ocr, ocr_language=args.ocr_language)
                    db.commit()
                    print(f"Document indexed: {doc_id}")
                finally:
                    index.client.close()
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
