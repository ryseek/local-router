"""Optional comparison prices and a stable request pagination index.

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

PRICES = ("input_price_per_million", "cached_input_price_per_million", "output_price_per_million")


def upgrade():
    for field in PRICES:
        op.add_column("models", sa.Column(field, sa.Numeric(18, 8), nullable=True))
        op.create_check_constraint(f"ck_models_{field}", "models", f"{field} >= 0 AND {field} <= 9999999999")
    op.create_index("ix_request_logs_created_at_id", "request_logs", ["created_at", "id"])


def downgrade():
    op.drop_index("ix_request_logs_created_at_id", table_name="request_logs")
    for field in reversed(PRICES):
        op.drop_constraint(f"ck_models_{field}", "models", type_="check")
        op.drop_column("models", field)
