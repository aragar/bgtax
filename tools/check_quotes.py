"""Check that every quote in the rules appears word for word in a saved copy of the law.

Usage: python tools/check_quotes.py law.txt [older-wording.txt ...]
"""
import sys
import tomllib
from pathlib import Path

law = " ".join(" ".join(Path(p).read_text("utf-8") for p in sys.argv[1:]).split())
bad = 0
for path in sorted(Path("src/bgtax/rules").glob("*.toml")):
    for name, d in tomllib.loads(path.read_text("utf-8"))["decisions"].items():
        if d["quote"] and d["basis"] in ("law", "open") and d["quote"] not in law:
            bad += 1
            print(f"{path.name}: {name}: quote not found")
print("all quotes from the law found" if not bad else f"{bad} missing")
sys.exit(bool(bad))
