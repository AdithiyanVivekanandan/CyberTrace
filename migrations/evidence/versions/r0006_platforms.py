"""What the second platform needs."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "evidence_0006"
down_revision = "evidence_0005"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/evidence/sql/0006_platforms.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
