"""PostgreSQL checkpointer lifecycle, explicit setup, and scoped request threads."""
from contextlib import contextmanager
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from .contracts import TenantContext
from .settings import Settings


def thread_id(tenant: TenantContext, conversation_id: UUID) -> str:
    # Unique execution ID prevents automatic resumption of a failed prior request.
    return f"{tenant.tenant_id}:{tenant.user_id}:{conversation_id}:{uuid4()}"


@contextmanager
def postgres_saver(settings: Settings):
    secret = settings.application_database_url
    if not secret or not secret.get_secret_value():
        raise RuntimeError("Application database required for checkpoints")
    url = make_url(secret.get_secret_value())
    if url.drivername != "postgresql+psycopg":
        raise ValueError("Checkpoint database must be PostgreSQL")
    dsn = url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(dsn, autocommit=True, prepare_threshold=0, row_factory=dict_row,
                         connect_timeout=5) as conn:
        serde = JsonPlusSerializer(pickle_fallback=False, allowed_json_modules=None,
                                   allowed_msgpack_modules=None)
        yield PostgresSaver(conn, serde=serde)


def main():
    with postgres_saver(Settings()) as saver:
        saver.setup()
    print("Checkpoint schema initialized")


if __name__ == "__main__":
    main()
