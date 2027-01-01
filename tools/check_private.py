"""Refuse tax documents and personal data in the repository.

--staged  checks what is about to be committed
--history checks every file version and commit message in the history of the current branch
--pushed  checks the same for each branch and tag that git is about to push, whatever is checked out
--install puts the check into .git/hooks, so that it also runs when an older branch is checked out. Repeat it when the check changes,
          or when the Python that you ran it with is gone
--text    checks what comes in on standard input, for example an issue before it is posted
Extra terms (your name, address, employer) go one per line in private-terms.txt,
which is git-ignored, or in the file named by `git config bgtax.terms`.
With `git config bgtax.records <folder>` the amounts and ISINs in your real documents
there are blocked too, so that an example can't be a real one in disguise. A date is blocked
if a figure or ticker near it stands next to the same date in a real statement. A date
alone says nothing, because enough statements hold almost every working day.
An invented amount can equal a real one by chance. With `git config bgtax.chance <file>` each line
of that file names one such match in the history: the file version and the amount, as the message shows
them, with a space between. Only that amount in that version passes. The file says which amounts are
real, so it never goes into git.
"""
import re
import shlex
import subprocess
import sys
from datetime import date, datetime
from itertools import pairwise
from pathlib import Path

BLOCKED = {".pdf", ".xls", ".xlsx", ".docx", ".zip", ".png", ".jpg", ".jpeg", ".csv", ".p12", ".pfx"}
ALLOWED_CSV_DIR = "src/bgtax/data/"
RATES = "src/bgtax/data/rates.csv"      # official exchange rates, with a row for every working day
WEIGHTS = (2, 4, 8, 5, 10, 9, 7, 3, 6)
MONTH, DAY = r"(?:0?[1-9]|1[0-2])", r"(?:0?[1-9]|[12]\d|3[01])"
WRITTEN = re.compile(r"\b(?:[A-Z][a-z]{2,8} \d{1,2},? 20\d\d|\d{1,2} [A-Z][a-z]{2,8} 20\d\d)\b")           # May 17, 2031
# Only what is surely a date or a time. A loose pattern would take amounts away too, such as 4321.09-10.25 or the end of 4321.09:12.
WHEN = re.compile(rf"(?<!\d)(?:20\d\d([-./]){MONTH}\1{DAY}|{DAY}([-./]){MONTH}\2 ?20\d\d|{MONTH}/{DAY}/20\d\d|(?<!\d\.)(?:(?<=20\d\d[-./]\d\d[-./]\d\d,)|(?<=\d\d[-./]\d\d[-./]20\d\d,)|(?<!\d,))\d\d?:\d\d(?::\d\d)?)(?!\.?\d)")
SPACES, MARKS = " \u00a0\u202f", ",.'\u2019"         # what can stand between thousands. A space can also stand between two numbers
COMMON = set("""EUR USD GBP CHF PLN SEK NOK DKK CAD CZK HUF RON TRY JPY AUD HKD BGN BUY SELL LMT MKT GMT UTC EST EDT CET EU US ETF ISIN NYSE NASDAQ
    ARCA CBOE GETTEX IBIS XETRA NEW OLD INC CORP PLC LTD AG SE COMMON SPLIT CASH FEE TAX NET TOTAL AND THE FOR OF TO IN ON AT""".split())      # stand next to a date in any statement

HOOKS = {"pre-commit": "--staged", "pre-push": "--pushed"}
# It names the Python that wrote it, because "python3" doesn't exist everywhere: a normal Python on Windows is only "python".
HOOK = """#!/bin/sh
# Stops tax documents and personal data. Written by tools/check_private.py --install
{python} -c "" 2>/dev/null || {{
  echo "The check for personal data can't run, so git stopped. It was installed with a Python that is gone:" {python} >&2
  echo "Install it again with the one you use now: python tools/check_private.py --install" >&2
  exit 1
}}
exec {python} {check} {flag}
"""


