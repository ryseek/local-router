"""Drop decode rates measured over implausibly short windows.

Some upstreams flush a buffered response at once, so duration - ttft
collapses to a few ms and the derived rate reports thousands of tok/s.
"""
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        UPDATE request_logs SET decode_tps = NULL
        WHERE decode_tps IS NOT NULL AND decode_tps > 500.0
    """)


def downgrade():
    # Reproduce the derived formula; rows this migration nulled regain the
    # burst rate, rows within the cap keep the same value as before.
    op.execute("""
        UPDATE request_logs SET decode_tps = CASE
            WHEN stream AND ttft_ms > 0 AND duration_ms > ttft_ms
                 AND completion_tokens > 1
            THEN (completion_tokens::double precision - 1) * 1000.0 / (duration_ms - ttft_ms)
            ELSE NULL END
        WHERE decode_tps IS NULL
    """)
