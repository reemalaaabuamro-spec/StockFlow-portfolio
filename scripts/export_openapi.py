"""Writes docs/openapi.json from the application: python -m scripts.export_openapi"""

import json
from pathlib import Path

from app.main import app

TARGET = Path("docs/openapi.json")


def document() -> str:
    return json.dumps(app.openapi(), indent=2) + "\n"


if __name__ == "__main__":
    TARGET.write_text(document(), encoding="utf-8", newline="\n")
    print(f"written: {TARGET}")
