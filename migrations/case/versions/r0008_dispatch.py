"""Pending sends, regeneration, ended engagements and reconciled holds."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "case_0008"
down_revision = "case_0007"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/case/sql/0008_dispatch.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
