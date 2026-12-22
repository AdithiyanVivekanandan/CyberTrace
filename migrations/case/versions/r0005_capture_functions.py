"""Let capture move the poll cursor and explain a missing route."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "case_0005"
down_revision = "case_0004"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/case/sql/0005_capture_functions.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
