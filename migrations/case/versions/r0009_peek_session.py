"""Check a session without extending it."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "case_0009"
down_revision = "case_0008"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/case/sql/0009_peek_session.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