def is_egn(text):
    """True for a valid Bulgarian personal number (date and check digit)."""
    month = int(text[2:4])
    month -= 40 if month > 40 else 20 if month > 20 else 0
    if not (1 <= month <= 12 and 1 <= int(text[4:6]) <= 31):
        return False
    return sum(int(d) * w for d, w in zip(text, WEIGHTS, strict=False)) % 11 % 10 == int(text[9])


def is_iban(text):
    digits = "".join(str(int(c, 36)) for c in text[4:] + text[:4])
    return int(digits) % 97 == 1


def numbers(text):
    """(number, if it has decimals) for every way to read each number, because a miss is worse than a false alarm: "37 250.10" is 250.1
    and 37250.1, and "37,5" is 37, 5 and 37.5. 1234.5 and the like are left out, because everyone writes them as an example."""
    text = WHEN.sub(" ; ", text)
    runs = list(re.finditer(r"\d+", text))
    joined = lambda i, by: 0 <= i < len(runs) - 1 and runs[i + 1].start() - runs[i].end() == 1 and text[runs[i].end()] in by        # one character between two groups of digits
    for i, run in enumerate(runs):
        n, heads, tails = i, [(run[0], run.start())], []           # what stands before the decimals, and where it starts
        while len(runs[n][0]) == 3 and joined(n - 1, SPACES + MARKS) and len(runs[n - 1][0]) < 4 and runs[n - 1][0][0] != "0" and len(heads[-1][0]) < 13:
            whole = runs[n - 1][0] + heads[-1][0], runs[n - 1].start()              # with the thousands in front
            heads = [*heads, whole] if joined(n - 1, SPACES) else [*heads[:-1], whole]
            n -= 1
        if len(heads[-1][0]) > 3 and "123456789".startswith(heads[-1][0]):
            continue
        if joined(i, ".,") and not (len(run[0]) < 4 and len(runs[i + 1][0]) == 3 and joined(i + 1, ".,")):              # "1,250" in 1,250.10 has no decimals
            tails.append((f".{runs[i + 1][0]}", runs[i + 1].end()))
        if not joined(i, ".") and not (joined(i - 1, ".") and len(run[0]) != 3):
            tails.append(("", run.end()))
        for part, end in tails:
            for head, start in heads if text[end:end + 1] != "%" else ():
                if not part or text[run.end()] == "." or not (re.match(r"\S,", text[max(0, start - 2):start]) or re.match(r",\d", text[end:end + 2])):       # 5,37,2 are three columns
                    yield (f"{head}{part}".rstrip("0").rstrip(".") if part else head).lstrip("0"), bool(part)


