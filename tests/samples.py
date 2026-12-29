"""The invented statements in tests/statements, one folder per document type. See the README there."""
import json
from pathlib import Path

FOLDER = Path(__file__).parent / "statements"


def text(name):
    return (FOLDER / f"{name}.txt").read_text("utf-8")


def layouts():
    """(name, what is in it, refused or not) for every sample."""
    for path in sorted(FOLDER.glob("*/*.json")):
        about = json.loads(path.read_text("utf-8"))
        yield f"{path.parent.name}/{path.stem}", about["layout"], "refused" in about


if __name__ == "__main__":
    for name, layout, refused in layouts():
        print(f"{name}: {layout}{' (refused)' if refused else ''}")
