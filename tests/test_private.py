import shutil
import subprocess
import sys
from pathlib import Path

import pytest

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
    for text in ("on May 17, 2031", "17.05.2031", "2031-05-17"):
        assert problems("issue", text.encode(), (), {"20310517"}), text
    assert not problems("issue", b"2031-12-31 and 10.00", (), real)


@pytest.fixture
def repo(tmp_path):
    """A repository on the branch "clean", with a remote and the word "Quillfeather" on the private list."""
    git = lambda *a: subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", *a], cwd=tmp_path / "work", capture_output=True, text=True)
    (tmp_path / "work").mkdir()
    (tmp_path / "terms").write_text("Quillfeather\nПерушинка\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "remote")], check=True)
    git("init", "-q", "-b", "clean")
    for name in ("tools", ".githooks"):
        shutil.copytree(ROOT / name, tmp_path / "work" / name, ignore=shutil.ignore_patterns("__pycache__"))
    for setting in (("bgtax.terms", str(tmp_path / "terms")), ("i18n.logOutputEncoding", "utf-8")):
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


def test_a_branch_can_be_deleted(repo):
    git, commit = repo
    assert git("push", "origin", "clean:old").returncode == 0
    assert git("push", "origin", "--delete", "old").returncode == 0
