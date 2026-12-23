"""What the second platform needs."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "case_0010"
down_revision = "case_0009"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/case/sql/0010_platforms.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
