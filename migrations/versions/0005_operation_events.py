"""Content-free operational telemetry."""
from alembic import op
import sqlalchemy as sa

revision="0005_operation_events"
down_revision="0004_documents"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("operation_events",
        sa.Column("id",sa.Uuid(),primary_key=True),
        sa.Column("tenant_id",sa.Uuid(),nullable=False),
        sa.Column("user_id",sa.Uuid(),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("action",sa.String(80),nullable=False),
        sa.Column("details",sa.JSON(),nullable=False))
    op.create_index("ix_operation_events_tenant_id","operation_events",["tenant_id"])

def downgrade():
    op.drop_table("operation_events")
