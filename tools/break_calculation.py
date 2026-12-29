"""Checks the tests: makes one small mistake at a time in the calculation and lists those that no test notices.

    pip install -e ".[dev,mistakes]"
    python tools/break_calculation.py

It takes about ten minutes, so it runs on demand, for example before a release, and not on every push. It works on a copy
in a temporary folder and never changes the real file. mutmut makes the mistakes, such as plus to minus or < to <=.
Mistakes that change nothing a reader could see are listed with the reason in tools/harmless_mistakes.toml.
For each other one, add a test with a figure worked out by hand.

It doesn't try everything: not the fixed values at the top of the file, not properties such as Sale.result, and not
changed text, which would add over a thousand mistakes that mostly change wording.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = "src/bgtax/engine.py"
SLOW = ("browser", "phone", "docs", "private", "triage", "read_issue", "break_calculation", "random_returns")      # not about the calculation, or without a figure to compare
MEMORY = 3 * 2 ** 30        # bytes for each process, because a mistake can make a loop that never ends and fills the memory
SETTINGS = f"""
[tool.mutmut]
source_paths = ["src/bgtax"]
only_mutate = ["{TARGET}"]
disable_mutation_types = ["string"]
pytest_add_cli_args_test_selection = [{{tests}}]
"""


def swaps(source):
    """mutmut doesn't swap min and max, so this does. Gives the number of the line and the changed source."""
    for m in re.finditer(r"\b(min|max)(?=\()", source):
        yield source.count("\n", 0, m.start()), source[:m.start()] + ("max" if m[1] == "min" else "min") + source[m.end():]


def change(diff):
    """The lines taken away and added, without spaces around them. That stays the same when the code moves."""
    lines = diff.splitlines()
    return tuple("\n".join(x[1:].strip() for x in lines if x.startswith(sign) and not x.startswith(sign * 3)) for sign in "-+")


def same(line, mistake):
    """A sum starts at zero anyway. ZERO only makes the sum of nothing a decimal."""
    return any(line[:m.start()] + ", )" + line[m.end():] == mistake for m in re.finditer(r", ZERO\)", line))


def unnoticed(found, harmless):
    known = {(h["line"], h["mistake"]) for h in harmless}
    return [f for f in found if f not in known and not same(*f)]


def limit():
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))


def survivors(copy, tests):
    """Every mistake that passes all tests, as (line, line with the mistake)."""
    # No PDF of the draft, because starting a browser for each mistake takes far too long.
    (copy / "tests/conftest.py").write_text("from bgtax import phone\nphone.browser = lambda: None\n", "utf-8")
    with open(copy / "pyproject.toml", "a", encoding="utf-8") as f:
        f.write(SETTINGS.format(tests=", ".join(f'"{t}"' for t in tests)))
    env = os.environ | {"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    call = lambda *args, **k: subprocess.run([sys.executable, *args], cwd=copy, env=env, preexec_fn=limit if os.name == "posix" else None, **k)
    if call("-m", "pytest", "-q", *tests).returncode:
        sys.exit("The tests fail without any mistake. Fix that first.")
    if call("-m", "mutmut", "run", timeout=3600).returncode:
        sys.exit("mutmut stopped before it was done.")
    results = call("-m", "mutmut", "results", capture_output=True, text=True, encoding="utf-8", check=True).stdout
    found, hung = [], []
    for name, status in re.findall(r"^\s*(\S+): (.+)$", results, re.M):
        if status == "survived":
            found.append(change(call("-m", "mutmut", "show", name, capture_output=True, text=True, encoding="utf-8", check=True).stdout))
        elif status in ("timeout", "suspicious", "segfault"):       # the tests hang or run out of memory, which is noticed
            hung.append(name)
        else:
            sys.exit(f"{name} was not tried: {status}")
    if len(hung) > 20:
        sys.exit(f"{len(hung)} mistakes ended in a crash or without an end. That is too many, so something else is wrong: {', '.join(hung[:5])}")
    source = (copy / TARGET).read_text("utf-8")
    for n, changed in swaps(source):
        (copy / TARGET).write_text(changed, "utf-8")
        try:
            if not call("-m", "pytest", "-qx", *tests, capture_output=True, timeout=120).returncode:
                found.append((source.splitlines()[n].strip(), changed.splitlines()[n].strip()))
        except subprocess.TimeoutExpired:
            pass
        print(".", end="", flush=True)
    return found


def main():
    harmless = tomllib.loads((ROOT / "tools/harmless_mistakes.toml").read_text("utf-8"))["harmless"]
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", "*.egg-info", "output", "profile"))
        tests = sorted((p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").glob("test_*.py") if p.stem[5:] not in SLOW),
                       key=lambda t: ("engine" not in t, t))        # the quickest first
        found = survivors(copy, tests)
    missed = unnoticed(found, harmless)
    for line, mistake in missed:
        print(f"\nNo test notices this:\n- {line}\n+ {mistake}")
    for h in harmless:
        if (h["line"], h["mistake"]) not in found:
            print(f"\nNo longer needed in harmless_mistakes.toml:\n+ {h['mistake']}")
    print(f"\n{len(missed)} mistakes that no test notices, and {len(found) - len(missed)} harmless ones.")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
