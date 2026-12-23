"""Threads and the send queue for websites."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "case_0012"
down_revision = "case_0011"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/case/sql/0012_websites.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
