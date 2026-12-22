"""Let the relay queue a missing event again."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "evidence_0004"
down_revision = "evidence_0003"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/evidence/sql/0004_requeue.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
