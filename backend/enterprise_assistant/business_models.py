"""Tenant-specific policy and approved semantic metadata in the application DB."""
from uuid import UUID, uuid4

from sqlalchemy import ForeignKeyConstraint, JSON, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .identity import Base


class TableGrant(Base):
    __tablename__ = "business_table_grants"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "role_id"], ["roles.tenant_id", "roles.id"]),
        ForeignKeyConstraint(["tenant_id", "database_id"],
                             ["tenant_resources.tenant_id", "tenant_resources.database_id"]),
        UniqueConstraint("tenant_id", "database_id", "role_id", "table_name"),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    database_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    role_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    table_name: Mapped[str] = mapped_column(String(128), nullable=False)
    columns: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    row_policy: Mapped[dict] = mapped_column(JSON, nullable=False)


class ApprovedDefinition(Base):
    __tablename__ = "approved_business_definitions"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "database_id"],
                             ["tenant_resources.tenant_id", "tenant_resources.database_id"]),
        UniqueConstraint("tenant_id", "database_id", "table_name", "name"),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    database_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    table_name: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    required_columns: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
