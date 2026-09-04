"""Capture prompt cache usage and cache-adjusted prefill estimates.

Existing requests remain NULL: cache usage cannot be reconstructed.
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("request_logs", sa.Column("cached_prompt_tokens", sa.Integer(), nullable=True))
    op.add_column("request_logs", sa.Column("uncached_prompt_tokens", sa.Integer(), nullable=True))
    op.add_column("request_logs", sa.Column("uncached_prefill_tps", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("request_logs", "uncached_prefill_tps")
    op.drop_column("request_logs", "uncached_prompt_tokens")
    op.drop_column("request_logs", "cached_prompt_tokens")
