"""Live role ACL and authoritative chunk loading."""
from sqlalchemy import select

from .document_models import Document, DocumentChunk, DocumentGrant
from .identity import User
from .security import AuthorizationFailed, require_permission, resolve_context


def visible_documents(db, tenant):
    if resolve_context(db, tenant.user_id) != tenant:
        raise AuthorizationFailed()
    require_permission(tenant, "documents:read")
    user = db.get(User, tenant.user_id, populate_existing=True)
    statement = select(Document).join(DocumentGrant, (DocumentGrant.document_id == Document.id) &
        (DocumentGrant.tenant_id == Document.tenant_id)).where(
        Document.tenant_id == tenant.tenant_id, Document.index_id == tenant.document_index_id,
        Document.active.is_(True), DocumentGrant.role_id == user.role_id
    ).order_by(Document.id).execution_options(populate_existing=True)
    return tuple(db.scalars(statement))


def document_scope(db, tenant):
    return tuple((str(d.id), d.content_hash, d.embedding_version) for d in visible_documents(db, tenant))


def visible_chunks(db, tenant, documents, *, max_chunks=5000):
    current = visible_documents(db, tenant)
    current_keys = {(d.id, d.content_hash, d.embedding_version) for d in current}
    if any((d.id, d.content_hash, d.embedding_version) not in current_keys for d in documents):
        raise AuthorizationFailed()
    ids = [d.id for d in documents]
    if not ids:
        return ()
    from .document_parser import DocumentFailure
    rows = tuple(db.scalars(select(DocumentChunk).where(DocumentChunk.tenant_id == tenant.tenant_id,
        DocumentChunk.document_id.in_(ids)).order_by(DocumentChunk.document_id, DocumentChunk.ordinal)
        .limit(max_chunks + 1).execution_options(populate_existing=True)))
    if len(rows) > max_chunks:
        raise DocumentFailure("retrieval_corpus_limit")
    return rows
