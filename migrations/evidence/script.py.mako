"""${message}."""

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}


def upgrade() -> None:
    raise NotImplementedError("write the SQL, then a test for it")


def downgrade() -> None:
    raise NotImplementedError("write the SQL that undoes this, or say why it cannot be undone")
