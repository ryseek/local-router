import os
import subprocess

from sqlalchemy import text as sa_text

from app.db import session_scope

from conftest import ROOT


async def test_upgrade_head_creates_three_tables():
    async with session_scope() as s:
        rows = set(
            (
                await s.execute(
                    sa_text(
                        "select table_name from information_schema.tables "
                        "where table_schema = 'public'"
                    )
                )
            ).scalars()
        )
    assert {"upstreams", "models", "request_logs"} <= rows


def test_second_upgrade_is_noop():
    subprocess.run(
        ["alembic", "upgrade", "head"],
        cwd=ROOT,
        check=True,
        env=dict(os.environ),
        capture_output=True,
    )
