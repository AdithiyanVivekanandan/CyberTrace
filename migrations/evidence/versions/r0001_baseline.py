"""Apply schema revision 3 exactly as tested."""

from alembic import op

from cybertrace.db.baseline import apply_baseline, refuse_downgrade

revision = "evidence_0001"
down_revision = None


def upgrade() -> None:
    apply_baseline(
        op.get_bind(), "001_evidence_db.sql", schema="capture", tree="evidence", revision=revision
    )


def downgrade() -> None:
    refuse_downgrade(revision)
