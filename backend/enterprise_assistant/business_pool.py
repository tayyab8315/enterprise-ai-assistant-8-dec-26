"""Bounded tenant-specific engine registry. No credentials are returned to callers."""
from collections import OrderedDict
from threading import RLock

from sqlalchemy import create_engine, event
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .contracts import TenantContext
from .business_policy import live_role
from .resources import ResourceUnavailable, resolve_database_url


class BusinessPools:
    def __init__(self, *, max_pools: int = 32, pool_size: int = 3, engine_factory=create_engine):
        if max_pools < 1 or pool_size < 1:
            raise ValueError("Invalid pool limits")
        self._max = max_pools
        self._size = pool_size
        self._factory = engine_factory
        self._engines = OrderedDict()
        self._lock = RLock()

    def _get(self, db: Session, context: TenantContext):
        live_role(db, context)
        url = resolve_database_url(db, context)
        key = (context.tenant_id, context.database_id)
        with self._lock:
            existing = self._engines.get(key)
            if existing is not None and existing.url == url:
                self._engines.move_to_end(key)
                return existing
            try:
                engine = self._factory(url, pool_pre_ping=True, pool_size=self._size,
                    max_overflow=0, pool_timeout=5, pool_recycle=900,
                    hide_parameters=True, connect_args={"connect_timeout": 5,
                    "read_timeout": 15, "write_timeout": 15})
            except (SQLAlchemyError, ImportError, ValueError):
                raise ResourceUnavailable("Business connection unavailable") from None

            @event.listens_for(engine, "connect")
            def set_read_only(connection, _record):
                cursor = connection.cursor()
                try:
                    cursor.execute("SET SESSION TRANSACTION READ ONLY")
                    connection.commit()
                finally:
                    cursor.close()

            if existing is not None:
                existing.dispose()
            self._engines[key] = engine
            self._engines.move_to_end(key)
            while len(self._engines) > self._max:
                _, old = self._engines.popitem(last=False)
                old.dispose()
            return engine

    def connect(self, db: Session, context: TenantContext):
        """Trusted internal use only. Never expose a raw connection to an LLM."""
        try:
            return self._get(db, context).connect()
        except SQLAlchemyError:
            raise ResourceUnavailable("Business connection unavailable") from None

    def close(self):
        with self._lock:
            for engine in self._engines.values():
                engine.dispose()
            self._engines.clear()
