from cybertrace.db.alembic_env import run
from cybertrace.db.logins import Database

run(Database.EVIDENCE)
