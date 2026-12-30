import pytest
from tools import read_issue
from tools.read_issue import render, why_not


def issue(author="owner", labels=("P1",), **more):
    return {"number": 1, "title": "Something", "body": "It crashes", "state": "open", "user": author and {"login": author},
            "labels": [{"name": n} for n in labels]} | more


def test_the_owners_issue_is_ready_unless_it_waits():
    assert why_not(issue(), "owner") is None
    for label in ("needs-triage", "private-data", "needs-owner", "on-hold"):
        assert why_not(issue(labels=("P1", label)), "owner")
    assert why_not(issue(labels=()), "owner") and why_not(issue(state="closed"), "owner") and why_not(issue(pull_request={}), "owner")


def test_an_issue_by_someone_else_is_never_ready():
    for author in ("stranger", "github-actions[bot]", None):
        assert why_not(issue(author), "owner")


def test_leaves_out_comments_by_others():
    comments = [{"user": u and {"login": u}, "body": f"from {u}"} for u in ("stranger", None, "owner", "github-actions[bot]")]
    shown = render(issue(), comments, "owner")
    assert "It crashes" in shown and "from owner" in shown and shown.count("from ") == 1


def ask(monkeypatch, capsys, *args):
    """Runs the command against a pretend GitHub with two pages of everything."""
    mine = issue(number=7, title="Mine")
    first = [issue("stranger", number=8, title="Theirs"), issue(number=9, title="Later", labels=("P3", "active"))]
    says = lambda who, text: {"user": {"login": who}, "body": text}
    answers = {"/7": mine, "/8": first[0], "?state=open&per_page=100&page=1": first, "?state=open&per_page=100&page=2": [mine],
               "/7/comments?per_page=100&page=1": [says("stranger", "Theirs")], "/7/comments?per_page=100&page=2": [says("owner", "Go on")]}
    monkeypatch.setattr(read_issue, "REPO", "owner/app")
    monkeypatch.setattr(read_issue, "fetch", lambda path: answers.get(path, []))
    monkeypatch.setattr(read_issue.sys, "argv", ["read_issue", *args])
    read_issue.main()
    return capsys.readouterr().out


def test_lists_only_what_is_ready_with_the_most_urgent_first(monkeypatch, capsys):
    assert ask(monkeypatch, capsys) == "P1 #7 Mine\nP3 #9 Later (active: someone is working on it)\n"


def test_prints_one_issue_and_refuses_a_strangers(monkeypatch, capsys):
    shown = ask(monkeypatch, capsys, "7")
    assert "Go on" in shown and "Theirs" not in shown and ask(monkeypatch, capsys, "#7") == shown
    with pytest.raises(SystemExit) as refused:
        ask(monkeypatch, capsys, "8")
    assert "Theirs" not in str(refused.value)


@pytest.mark.parametrize("given", ["seven", "", "#", "-7", "7 8", "/7", "²", "7" * 5000])
def test_anything_but_a_number_gets_a_short_answer(monkeypatch, capsys, given):
    with pytest.raises(SystemExit, match="Give the number of one issue"):
        ask(monkeypatch, capsys, given)
