"""Per-upstream opt-in for the native exact-token-stream extension.

TensorFold-family servers emit the cumulative count of engine-committed tokens
on streamed chunks when a request opts in with
stream_options.tensorfold_token_stream_version; the router injects that option
only for upstreams an admin has flagged, so live streams can report
tokens/second during a request.
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "upstreams",
        sa.Column(
            "native_token_stream",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade():
    op.drop_column("upstreams", "native_token_stream")