def distinctive(text):
    """Amounts with at least four digits, and ISINs. Shorter numbers match by chance."""
    return {v for v, decimals in numbers(text) if decimals and len(v.replace(".", "").strip("0")) >= 4} | set(re.findall(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b", text))


def readings(text, table=False):
    """The text as it's written, and with the commas of rows taken for the end of a column."""
    apart = []
    for line in text.split("\n"):
        commas = len(re.findall(r",(?! )", re.sub(r'"[^"]*"', "", line)))              # quotes hold one value together
        apart.append(re.sub(r'"[^"]*"|,', lambda m: " ; " if m[0] == "," else m[0], line) if commas > (0 if table else 3) else line)
    return text, "\n".join(apart)


def dates(text):
    """Every date except the first and last day of a year, as 20310517."""
    out = {"".join(d) for d in re.findall(r"\b(20\d\d)-(\d\d)-(\d\d)", text)}
    out |= {y + m + d for d, m, y in re.findall(r"\b(\d\d)[./](\d\d)[./](20\d\d)\b", text)}
    out |= {y + m + d for m, d, y in re.findall(r"\b(\d\d)/(\d\d)/(20\d\d)\b", text)}
    for d in WRITTEN.findall(text):
        for form in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
            try:
                out.add(datetime.strptime(d.replace(",", ""), form).strftime("%Y%m%d"))
            except ValueError:
                pass
    return {d for d in out if d[4:] not in ("0101", "1231")}


def details(line, case=str):
    """What tells one trade from another: words that can be a ticker, and numbers with at least two digits besides zeros at either end.
    The name of a company and a quantity such as 5 or 100 don't count: next to an invented date they match by chance."""
    line = case(re.sub(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b|\b20\d\d\b", " ", WRITTEN.sub(" ; ", WHEN.sub(" ; ", line))))
    return {*re.findall(r"(?<![^\W_])[A-Z][A-Z0-9]{1,5}(?![^\W_])", line)} - COMMON | {v for v, _ in numbers(line) if len(v.replace(".", "").strip("0")) > 1}


def dated(text, around, case=str):
    """Each date with each detail on its line, or up to `around` lines away, such as "20310517 ABC". A line with a date of its own is
    another record. Where each value of a record has a line and a name, as in JSON, it reaches further."""
    lines, out = text.split("\n"), set()
    days = [dates(line) for line in lines]
    for n, line in enumerate(lines):
        if days[n]:
            reach = 12 if re.fullmatch(r"""[\s{\[-]*["'\w.-]+ *[:=] *\S+""", line) else around
            out |= {f"{day} {word}" for m in range(max(0, n - reach), min(len(lines), n + reach + 1)) if m == n or not days[m] for word in details(lines[m], case) for day in days[n]}
    return out


def only_rates(text):
    """If the text is a table of exchange rates and nothing else: years of working days without a gap, and each rate close to the one before it."""
    if not re.fullmatch(r"date(,[A-Z]{3})+\n(\d{4}-\d\d-\d\d(,(\d{1,3}(\.\d{1,6})?)?)+\n){1000,}", text):
        return False
    head, *rows = [line.split(",") for line in text.splitlines()]
    days = [date.fromisoformat(row[0]) for row in rows]
    rates = [[float(x) for x in row[1:]] for row in rows if any(row[1:]) and all(row)]
    return (all(len(row) == len(head) for row in rows) and len(rates) + sum(not any(row[1:]) for row in rows) == len(rows)
            and all(d.weekday() < 5 for d in days) and all(0 < (b - a).days <= 5 for a, b in pairwise(days))
            and all(abs(y / x - 1) < 0.3 for a, b in pairwise(rates) for x, y in zip(a, b, strict=True)))


def real_values(folder):
    """What the real documents hold, except figures from the law. Dates, with what stands next to them, count only
    from PDF statements, because workbooks and price histories hold nearly every day of the year."""
    import openpyxl
    import pdfplumber
    out = set()
    for path in Path(folder).rglob("*"):
        if path.suffix.lower() == ".pdf":
            with pdfplumber.open(path) as pdf:
                text = "\n".join(p.extract_text() or "" for p in pdf.pages)
            out |= distinctive(text) | (dated(text, 1) if len(dates(text)) <= 100 else set())      # daily interest says nothing about one date
        elif path.suffix.lower() == ".xlsx":
            for sheet in openpyxl.load_workbook(path, data_only=True):
                cells = [c for row in sheet.iter_rows(values_only=True) for c in row if c is not None]
                out |= distinctive("\n".join(str(round(c, 4)) if isinstance(c, float) else str(c) for c in cells))
        elif path.suffix.lower() in (".xml", ".csv", ".txt"):
            text = path.read_text("utf-8", "replace")
            out |= distinctive(text) | distinctive(text.replace(",", "\n")) | distinctive("\n".join(str(int(a) / 100) for a in re.findall(r"<amount>(\d+)</amount>", text)))
    return out - {"1.95583", "255.65"}


def problems(name, data, terms=(), real=(), version="", chance=()):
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
    values = {v for t in readings(text, suffix == ".csv") for v in distinctive(t) | dated(t, 2, str.upper)} if real else set()          # one record can take a few lines, and a ticker small letters
    if hits := sorted(v for v in values & set(real) if not (version and re.fullmatch(r"[\d.]+", v) and f"{version} {v}" in chance)):          # an ISIN never matches by chance
        found.append(f"has {len(hits)} values from your real documents, such as {hits[0]}" + f" (file version {version})" * bool(version))
    return [f"{name}: {f}" for f in found]


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def staged():
    for name in git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").decode().split("\0"):
        if name:
            yield name, git("show", f":{name}"), ""


def history(*commits):
    """Every file version with its id in git, file name, commit message and tag message that the commits lead to."""
    lines = git("rev-list", "--objects", *commits, "--").decode("utf-8", "replace").split("\n")[:-1]
    names = dict(line.partition(" ")[::2] for line in lines)
    out = subprocess.run(["git", "cat-file", "--batch"], input="\n".join(names).encode(), check=True, capture_output=True).stdout
    while out:
        head, _, rest = out.partition(b"\n")
        sha, kind, size = head.decode().split()
        data, out = rest[:int(size)], rest[int(size) + 1:]
        if kind == "blob":
            yield names[sha], data, sha
        elif kind == "tree":
            while data:         # "mode name", a zero byte and the 20 bytes of the object's id
                entry, _, data = data.partition(b"\0")
                data, entry = data[20:], entry.partition(b" ")[2]
                yield f"{names[sha]}/{entry.decode('utf-8', 'replace')}".lstrip("/"), entry, ""
        else:
            yield f"{kind} {sha[:8]}", data, ""


def pushed(lines):
    """What git tells the hook: local name, local id, remote name and remote id of everything that is pushed."""
    new = [(sha, remote) for _, sha, remote, _ in (line.rsplit(" ", 3) for line in lines) if sha.strip("0")]            # all zeros: a branch is deleted
    for _, remote in new:
        yield "the name of the branch or tag", remote.encode(), ""
    if new:
        yield from history(*(sha for sha, _ in new))            # together, so that what they share is checked once


def shared():
    """The .git folder. All worktrees of a clone share it."""
    return Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip())


def install():
    """Writes the hooks, with a copy of this file next to them. A hook in the checked-out files would change with the branch."""
    folder = shared() / "hooks"
    for name in HOOKS:
        if (folder / name).exists() and "check_private.py" not in (folder / name).read_text("utf-8", "replace"):
            sys.exit(f"{folder / name} is a hook of your own. Move it away first. Nothing was installed.")
    folder.mkdir(exist_ok=True)
    (folder / "check_private.py").write_bytes(Path(__file__).read_bytes())
    python, check = (shlex.quote(Path(p).as_posix()) for p in (sys.executable, folder / "check_private.py"))
    for name, flag in HOOKS.items():
        (folder / name).write_text(HOOK.format(python=python, check=check, flag=flag), "utf-8", newline="\n")
        (folder / name).chmod(0o755)
    # Without a setting git uses this folder. A path in the setting would be wrong, and no hook would run, once the clone is moved.
    subprocess.run(["git", "config", "--unset-all", "core.hooksPath"])
    if subprocess.run(["git", "config", "core.hooksPath"], capture_output=True).stdout:
        sys.exit("Your git settings name another folder for hooks (core.hooksPath), so this check would not run. Remove that setting first.")


def main():
    if "--install" in sys.argv:
        install()
        return 0
    setting = lambda name: subprocess.run(["git", "config", f"bgtax.{name}"], capture_output=True, encoding="utf-8").stdout.strip()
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
    if setting("chance") and not Path(setting("chance")).is_file():
        sys.exit(f"{setting('chance')} is missing. It names the amounts that match a real one by chance. Nothing is pushed.")
    chance = {line.strip() for line in Path(setting("chance")).read_text("utf-8-sig").splitlines()} if setting("chance") else ()
    source = [("text", sys.stdin.buffer.read(), "")] if "--text" in sys.argv else pushed(lines) if "--pushed" in sys.argv else history("HEAD") if "--history" in sys.argv else staged()
    found = list(dict.fromkeys(p for name, data, version in source for p in problems(name, data, terms, real, version, chance)))
    for p in found:
        print("BLOCKED", p, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
