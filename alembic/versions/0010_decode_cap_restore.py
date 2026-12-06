"""Restore decode rates dropped by the old 500 tok/s plausibility cap.

The cap was calibrated before the fast upstreams existed; their genuine
decode sits around 450-1100 tok/s, so rows nulled by it are mostly real
throughput. Re-derive the rate for NULL rows and keep it when it falls
within the raised cap; single-flush bursts still report thousands of
tok/s and stay NULL.
"""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_RESTORE = """
        UPDATE request_logs SET decode_tps =
            (completion_tokens::double precision - 1) * 1000.0 / (duration_ms - ttft_ms)
        WHERE decode_tps IS NULL
          AND stream
          AND ttft_ms > 0
          AND duration_ms > ttft_ms
          AND completion_tokens > 1
          AND (completion_tokens::double precision - 1) * 1000.0
              / (duration_ms - ttft_ms) <= 2000.0
"""

_RENULL = """
        UPDATE request_logs SET decode_tps = NULL
        WHERE decode_tps IS NOT NULL
          AND stream
          AND ttft_ms > 0
          AND duration_ms > ttft_ms
          AND completion_tokens > 1
          AND (completion_tokens::double precision - 1) * 1000.0
              / (duration_ms - ttft_ms) > 500.0
"""


def upgrade():
    op.execute(_RESTORE)


def downgrade():
    # Before this migration no row with a derived rate above the old cap could
    # hold a value (write-time cap plus 0008), so nulling those is the exact
    # inverse; rows at or below 500 tok/s are untouched.
    op.execute(_RENULL)