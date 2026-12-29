"""Refuse tax documents and personal data in the repository.

--staged  checks what is about to be committed
--history checks every file version and commit message in the history of the current branch
--pushed  checks the same for each branch and tag that git is about to push, whatever is checked out
--install puts the check into .git/hooks, so that it also runs when an older branch is checked out. Repeat it when the check changes
--text    checks what comes in on standard input, for example an issue before it is posted
Extra terms (your name, address, employer) go one per line in private-terms.txt,
which is git-ignored, or in the file named by `git config bgtax.terms`.
With `git config bgtax.records <folder>` the amounts, dates and ISINs in your real
documents there are blocked too, so that an example can't be a real one in disguise.
"""
import re
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

BLOCKED = {".pdf", ".xls", ".xlsx", ".docx", ".zip", ".png", ".jpg", ".jpeg", ".csv", ".p12", ".pfx"}
ALLOWED_CSV_DIR = "src/bgtax/data/"
RATES = "src/bgtax/data/rates.csv"      # official exchange rates, with a row for every working day
WEIGHTS = (2, 4, 8, 5, 10, 9, 7, 3, 6)


def is_egn(text):
    """True for a valid Bulgarian personal number (date and check digit)."""
    month = int(text[2:4])
    month -= 40 if month > 40 else 20 if month > 20 else 0
    if not (1 <= month <= 12 and 1 <= int(text[4:6]) <= 31):
        return False
    return sum(int(d) * w for d, w in zip(text, WEIGHTS)) % 11 % 10 == int(text[9])


def is_iban(text):
    digits = "".join(str(int(c, 36)) for c in text[4:] + text[:4])
    return int(digits) % 97 == 1


