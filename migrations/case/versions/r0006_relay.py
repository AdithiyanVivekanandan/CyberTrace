"""Route every kind of event, and flag findings of deleted messages."""

from alembic import op

from cybertrace.db.baseline import refuse_downgrade, run_sql_file

revision = "case_0006"
down_revision = "case_0005"


def upgrade() -> None:
    run_sql_file(op.get_bind(), "migrations/case/sql/0006_relay.sql")


def downgrade() -> None:
    refuse_downgrade(revision)
