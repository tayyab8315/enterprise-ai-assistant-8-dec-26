"""Discover authorized schema without sampling business records."""
from collections import OrderedDict
from hashlib import sha256
from threading import RLock
from time import monotonic

from pydantic import Field
from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .business_policy import Definition, Grant, load_definitions, load_grants
from .contracts import StrictModel, TenantContext
from .resources import ResourceUnavailable, resolve_database_url
from .security import AuthorizationFailed


class ColumnInfo(StrictModel):
    name: str
    data_type: str
    nullable: bool


class Relationship(StrictModel):
    columns: tuple[str, ...]
    target_table: str
    target_columns: tuple[str, ...]


class TableInfo(StrictModel):
    name: str
    columns: tuple[ColumnInfo, ...]
    primary_key: tuple[str, ...] = ()
    foreign_keys: tuple[Relationship, ...] = ()


class Catalog(StrictModel):
    tables: tuple[TableInfo, ...]
    definitions: tuple[Definition, ...] = ()
    unavailable_tables: tuple[str, ...] = ()


def discover(connection, grants: dict[str, Grant], definitions: tuple[Definition, ...] = ()) -> Catalog:
    inspector = inspect(connection)
    # Default registered database only; no model-provided schema or table identifiers.
    available = set(inspector.get_table_names())
    tables = {}
    missing = set()
    for name, grant in sorted(grants.items()):
        if name not in available:
            missing.add(name)
            continue
        raw = inspector.get_columns(name)
        raw_names = {c["name"] for c in raw}
        required = set(grant.columns) | {c.column for c in grant.row_policy.conditions}
        if not required.issubset(raw_names):
            missing.add(name)
            continue
        visible = set(grant.columns)
        columns = tuple(ColumnInfo(name=c["name"], data_type=str(c["type"]),
                         nullable=bool(c.get("nullable", True))) for c in raw if c["name"] in visible)
        pk = tuple(inspector.get_pk_constraint(name).get("constrained_columns") or ())
        tables[name] = TableInfo(name=name, columns=columns,
                                 primary_key=pk if set(pk).issubset(visible) else ())
    for name, table in list(tables.items()):
        visible = {c.name for c in table.columns}
        relations = []
        for fk in inspector.get_foreign_keys(name):
            target = fk.get("referred_table")
            if target not in tables or fk.get("referred_schema") not in (None, inspector.default_schema_name):
                continue
            local = tuple(fk.get("constrained_columns") or ())
            remote = tuple(fk.get("referred_columns") or ())
            target_visible = {c.name for c in tables[target].columns}
            if local and len(local) == len(remote) and set(local).issubset(visible) and set(remote).issubset(target_visible):
                relations.append(Relationship(columns=local, target_table=target, target_columns=remote))
        tables[name] = table.model_copy(update={"foreign_keys": tuple(relations)})
    return Catalog(tables=tuple(tables.values()),
                   definitions=tuple(d for d in definitions if d.table_name in tables),
                   unavailable_tables=tuple(sorted(missing)))


class CatalogService:
    """Bounded process-local TTL cache; authorization is reloaded before every hit."""
    def __init__(self, pools, *, ttl_seconds=60, max_entries=128):
        if ttl_seconds < 0 or max_entries < 1:
            raise ValueError("Invalid cache limits")
        self.pools = pools
        self.ttl = ttl_seconds
        self.max_entries = max_entries
        self._cache = OrderedDict()
        self._lock = RLock()

    def get(self, db: Session, context: TenantContext, *, refresh=False) -> Catalog:
        grants = load_grants(db, context)
        definitions = load_definitions(db, context, grants)
        # Include a one-way connection configuration fingerprint to avoid using
        # old catalog entries after credential or database endpoint rotation.
        fingerprint = (sha256(resolve_database_url(db, context).render_as_string(
            hide_password=False).encode()).hexdigest() if grants else None)
        key = (context.tenant_id, context.database_id, context.user_id, fingerprint,
               tuple(g.model_dump_json() for _, g in sorted(grants.items())),
               tuple(d.model_dump_json() for d in definitions))
        with self._lock:
            entry = self._cache.get(key)
            if not refresh and entry and monotonic() < entry[0]:
                self._cache.move_to_end(key)
                return entry[1]
        try:
            if not grants:
                result = Catalog(tables=())
            else:
                with self.pools.connect(db, context) as connection:
                    result = discover(connection, grants, definitions)
        except SQLAlchemyError:
            raise ResourceUnavailable("Schema discovery unavailable") from None
        # Don't publish a catalog if authorization changed during discovery.
        if grants != load_grants(db, context) or definitions != load_definitions(db, context, grants):
            raise AuthorizationFailed()
        with self._lock:
            self._cache[key] = (monotonic() + self.ttl, result)
            self._cache.move_to_end(key)
            while len(self._cache) > self.max_entries:
                self._cache.popitem(last=False)
        return result

    def invalidate(self, tenant_id, database_id):
        with self._lock:
            for key in list(self._cache):
                if key[:2] == (tenant_id, database_id):
                    self._cache.pop(key)
