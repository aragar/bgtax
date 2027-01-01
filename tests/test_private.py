import os
import re
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from time import perf_counter

import pytest

import pdfs
from tools import check_private
from tools.check_private import WEIGHTS, problems, real_values

ROOT = Path(__file__).resolve().parents[1]


def fake_egn():
    head = "990101000"          # invented; the check digit is worked out here, so no full number is stored
    return head + str(sum(int(d) * w for d, w in zip(head, WEIGHTS)) % 11 % 10)


def test_blocks_personal_data():
    assert problems("a.py", fake_egn().encode())
    assert problems("a.py", ("U" + "1" * 7).encode())
    assert problems("a.pdf", b"") and problems("x/a.csv", b"")
    assert problems("a.md", "Иван Тестов".encode(), ["иван тестов"])


def test_allows_code_and_reference_tables():
    assert not problems("src/bgtax/data/mics.csv", b"mic,name") and not problems("a.py", b"x = 1234567890123")


def test_a_real_value_in_disguise_is_blocked(tmp_path):
    (tmp_path / "statement.csv").write_text("2031-05-17,4321.09,XX00TEST0019\n2031-12-31,10.00\n")
    real = real_values(tmp_path)
    assert real == {"4321.09", "XX00TEST0019"}
    for text in ("total 4 321,09 EUR", "4,321.09", "XX00TEST0019"):
        assert problems("issue", text.encode(), (), real), text
    assert not problems("issue", b"2031-12-31 and 10.00", (), real)


def statement(folder, rows):
    pdfs.pdf(folder / "statement.pdf", *(pdfs.lines("\n".join(rows[n:n + 40])) for n in range(0, len(rows), 40)))


def test_a_date_counts_only_with_something_else_from_the_same_record(tmp_path):
    statement(tmp_path, ["ABC until 2031-12-31", "2031-05-17, 10:41:52 ABC NYSE BUY 37 for 2.50 USD 0.00 1 100", "2031-05-18 1,250 12.5%", "DEF Company", "19 May 2031 GHI 2031"])
    real = real_values(tmp_path)
    assert real == {"20310517 ABC", "20310517 37", "20310517 2.5", "20310518 DEF", "20310517 1100", "20310518 1.25", "20310518 1250", "20310519 GHI", "20310519 DEF"}     # DEF is on a line without a date, so it can belong to both. But not the time, the market, a percentage, a year, 0, 1 or 100
    for text in ("on May 17, 2031", "17.05.2031 BUY 10 XYZ 0.00 USD, NYSE", "2031-05-17 DEF", "2031-05-18 ABC 37", "2031-12-31 ABC 37", "ABC 37 2.50", "2031-05-17 abcd 137 3.7 37% 3707", "On 2031-05-17 I asked for the common cash of Def Inc"):
        assert not problems("issue", text.encode(), (), real), text
    assert not problems("issue", b"17 May 2031, or May 17, 2031", (), {"20310517 17"})                # the day itself is no detail
    for text in ("37 pieces on May 17, 2031", "17 May 2031 at 2,50", "17.05.2031 ABC", "05/17/2031 abc", "2031-05-18 1 250,00 and 1250", "2031-05-18 1.250", "2031-05-17 x37", "2031-05-17,37,5", "2031-05-17T10:00 37pcs", "37\nof\n2031-05-17", "20310517_ABC 2031-05-17"):
        assert problems("issue", text.encode(), (), real), text
    assert not problems("issue", b"2031-05-17\n\n\n37", (), real)                 # three lines away is another record
    assert problems("a.toml", b"day = 2031-05-17\nkind = 'buy'\nnote = ''\nunits = 37", (), real)
    assert problems("a.yaml", b"- day: 2031-05-17\n  kind: buy\n  note: none\n  units: 37", (), real)
    keys = '{"day": "2031-05-17",\n' + "".join(f' "k{n}": 0,\n' for n in range(9)) + ' "quantity": 37}'
    assert problems("a.json", keys.encode(), (), real) and not problems("a.json", keys.replace("37", "38").encode(), (), real)          # one line for each value
    assert problems("a/data.csv", b"day,quantity\n2031-05-17,37,5", (), real) == ["a/data.csv: file type is not allowed", "a/data.csv: has 1 values from your real documents, such as 20310517 37"]


