"""Persist upstream cache counter samples and observed interval deltas."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "server_cache_samples",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("upstream_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("upstreams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_key", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("counters", postgresql.JSONB(), nullable=True),
        sa.Column("interval_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("observed_seconds", sa.Float(), nullable=False),
        sa.Column("query_tokens", sa.BigInteger(), nullable=True),
        sa.Column("hit_tokens", sa.BigInteger(), nullable=True),
    )
    op.create_index("ix_server_cache_samples_upstream_time", "server_cache_samples", ["upstream_id", "created_at"])
    op.create_index("ix_server_cache_samples_created_at", "server_cache_samples", ["created_at"])


def downgrade():
    op.drop_table("server_cache_samples")
