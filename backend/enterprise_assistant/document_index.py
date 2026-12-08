"""Local multilingual embeddings and Qdrant dense index; no text in vector payload."""
from hashlib import sha256
from threading import RLock
import math

from .document_parser import DocumentFailure


class LocalEmbeddings:
    def __init__(self, model_path, version, *, query_prefix="", passage_prefix=""):
        if not model_path or not version:
            raise DocumentFailure("embedding_not_configured")
        self.version = sha256((version + "\n" + query_prefix + "\n" + passage_prefix).encode()).hexdigest()
        self.model_path = model_path
        self.query_prefix, self.passage_prefix = query_prefix, passage_prefix
        self._model = None
        self._lock = RLock()

    def encode(self, texts, *, query=False):
        with self._lock:
            try:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer
                    self._model = SentenceTransformer(self.model_path, trust_remote_code=False,
                                                      local_files_only=True)
                prefix = self.query_prefix if query else self.passage_prefix
                vectors = self._model.encode([prefix + t for t in texts], normalize_embeddings=True,
                                             show_progress_bar=False, batch_size=16).tolist()
                if len(vectors) != len(texts) or any(not v or not all(math.isfinite(x) for x in v) for v in vectors):
                    raise ValueError("Invalid embeddings")
                return vectors
            except Exception:
                raise DocumentFailure("embedding_failed") from None


class VectorIndex:
    def __init__(self, client, embedding_version):
        self.client = client
        self.version = embedding_version

    def collection(self, index_id):
        return f"docs_{index_id.hex}_{self.version[:24]}"

    def add(self, index_id, document_id, ids, vectors):
        from qdrant_client import models
        name = self.collection(index_id)
        if not ids or len(ids) != len(vectors):
            raise DocumentFailure("invalid_vector_batch")
        try:
            if not self.client.collection_exists(name):
                self.client.create_collection(name, vectors_config=models.VectorParams(
                    size=len(vectors[0]), distance=models.Distance.COSINE))
            for start in range(0, len(ids), 64):
                points = [models.PointStruct(id=str(i), vector=v,
                    payload={"document_id": str(document_id)}) for i, v in zip(ids[start:start+64], vectors[start:start+64])]
                self.client.upsert(name, points=points, wait=True)
        except Exception:
            raise DocumentFailure("vector_index_write_failed") from None

    def search(self, index_id, document_ids, vector, *, limit=30):
        from qdrant_client import models
        if not document_ids:
            return ()
        try:
            query_filter = models.Filter(must=[models.FieldCondition(key="document_id",
                match=models.MatchAny(any=[str(i) for i in document_ids]))])
            response = self.client.query_points(self.collection(index_id), query=vector,
                query_filter=query_filter, limit=limit, with_payload=False, with_vectors=False)
            return tuple(str(p.id) for p in response.points)
        except Exception:
            raise DocumentFailure("vector_index_unavailable") from None