def test_an_amount_is_found_with_another_number_in_front_of_it(tmp_path):
    statement(tmp_path, ["ABC BUY 37 4321.09 -21 250.10", "DEF 12 321,09 45,50", "2031-05-17 610.30 1 243 576.80", "10:41 740,20 17.05.2031 890.60 5,908.07", "7777.01-10.25"])
    assert {v for v in real_values(tmp_path) if " " not in v} == {"4321.09", "250.1", "21250.1", "321.09", "12321.09", "610.3", "1243576.8", "243576.8", "576.8", "740.2", "890.6", "5908.07", "7777.01", "10.25"}
    real = {"4321.09", "250.1", "56789.01"}
    for text in ("4321.09", "4.321,09", "4 321,09", "4\u202f321,09", "4'321.09", "5 4321.09", "4 250.10", "f(10,4321.09)", "2031-05-18 250.10", "18 May 2031 250.10", "10:41:52 250.10", "x 56 789.01", "EUR4321.09", "4321.09EUR",
                 "4321.09-10.25", "10.25-4321.09", "4321.09/2", "4321.09,250.11,7", "10:41,250.10", "17.05.2031,250.10", "09-10.25 250.10"):
        assert problems("issue", text.encode(), (), real), text
    for text in ("4,250.10", "32 1.09", "14321.09", "04.05.2031", "4321.091", "250.10%", "1234.5 1 234.5 12345.67"):          # the last ones are what everyone writes as an example
        assert not problems("issue", text.encode(), (), real | {"1234.5", "12345.67"}), text
    for name in ("tests/a.txt", "a.py", "issue"):                                    # a row of a CSV: the comma stands between two values, but not inside quotes
        assert problems(name, b"Trades,Data,Order,ABC,37,250.10,1", (), real) and problems(name, b'Trades,Data,Order,ABC,"4,321.09",1', (), real)
        assert not problems(name, b"1,250.10 2,250.10 3,250.10", (), real) and not problems(name, b'Trades,Data,Order,ABC,"37,250.10",1', (), real)


@pytest.mark.parametrize("rows, texts", [
    (["ABC 2031-05-17, 10:41:52 37 1,250.10 1,251.00 -46,253.70 -1.00 46,254.70 0.00"], ["proceeds 46,253.70", "46253.70", "basis=46254.70"]),
    (["ABC 17.05.2031 37 2,50 92,50 0,00 4321,09"], ["4321,09", "4321.09", "4 321,09", "ABC 1 2,50 2,50 0,00 4321,09", "1,250.10 2,250.10 3,250.10 4,321.09"]),
    (["Total 4,321.09"], ["ABC;37;2,50;92,50;0,35;4321,09", "ABC\t37\t2,50\t92,50\t0,35\t4321,09", "|ABC|37|2,50|92,50|0,35|4321,09|", "ABC;37;1,250.10;2,250.10;3,250.10;4,321.09",
                         "<a>2,50</a><b>92,50</b><c>0,35</c><d>4321,09</d>", "Total (a,b,c,d): 4,321.09", "row = ('ABC',37,'2,50','92,50','4321,09')", "2,50/92,50/0,35/4321,09", "2,50, 92,50, 0,35, 4321,09", "4321,09,EUR", "Платих 4321,09,а данъкът е друг", "at 4321.09:10:41", "paid 4321,09:10:41:52"]),
    (["paid 52031,10"], ["paid 52031,10:41", "52031,10:41:52"]),
    (["-12,34"], ["x;-12,34:56", "10-12,34:56", "2031-05-18 ABC -12,34:56:07"]),
    (["ABC 1,5 250,10", "Interest 0,5 618,27 12,40"], ["250,10", "250.10", "618.27", "ABC,37 618,27", "Mintos,12 618,27", "2031-05-18 ABC 0,25 618,27", "1,50 250,10", "ABC,5 250,10 EUR"]),
    (["12 Shares 2045.67", "Interest 4321.09 Tax 2031", "Paid 618.27 March 2031"], ["2045.67", "4321.09", "618.27", "Total 4321.09 Year 2031", "sum 4321.09:12", "12 March 2045,67"]),
    (["Deposit 4321.00 EUR", "Total 7,306.00"], ["4321.00", "4 321,00", "7306.00"]),
    (["Fee 2345.67"], ["2345.67"])])
