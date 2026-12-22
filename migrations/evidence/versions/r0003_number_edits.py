"""Let capture number the edits of a message."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "evidence_0003"
down_revision = "evidence_0002"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/evidence/sql/0003_number_edits.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
