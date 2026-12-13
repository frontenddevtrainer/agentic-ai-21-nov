import os
import sys
from pathlib import Path


def load_dotenv(path: Path) -> None:
    """Load KEY=VALUE lines from kids-story-agent/.env; variables already set in the shell win."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


# Before importing the CLI: it reads JUDGE_MODEL and OPENROUTER_BASE_URL at import time.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from story_eval.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