def test_no_amount_is_lost_between_other_numbers(tmp_path, rows, texts):
    statement(tmp_path, rows)
    for text in texts:
        assert problems("issue", text.encode(), (), real_values(tmp_path)), text


def test_a_table_of_the_records_is_read_column_by_column(tmp_path):
    (tmp_path / "a.csv").write_text('2031-05-17,37,250.10\nABC,5,908.07\n"4,321.09",1\n')
    assert {"250.1", "908.07", "4321.09"} <= real_values(tmp_path)


@pytest.mark.parametrize("text", ["1" * 300_000, "1 " * 150_000, "123," * 100_000, "123 " * 100_000, "a" * 300_000, '"' * 99_999, '"day": "2031-05-17",' * 5_000])
def test_a_very_long_line_does_not_take_long(text):
    begin = perf_counter()
    problems("issue", text.encode(), (), {"4321.09"})
    assert perf_counter() - begin < 10


def test_a_statement_with_interest_for_every_day_says_nothing_about_a_date(tmp_path):
    days = [date(2031, 2, 1) + timedelta(n) for n in range(101)]
    statement(tmp_path, [f"{d} ABC 0.12" for d in days])
    assert real_values(tmp_path) == set()
    statement(tmp_path, [f"{d} ABC 0.12" for d in days[:100]])
    assert len(real_values(tmp_path)) == 200


def test_the_table_of_exchange_rates_may_hold_what_real_documents_hold():
    name, real = "src/bgtax/data/rates.csv", {"124.45"}
    days = [d for n in range(1600) if (d := date(2027, 1, 1) + timedelta(n)).weekday() < 5]
    table = lambda rows: ("date,USD,HUF\n" + "".join(f"{row}\n" for row in rows)).encode()
    rows = [f"{d},," if n % 90 == 7 else f"{d},1.0{n % 9}25,12{n % 9}.45" for n, d in enumerate(days)]         # an empty row: nothing was published
    assert not problems(name, table(rows), (), real)
    for bad in ("2031-05-20,4321.09,124.45", "2031-05-20,1.0625,paid", "2031-05-20,1.0625,", "2031-05-20,1.0625", "2031-05-20,12.06,120.45", "2031-05-24,1.0625,120.45", "2031-06-20,1.0625,120.45", "2031-05-16,1.0625,120.45"):
        assert problems(name, table([*rows, bad]), (), real), bad                       # an amount, a word, a gap, a jump, a Saturday, days left out, a day twice
    assert problems(name, table(rows[-10:]), (), real) and problems("src/bgtax/data/other.csv", table(rows), (), real)
    assert problems(name, table(rows), ("2031-05-16",), ())                              # your private list always counts


@pytest.mark.parametrize("row", ["2031-06-01,4321.09,1.5", "2031-06-01;4321,09", 'x,"4,321.09"', 'ABC,"May 17, 2031"', "2031-05-17,ABC,1"])
def test_values_in_a_table_with_commas_are_compared(row):
    assert problems("src/bgtax/data/other.csv", f"a,b\n{row}\n".encode(), (), {"4321.09", "20310517 ABC"})


