"""Add the revision 4 changes from section 8 of the FastAPI design."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "case_0002"
down_revision = "case_0001"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/case/sql/0002_revision_4.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
