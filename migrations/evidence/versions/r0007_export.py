"""Original bytes for evidence packages."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "evidence_0007"
down_revision = "evidence_0006"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/evidence/sql/0007_export.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