@pytest.fixture
def repo(tmp_path):
    """A repository on the branch "clean", with a remote and the word "Quillfeather" on the private list."""
    git = lambda *a: subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", *a], cwd=tmp_path / "work", capture_output=True, encoding="utf-8", errors="replace")
    (tmp_path / "work").mkdir()
    (tmp_path / "лични").write_text("Quillfeather\nПерушинка\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "remote")], check=True)
    git("init", "-q", "-b", "clean")
    shutil.copytree(ROOT / "tools", tmp_path / "work" / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    for setting in (("bgtax.terms", str(tmp_path / "лични")), ("i18n.logOutputEncoding", "utf-8")):
        git("config", *setting)
    subprocess.run([sys.executable, "tools/check_private.py", "--install"], cwd=tmp_path / "work", check=True)
    shutil.copy(ROOT / ".gitignore", tmp_path / "work")
    git("remote", "add", "origin", str(tmp_path / "remote"))
    git("add", "-A")
    assert git("commit", "-qm", "start").returncode == 0

    def commit(branch, name, text, message="more"):
        git("checkout", "-q", "-b", branch, "clean")
        (tmp_path / "work" / name).write_text(text)
        git("add", "-f", name)
        assert git("commit", "-q", "--no-verify", "-m", message).returncode == 0
        git("checkout", "-q", "clean")
    return git, commit


@pytest.mark.parametrize("name, text, message", [("a.txt", "for Quillfeather", "more"), ("a.txt", "x", "for Quillfeather"), ("Quillfeather.txt", "x", "more"), ("a.pdf", "x", "more")])
def test_a_branch_that_is_not_checked_out_is_checked_when_pushed(repo, name, text, message):
    git, commit = repo
    commit("other", name, text, message)
    for ref in ("other", "other:main"):
        result = git("push", "origin", ref)
        assert result.returncode and "BLOCKED" in result.stderr
    assert git("push", "origin", "clean").returncode == 0           # the current branch is fine, so it can go


def test_branches_that_are_pushed_together(repo, monkeypatch):
    """Each of them counts, whatever its place. What they share is read once."""
    git, commit = repo
    for name, text in (("one", "x"), ("two", "for Quillfeather"), ("three", "y")):
        commit(name, f"{name}.txt", text)
    for order in (("one", "two", "three"), ("two", "one"), ("three", "two")):
        result = git("push", "origin", *order)
        assert result.returncode and "two.txt" in result.stderr and not git("ls-remote", "origin").stdout
    shas, asked = [git("rev-parse", name).stdout.strip() for name in ("one", "three", "clean")], []
    monkeypatch.setattr(check_private, "history", lambda *commits: asked.append(commits) or [])
    assert [x[1] for x in check_private.pushed([f"refs/heads/b{i} {sha} refs/heads/b{i} {'0' * 40}" for i, sha in enumerate([*shas, "0" * 40])])] == [b"refs/heads/b0", b"refs/heads/b1", b"refs/heads/b2"]
    assert asked == [tuple(shas)] and not list(check_private.pushed([f"(delete) {'0' * 40} refs/heads/b0 {shas[0]}"])) and len(asked) == 1
    assert git("push", "origin", "one", "three", "clean").returncode == 0


def test_names_of_branches_and_tag_messages_are_checked(repo, monkeypatch):
    git, commit = repo
    monkeypatch.setenv("PYTHONIOENCODING", "cp1251")          # as on Windows
    for name in ("Quillfeather", "Перушинка"):
        assert "BLOCKED" in git("push", "origin", f"clean:refs/heads/{name}").stderr
    git("tag", "-a", "v1", "-m", "for Quillfeather")
    assert "BLOCKED" in git("push", "origin", "v1").stderr


def test_a_word_that_was_removed_again_is_still_in_the_history(repo):
    git, commit = repo
    commit("other", "a.txt", "for Quillfeather")
    git("checkout", "-q", "other")
    git("rm", "-q", "a.txt")
    git("commit", "-q", "--no-verify", "-m", "gone")
    assert "a.txt" in git("push", "origin", "other").stderr


def test_the_check_runs_from_a_branch_that_never_had_it(repo):
    git, commit = repo
    commit("other", "a.txt", "for Quillfeather")
    git("checkout", "-q", "--orphan", "older")
    git("rm", "-rqf", ".")
    assert "BLOCKED" in git("push", "origin", "other").stderr


def test_another_worktree_uses_the_same_private_list(repo, tmp_path):
    git, commit = repo
    git("config", "--unset", "bgtax.terms")
    (tmp_path / "work" / "private-terms.txt").write_text("Quillfeather\n")
    commit("other", "a.txt", "for Quillfeather")
    git("worktree", "add", "-q", str(tmp_path / "second"), "other")
    assert "BLOCKED" in subprocess.run(["git", "push", "origin", "other"], cwd=tmp_path / "second", capture_output=True, text=True).stderr


def test_a_hook_of_your_own_is_not_replaced(repo, tmp_path):
    hook = tmp_path / "work" / ".git" / "hooks" / "pre-push"
    hook.write_text("#!/bin/sh\necho mine\n")
    assert subprocess.run([sys.executable, "tools/check_private.py", "--install"], cwd=tmp_path / "work", capture_output=True).returncode
    assert "mine" in hook.read_text()


def script(path, text):
    """A program for the shell. Git for Windows runs it too."""
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"#!/bin/sh\n{text}\n", "utf-8", newline="\n")
    path.chmod(0o755)


def add_and_commit(git, tmp_path, name):
    (tmp_path / "work" / name).write_text("x")
    git("add", "-f", name)
    return git("commit", "-qm", "more")


def test_the_hooks_need_no_python3(repo, tmp_path, monkeypatch):
    git, commit = repo
    for name in ("python3", "python"):
        script(tmp_path / "bin" / name, "exit 127")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    assert add_and_commit(git, tmp_path, "a.txt").returncode == 0
    assert git("push", "origin", "clean").returncode == 0
    stopped = add_and_commit(git, tmp_path, "a.pdf")
    assert stopped.returncode and "BLOCKED a.pdf" in stopped.stderr


def test_a_python_that_is_gone_is_named(repo, tmp_path, monkeypatch):
    git, commit = repo
    python = tmp_path / "Ема's $HOME" / "python"
    script(python, f'exec "{Path(sys.executable).as_posix()}" "$@"')
    monkeypatch.chdir(tmp_path / "work")
    monkeypatch.setattr(sys, "executable", str(python))
    check_private.install()
    assert add_and_commit(git, tmp_path, "a.txt").returncode == 0
    assert "BLOCKED a.pdf" in add_and_commit(git, tmp_path, "a.pdf").stderr
    git("rm", "-qf", "a.pdf")
    python.unlink()
    for stopped in (add_and_commit(git, tmp_path, "b.txt"), git("push", "origin", "clean")):
        assert stopped.returncode and python.as_posix() in stopped.stderr and "--install" in stopped.stderr


def test_a_moved_clone_does_not_push_unchecked(repo, tmp_path):
    git, commit = repo
    commit("other", "a.txt", "for Quillfeather")
    (tmp_path / "work").rename(tmp_path / "moved")
    result = subprocess.run(["git", "push", "origin", "other"], cwd=tmp_path / "moved", capture_output=True, text=True)
    assert result.returncode and "check_private.py" in result.stderr


def test_a_setting_for_another_hooks_folder_is_reported(repo, tmp_path, monkeypatch):
    (tmp_path / "global").write_text("[core]\n\thooksPath = /elsewhere\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "global"))
    done = subprocess.run([sys.executable, "tools/check_private.py", "--install"], cwd=tmp_path / "work", capture_output=True, text=True)
    assert done.returncode and "core.hooksPath" in done.stderr


def test_an_invented_statement_that_shares_only_a_date_with_a_real_one_passes(repo, tmp_path):
    git, commit = repo
    (tmp_path / "real").mkdir()
    statement(tmp_path / "real", ["2031-05-17 ABC BUY 37 2.50"])
    git("config", "bgtax.records", str(tmp_path / "real"))
    check = lambda: subprocess.run([sys.executable, "tools/check_private.py", "--history"], cwd=tmp_path / "work", capture_output=True, text=True)
    for name, text, stopped in (("fine", "2031-05-17 XYZ BUY 21 6.40", False), ("copied", "2031-05-17 ABC BUY 21 6.40", True)):
        commit(name, f"{name}.txt", text)
        assert ("BLOCKED" in git("push", "origin", name).stderr) == stopped
        git("checkout", "-q", name)
        assert ("BLOCKED" in check().stderr) == stopped
        (tmp_path / "work" / "next.txt").write_text(text)
        git("add", "next.txt")
        done = git("commit", "-qm", "next")
        assert ("BLOCKED" in done.stderr) == stopped == bool(done.returncode)
        git("reset", "-q", "--hard", "clean")


def test_only_the_named_match_passes(repo, tmp_path):
    """7391.25, 682.35 and an ISIN are in a real document. The first one is named for one version of one file, so it stops the push in another version, and so does another one in the same version."""
    git, commit = repo
    (tmp_path / "real").mkdir()
    (tmp_path / "real" / "a.txt").write_text("7391.25\n682.35\nXX00TEST0027")
    git("config", "bgtax.records", str(tmp_path / "real"))
    for name, text in (("one", "5 * 1478.25 = 7391.25"), ("two", "1 + 7390.25 = 7391.25"), ("both", "7391.25 and 682.35"), ("isin", "XX00TEST0027")):
        commit(name, "a.txt", text)
    push = lambda name: git("push", "origin", name).stderr
    ids = {name: re.search(r"a\.txt: has \d values .* \(file version (\w{40})\)", push(name))[1] for name in ("one", "two", "both", "isin")}
    assert ids == {name: git("rev-parse", f"{name}:a.txt").stdout.strip() for name in ids}
    named = tmp_path / "chance"
    git("config", "bgtax.chance", str(named))
    assert "chance is missing" in push("one")
    named.write_text(f"{ids['one']} 7391.25\n{ids['both']} 7391.25\n{ids['isin']} XX00TEST0027\n 7391.25\n7391.25\n")
    assert "BLOCKED" in push("two") and "has 1 values from your real documents, such as 682.35 " in push("both") and "BLOCKED" in push("isin")
    assert git("push", "origin", "one").returncode == 0
    # The name of a branch, the text of an issue and a file that isn't committed yet can still be changed, so nothing lets them pass.
    assert "BLOCKED the name of the branch" in push("one:b-7391.25")
    check = subprocess.run([sys.executable, "tools/check_private.py", "--text"], cwd=tmp_path / "work", input="5 * 1478.25 = 7391.25", capture_output=True, text=True)
    assert check.returncode and "BLOCKED text" in check.stderr
    (tmp_path / "work" / "b.txt").write_text("5 * 1478.25 = 7391.25")
    git("add", "b.txt")
    assert "BLOCKED b.txt" in git("commit", "-qm", "more").stderr
    git("config", "bgtax.terms", str(tmp_path / "real" / "a.txt"))
    assert "contains a term from your private list" in push("one:new")          # only the comparison with the documents knows the file


def test_a_branch_can_be_deleted(repo):
    git, commit = repo
    assert git("push", "origin", "clean:old").returncode == 0
    assert git("push", "origin", "--delete", "old").returncode == 0
