"""Apply schema revision 3 exactly as tested."""

from alembic import op

from cybertrace.db.baseline import apply_baseline, refuse_downgrade

revision = "case_0001"
down_revision = None


def upgrade() -> None:
    apply_baseline(
        op.get_bind(), "002_case_db.sql", schema="control", tree="case", revision=revision
    )


def downgrade() -> None:
    refuse_downgrade(revision)
