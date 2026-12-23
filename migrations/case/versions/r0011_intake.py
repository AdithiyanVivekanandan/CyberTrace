"""Connections and lookups for uploads and fetched pages."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "case_0011"
down_revision = "case_0010"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/case/sql/0011_intake.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
