"""Add business grants and approved definitions to the application database."""
from alembic import op
import sqlalchemy as sa

revision = "0002_business_policy"
down_revision = "0001_identity"
branch_labels = None
depends_on = None


def upgrade():
    op.create_unique_constraint("uq_tenant_resources_tenant_database", "tenant_resources",
                                ["tenant_id", "database_id"])
    op.create_table("business_table_grants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("database_id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.Column("table_name", sa.String(128), nullable=False),
        sa.Column("columns", sa.JSON(), nullable=False),
        sa.Column("row_policy", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id", "role_id"], ["roles.tenant_id", "roles.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "database_id"],
                                ["tenant_resources.tenant_id", "tenant_resources.database_id"]),
        sa.UniqueConstraint("tenant_id", "database_id", "role_id", "table_name"))
    op.create_table("approved_business_definitions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("database_id", sa.Uuid(), nullable=False),
        sa.Column("table_name", sa.String(128), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("required_columns", sa.JSON(), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id", "database_id"],
                                ["tenant_resources.tenant_id", "tenant_resources.database_id"]),
        sa.UniqueConstraint("tenant_id", "database_id", "table_name", "name"))


def downgrade():
    op.drop_table("approved_business_definitions")
    op.drop_table("business_table_grants")
    op.drop_constraint("uq_tenant_resources_tenant_database", "tenant_resources", type_="unique")
