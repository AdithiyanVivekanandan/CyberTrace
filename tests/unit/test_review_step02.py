import shutil
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from cybertrace.db.logins import Database

ROOT = Path(__file__).parents[2]


@pytest.mark.parametrize("database", list(Database))
def test_tree_can_generate_a_successor(tmp_path: Path, database: Database) -> None:
    shutil.copy(ROOT / "alembic.ini", tmp_path)
    shutil.copytree(ROOT / "migrations", tmp_path / "migrations")
    config = Config(tmp_path / "alembic.ini", ini_section=database.tree)
    latest = ScriptDirectory.from_config(config).get_current_head()
    command.revision(config, message="review fixture", rev_id="next_revision")

    revisions = list((tmp_path / "migrations" / database.tree / "versions").glob("next_revision*"))
    assert len(revisions) == 1
    assert f"down_revision = {latest!r}" in revisions[0].read_text()
