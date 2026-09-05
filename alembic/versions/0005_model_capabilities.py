"""Add advertised output limits and optional tool support."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("models", sa.Column("max_output_tokens", sa.Integer(), nullable=True))
    op.add_column("models", sa.Column("supports_tools", sa.Boolean(), nullable=True))


def downgrade():
    op.drop_column("models", "supports_tools")
    op.drop_column("models", "max_output_tokens")
