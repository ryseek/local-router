"""request_logs: client column + model/upstream indexes

Revision ID: 0002
Revises: 0001
Create Date: 2026-09-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("request_logs", sa.Column("client", sa.Text(), nullable=True))
    op.create_index("ix_request_logs_requested_model", "request_logs", ["requested_model"])
    op.create_index("ix_request_logs_upstream_id", "request_logs", ["upstream_id"])


def downgrade() -> None:
    op.drop_index("ix_request_logs_upstream_id", table_name="request_logs")
    op.drop_index("ix_request_logs_requested_model", table_name="request_logs")
    op.drop_column("request_logs", "client")
