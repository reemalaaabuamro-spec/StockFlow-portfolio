"""Start-up helper for the containers.

    python -m app.container init            # makes the secrets that do not exist yet
    python -m app.container <command ...>   # puts them in the environment and runs the command

The values are random per installation and live in a volume, never in the repository and never in
the container's configuration. An environment variable that is set wins over the generated value.
Nothing here prints a value.
"""

import os
import secrets
import sys
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

SECRETS_DIR = "/secrets"
FILES = {"secret_key": "SECRET_KEY", "webhook_secret": "PAYMENT_WEBHOOK_SECRET", "db_password": None}


def generate(folder: Path):
    for name in FILES:
        path = Path(folder) / name
        if path.exists():
            continue
        temporary = path.with_suffix(".tmp")
        temporary.write_text(secrets.token_urlsafe(48))
        temporary.chmod(0o444)  # read by the database image and the app, in this private volume
        temporary.replace(path)  # whole or not at all
        print(f"generated {name}")


def environment(env: dict, folder: Path) -> dict:
    result = dict(env)
    for name, variable in FILES.items():
        if variable and not result.get(variable):
            result[variable] = (Path(folder) / name).read_text()
    host = result.get("DB_HOST", "db")
    for variable, database in (("DATABASE_URL", "stockflow"), ("TEST_DATABASE_URL", "stockflow_test")):
        if not result.get(variable):
            password = (Path(folder) / "db_password").read_text()
            result[variable] = f"postgresql+psycopg://stockflow:{password}@{host}:5432/{database}"
    return result


def head_revision() -> str:
    return ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()


def main(args: list[str]):
    folder = Path(os.environ.get("SECRETS_DIR", SECRETS_DIR))
    if args == ["init"]:
        return generate(folder)
    os.execvpe(args[0], args, environment(os.environ, folder))


if __name__ == "__main__":
    main(sys.argv[1:])
