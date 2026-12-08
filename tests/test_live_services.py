"""Opt-in service tests; never point these at a production database."""
import os
from uuid import uuid4
import pytest
from sqlalchemy import inspect, text
from fastapi import HTTPException
from enterprise_assistant.settings import Settings
from enterprise_assistant.database import application_engine
from enterprise_assistant.checkpoints import postgres_saver
from enterprise_assistant.rate_limit import RateLimiter

def test_postgresql_migrations_and_checkpoint_tables():
    url = os.getenv("CI_APPLICATION_DATABASE_URL")
    if not url:
        pytest.skip("Disposable PostgreSQL not configured")
    settings = Settings(application_database_url=url)
    engine = application_engine(settings)
    try:
        with engine.connect() as conn:
            names = set(inspect(conn).get_table_names())
            assert {"tenants","users","conversations","documents","operation_events","checkpoints"} <= names
            assert conn.execute(text("SELECT 1")).scalar_one() == 1
        with postgres_saver(settings) as saver:
            assert saver.get_tuple({"configurable":{"thread_id":str(uuid4())}}) is None
    finally:
        engine.dispose()

def test_live_redis_atomic_limits():
    url = os.getenv("CI_REDIS_URL")
    if not url:
        pytest.skip("Disposable Redis not configured")
    from redis import Redis
    client = Redis.from_url(url, socket_timeout=2)
    try:
        limiter = RateLimiter(client,str(uuid4()))
        subject = str(uuid4())
        limiter.check("integration",subject,2,seconds=10)
        limiter.check("integration",subject,2,seconds=10)
        with pytest.raises(HTTPException) as exc:
            limiter.check("integration",subject,2,seconds=10)
        assert exc.value.status_code == 429
    finally:
        client.close()


def test_live_redis_concurrency_slots():
    url = os.getenv("CI_REDIS_URL")
    if not url:
        pytest.skip("Disposable Redis not configured")
    from redis import Redis
    from enterprise_assistant.rate_limit import concurrency_slot
    client = Redis.from_url(url, socket_timeout=2)
    try:
        limiter = RateLimiter(client,str(uuid4()))
        subject = str(uuid4())
        with concurrency_slot(limiter,"integration",subject,1,10):
            with pytest.raises(HTTPException) as exc:
                with concurrency_slot(limiter,"integration",subject,1,10):
                    pass
            assert exc.value.status_code == 429
        with concurrency_slot(limiter,"integration",subject,1,10):
            pass
    finally:
        client.close()
