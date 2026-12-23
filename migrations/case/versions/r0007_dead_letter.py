"""Announce jobs that are dead-lettered."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "case_0007"
down_revision = "case_0006"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/case/sql/0007_dead_letter.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