def distinctive(text):
    """Amounts with at least four digits, dates and ISINs. Shorter numbers match by chance."""
    out = set()
    for m in re.findall(r"(?<![\w.,])\d(?:[\d,\u00a0 ]*\d)?[.,]\d+(?![\d%])(?![.,]\d)", text):
        whole, _, cents = re.sub(r"[\u00a0 ]", "", m).replace(",", ".").rpartition(".")
        value = f"{whole.replace('.', '')}.{cents}".rstrip("0").rstrip(".")
        if len(value.replace(".", "").strip("0")) >= 4:
            out.add(value)
    out |= {"".join(d) for d in re.findall(r"\b(20\d\d)-(\d\d)-(\d\d)", text)}
    out |= {y + m + d for d, m, y in re.findall(r"\b(\d\d)[./](\d\d)[./](20\d\d)\b", text)}
    out |= {y + m + d for m, d, y in re.findall(r"\b(\d\d)/(\d\d)/(20\d\d)\b", text)}
    for d in re.findall(r"\b(?:[A-Z][a-z]{2,8} \d{1,2},? 20\d\d|\d{1,2} [A-Z][a-z]{2,8} 20\d\d)\b", text):
        for form in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
            try:
                out.add(datetime.strptime(d.replace(",", ""), form).strftime("%Y%m%d"))
            except ValueError:
                pass
    return out | set(re.findall(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b", text))


def only_rates(text):
    """If the text is a table of exchange rates and nothing else: years of working days without a gap, and each rate close to the one before it."""
    if not re.fullmatch(r"date(,[A-Z]{3})+\n(\d{4}-\d\d-\d\d(,(\d{1,3}(\.\d{1,6})?)?)+\n){1000,}", text):
        return False
    head, *rows = [line.split(",") for line in text.splitlines()]
    days = [date.fromisoformat(row[0]) for row in rows]
    rates = [[float(x) for x in row[1:]] for row in rows if any(row[1:]) and all(row)]
    return (all(len(row) == len(head) for row in rows) and len(rates) + sum(not any(row[1:]) for row in rows) == len(rows)
            and all(d.weekday() < 5 for d in days) and all(0 < (b - a).days <= 5 for a, b in zip(days, days[1:]))
            and all(abs(y / x - 1) < 0.3 for a, b in zip(rates, rates[1:]) for x, y in zip(a, b)))


def real_values(folder):
    """What the real documents hold, except the first and last day of a year and figures from the law. Dates count only
    from PDF statements, because workbooks and price histories hold nearly every day of the year."""
    import openpyxl
    import pdfplumber
    out = set()
    amounts = lambda text: {v for v in distinctive(text) if not re.fullmatch(r"20\d{6}", v)}
    for path in Path(folder).rglob("*"):
        if path.suffix.lower() == ".pdf":
            with pdfplumber.open(path) as pdf:
                found = distinctive("\n".join(p.extract_text() or "" for p in pdf.pages))
            days = {v for v in found if re.fullmatch(r"20\d{6}", v)}
            out |= found - days if len(days) > 100 else found       # daily interest says nothing about one date
        elif path.suffix.lower() == ".xlsx":
            for sheet in openpyxl.load_workbook(path, data_only=True):
                cells = [c for row in sheet.iter_rows(values_only=True) for c in row if c is not None]
                out |= amounts("\n".join(str(round(c, 4)) if isinstance(c, float) else str(c) for c in cells))
        elif path.suffix.lower() in (".xml", ".csv", ".txt"):
            text = path.read_text("utf-8", "replace")
            out |= amounts(text.replace(",", "\n")) | amounts(" ".join(str(int(a) / 100) for a in re.findall(r"<amount>(\d+)</amount>", text)))
    return {v for v in out if not re.fullmatch(r"20\d\d(0101|1231)", v)} - {"1.95583", "255.65"}


def problems(name, data, terms=(), real=()):
    found = []
    suffix = Path(name).suffix.lower()
    if suffix in BLOCKED and not (suffix == ".csv" and name.startswith(ALLOWED_CSV_DIR)):
        found.append("file type is not allowed")
    text = data.decode("utf-8", "replace")
    if any(is_egn(m) for m in re.findall(r"(?<!\d)\d{10}(?!\d)", text)):
        found.append("contains a valid personal number (EGN)")
    if any(is_iban(m) for m in re.findall(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b", text)):
        found.append("contains an IBAN")
    if re.search(r"\bU\d{7,8}\b", text):
        found.append("contains a broker account number")
    low = text.casefold()
    if any(t.casefold() in low for t in terms):
        found.append("contains a term from your private list")
    if name == RATES and only_rates(text):
        real = ()                       # every working day and its public rates: a match says nothing about one of them
    values = distinctive(text) | (distinctive(text.replace(",", "\n")) if suffix == ".csv" else set()) if real else set()
    if hits := sorted(values & set(real)):
        found.append(f"has {len(hits)} values from your real documents, such as {hits[0]}")
    return [f"{name}: {f}" for f in found]


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def staged():
    for name in git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").decode().split("\0"):
        if name:
            yield name, git("show", f":{name}")


def history(*commits):
    """Every file version, file name, commit message and tag message that the commits lead to."""
    lines = git("rev-list", "--objects", *commits, "--").decode("utf-8", "replace").split("\n")[:-1]
    names = dict(line.partition(" ")[::2] for line in lines)
    out = subprocess.run(["git", "cat-file", "--batch"], input="\n".join(names).encode(), check=True, capture_output=True).stdout
    while out:
        head, _, rest = out.partition(b"\n")
        sha, kind, size = head.decode().split()
        data, out = rest[:int(size)], rest[int(size) + 1:]
        if kind == "blob":
            yield names[sha], data
        elif kind == "tree":
            while data:         # "mode name", a zero byte and the 20 bytes of the object's id
                entry, _, data = data.partition(b"\0")
                data, entry = data[20:], entry.partition(b" ")[2]
                yield f"{names[sha]}/{entry.decode('utf-8', 'replace')}".lstrip("/"), entry
        else:
            yield f"{kind} {sha[:8]}", data


def pushed(lines):
    """What git tells the hook: local name, local id, remote name and remote id of everything that is pushed."""
    for line in lines:
        _, sha, remote, _ = line.rsplit(" ", 3)
        if sha.strip("0"):              # all zeros: a branch is deleted
            yield "the name of the branch or tag", remote.encode()
            yield from history(sha)


def shared():
    """The .git folder. All worktrees of a clone share it."""
    return Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip())


def install():
    """Copies the hooks and this file next to each other. A hook in the checked-out files would change with the branch."""
    root, target = Path(__file__).resolve().parents[1], shared() / "hooks"
    for hook in (root / ".githooks").iterdir():
        if (target / hook.name).exists() and "check_private.py" not in (target / hook.name).read_text("utf-8", "replace"):
            sys.exit(f"{target / hook.name} is a hook of your own. Move it away first. Nothing was installed.")
    target.mkdir(exist_ok=True)
    (target / "check_private.py").write_bytes(Path(__file__).read_bytes())
    for hook in (root / ".githooks").iterdir():
        (target / hook.name).write_text(hook.read_text("utf-8").replace("tools/check_private.py", f'"{(target / "check_private.py").as_posix()}"'), "utf-8", newline="\n")
        (target / hook.name).chmod(0o755)
    # Without a setting git uses this folder. A path in the setting would be wrong, and no hook would run, once the clone is moved.
    subprocess.run(["git", "config", "--unset-all", "core.hooksPath"])
    if subprocess.run(["git", "config", "core.hooksPath"], capture_output=True).stdout:
        sys.exit("Your git settings name another folder for hooks (core.hooksPath), so this check would not run. Remove that setting first.")


def main():
    if "--install" in sys.argv:
        install()
        return 0
    setting = lambda name: subprocess.run(["git", "config", f"bgtax.{name}"], capture_output=True, text=True).stdout.strip()
    lines = sys.stdin.buffer.read().decode("utf-8", "replace").splitlines() if "--pushed" in sys.argv else []
    if "--pushed" in sys.argv and not lines:
        return 0
    path = Path(setting("terms") or shared().parent / "private-terms.txt")
    if setting("terms") and not path.exists():
        sys.exit(f"{path} is missing, so personal terms can't be checked. Nothing is pushed.")
    real = real_values(setting("records")) if setting("records") else ()
    if setting("records") and not real:
        sys.exit("No values were found in the real documents, so the comparison can't work. Nothing is pushed.")
    terms = [t.strip() for t in path.read_text("utf-8-sig").splitlines() if t.strip()] if path.exists() else []
    source = [("text", sys.stdin.buffer.read())] if "--text" in sys.argv else pushed(lines) if "--pushed" in sys.argv else history("HEAD") if "--history" in sys.argv else staged()
    found = list(dict.fromkeys(p for name, data in source for p in problems(name, data, terms, real)))
    for p in found:
        print("BLOCKED", p, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
