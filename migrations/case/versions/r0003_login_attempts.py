"""Limit login attempts per account and per address."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "case_0003"
down_revision = "case_0002"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/case/sql/0003_login_attempts.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
