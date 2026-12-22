"""Let an engagement end that was never approved."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "case_0004"
down_revision = "case_0003"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/case/sql/0004_end_unapproved_engagements.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
