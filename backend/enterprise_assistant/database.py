from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from .settings import Settings


def application_engine(settings: Settings) -> Engine | None:
    secret = settings.application_database_url
    if secret is None or not secret.get_secret_value():
        return None
    url = make_url(secret.get_secret_value())
    if url.drivername != "postgresql+psycopg":
        raise ValueError("APPLICATION_DATABASE_URL must use postgresql+psycopg")
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5,
                         pool_timeout=5, connect_args={"connect_timeout": 5})


def session_factory(engine: Engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


def sessions(factory) -> Iterator[Session]:
    with factory() as session:
        yield session
