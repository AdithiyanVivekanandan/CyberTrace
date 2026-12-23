"""Name the receipt of one event of a case."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "evidence_0005"
down_revision = "evidence_0004"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/evidence/sql/0005_receipt_of_event.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
