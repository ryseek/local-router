"""Correct derived decode rates, including historical one-token probe spikes."""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        UPDATE request_logs SET decode_tps = CASE
            WHEN stream AND ttft_ms > 0 AND duration_ms > ttft_ms
                 AND completion_tokens > 1
            THEN (completion_tokens::double precision - 1) * 1000.0 / (duration_ms - ttft_ms)
            ELSE NULL END
        WHERE decode_tps IS NOT NULL
    """)


def downgrade():
    # Reproduce the old derived formula from preserved counts and timings.
    op.execute("""
        UPDATE request_logs SET decode_tps = CASE
            WHEN stream AND ttft_ms > 0 AND duration_ms > ttft_ms
                 AND completion_tokens > 0
            THEN completion_tokens::double precision * 1000.0 / (duration_ms - ttft_ms)
            ELSE NULL END
    """)
