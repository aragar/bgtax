"""The job that deletes finished branches, tried on a repository made up for the test."""
import re
import subprocess
from pathlib import Path
from textwrap import dedent

JOB = Path(__file__).parents[1] / ".github" / "workflows" / "branches.yml"


def test_only_finished_todo_branches_are_deleted(tmp_path):
    def git(*words, at="work"):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *words], cwd=tmp_path / at, check=True, capture_output=True, text=True).stdout.split()

    def commit(branch):
        git("switch", "-q", "-C", branch)
        git("commit", "-q", "--allow-empty", "-m", branch)

    (tmp_path / "work").mkdir()
    git("init", "-q", "-b", "main")
    commit("todo/1-finished")
    commit("todo/2-finished-too")
    git("branch", "other/3-finished")
    commit("main")
    commit("todo/4-not-merged")
    git("branch", "todo/0-changed-meanwhile", "main")
    git("switch", "-q", "main")
    git("clone", "-q", "--bare", "work", "hub", at=".")
    git("clone", "-q", "hub", "runner", at=".")
    git("push", "-q", "../hub", "todo/4-not-merged:todo/0-changed-meanwhile")   # after the job looked
    script = dedent(re.search(r"- run: \|\n(.*)", JOB.read_text("utf-8"), re.S)[1])
    said = subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path / "runner", check=True, capture_output=True, text=True).stdout
    assert said.split("\n") == ["::warning::todo/0-changed-meanwhile stays", ""]
    assert git("for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads", at="hub") == ["main", "other/3-finished", "todo/0-changed-meanwhile", "todo/4-not-merged"]
