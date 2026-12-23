"""Frozen report documents and stored exports."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "case_0013"
down_revision = "case_0012"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/case/sql/0013_reports.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
