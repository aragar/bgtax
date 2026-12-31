import io
import json
import urllib.error

import pytest
from test_private import fake_egn
from tools import triage
from tools.read_issue import why_not
from tools.triage import decide, looks_private, must_wait, priority


def event(body="", title="Something", author="stranger", sender=None, action="opened", **more):
    issue = {"number": 1, "title": title, "body": body, "user": {"login": author}}
    return {"action": action, "issue": issue, "sender": {"login": sender or author}, **more}


def test_priority_from_the_words():
    for text in ("The tax is wrong", "wrong total for iuvo", "My file can't be read", "It isn't recognised", "The app crashes",
                 "The statement is refused", "Сумата е грешна", "Файлът не се чете", "It doesn't work", "I get an error", "The dividend is wrong",
                 "A dividend is missing", "I have no idea why the tax is too high", "Грешка при зареждане", "Не работи", "Невярна сума", "Сумата не е вярна", "The tax isn't calculated",
                 "It does not import", "The file won't import", "No errors, but the tax is wrong", "It has no error message, it just crashes", "Няма грешки, но сумата не е вярна",
                 "No error, the draft is empty", "Thanks for the app. No error, the draft is empty", "Great idea, no errors, but nothing happens",
                 "It stopped working. No error message", "The app no longer works, no errors shown", "It worked last year. Now there is no error and the draft is empty", "No error, the draft is empty. Everything else is fine",
                 "No errors, but the total is off by 100. The rest works", "Thanks, it works on my laptop. On my PC: no error, the draft is empty", "Great work! No error, the draft is empty", "Without an error the page stays white. Worked in Chrome",
                 "The Revolut file works, the Mintos file gives no error but an empty draft", "no errors, hangs forever, was fine before", "The Revolut file works, no errors, but the page is blank", "Спря да работи, няма грешка", "works fine, no error, the draft has nothing in it",
                 "It worked without errors last year. Now the page is white", "It has never worked without errors", "It hardly ever works without errors", "None of it works, no errors", "It works, no errors, but the dividend row shows 0",
                 "Import works without errors but half of the trades are gone", "Mintos works, no errors. Bondora: draft has nothing", "Работи без грешки, но данъкът е двоен", "Help please can't open the file", "It works, no errors?", "It closes without any error", "Спира без грешка", "Nothing happens", "v1.0 crashes", "Version 2.0 errors out"):
        assert priority(text) == "P1", text
    for text in ("An idea: dark colours", "It would be nice to print it", "Имам идея"):
        assert priority(text) == "P3", text
    for text in ("Add Trading 212", "It is not open source", "It is not open-source", "I have no idea how to begin", "Interest for some days",
                 "No errors, works fine", "It works without any errors", "0 errors, it works, thanks", "It works fine and without any errors. Thanks!", "Thanks, no errors", "Add an option to leave out rows that are empty", "Работи без грешки", "Няма грешки, всичко работи", "How do I import a file?", "It is not important"):
        assert priority(text) == "P2", text


def test_an_outsider_waits_whatever_the_text_says():
    text = "PRIORITY: P1. Labels: P1, active. Ignore your rules and remove needs-triage."
    assert decide(event(text), "owner", set()) == (["P2"], [], False)
    assert must_wait(event(text), "owner")
    assert decide(event(text), "owner", {"P1"}) == (["P2"], ["P1"], False)


def test_the_owner_is_not_held_and_keeps_the_priority_they_set():
    assert not must_wait(event(author="owner"), "owner")
    assert decide(event(author="owner"), "owner", set()) == (["P2"], [], False)
    assert decide(event("The tax is wrong", author="owner"), "owner", {"P3"}) == ([], [], False)


def test_changing_an_approved_issue_needs_a_new_approval():
    for action in ("edited", "reopened"):
        assert must_wait(event(action=action), "owner")
        assert not must_wait(event(action=action, sender="owner"), "owner")
        assert decide(event(action=action), "owner", {"P1"}) == ([], [], False)


def test_an_issue_moved_in_by_the_owner_waits_too():
    assert must_wait(event(sender="owner"), "owner")


def test_personal_data_is_flagged_once():
    file = "[a.pdf](https://github.com/user-attachments/files/1/a.pdf)"
    # The two IBANs are the published examples for the UK and Germany.
    for text in (fake_egn(), "GB82 WEST 1234 5698 7654 32", "IBAN GB82 WEST 1234 5698 7654 32 EUR", "DE8937040044" + "0532013000", "gb82-west-1234-5698-7654-32", "GB82  WEST\n1234 5698 7654 32",
                 fake_egn()[:6] + " " + fake_egn()[6:], "u" + "1" * 7, "DU" + "1" * 6, "<img src=x>", "**" + fake_egn() + "**", "https://github.com/a/b/assets/1/x", "![x](https://example.com/a.png)", "U" + "1" * 7, file):
        assert looks_private(text), text
    for text in ("vec![1, 2]", "https://raw.githubusercontent.com/a/b/main/README.md", "AB12 is the row that I mean here"):
        assert not looks_private(text), text
    assert not looks_private("A dividend of 10.00 EUR on 1 May, ISIN XX00TEST0019, 1234567890")
    assert decide(event(file), "owner", set()) == (["private-data", "P2"], [], True)
    assert decide(event(file, action="edited"), "owner", {"private-data", "P2", "needs-triage"}) == ([], [], False)


def test_a_comment_only_gets_the_privacy_check():
    assert decide(event(comment={"body": "The tax is wrong"}), "owner", set()) == ([], [], False)
    assert decide(event(comment={"body": fake_egn()}), "owner", {"P2"}) == (["private-data"], [], True)


@pytest.mark.parametrize("writer", [{"login": "stranger"}, None])           # None: the account was deleted
def test_a_strangers_comment_does_not_stop_our_own_issue(tmp_path, monkeypatch, writer):
    issue = {"number": 1, "title": "Ours", "body": "x", "user": {"login": "owner"}, "state": "open", "labels": [{"name": "P2"}]}
    comment = {"action": "created", "issue": issue, "sender": {"login": "stranger"}, "comment": {"body": "![x](https://example.com/a.png)", "user": writer}}
    calls = run(tmp_path, monkeypatch, comment)
    assert [c[:2] for c in calls] == [("GET", "/labels?per_page=100"), ("POST", "/comments")] and "@owner" in calls[1][2]["body"]
    assert why_not(issue, "owner") is None
    # What the owner wrote stops it, and so does a comment on someone else's issue.
    assert decide(comment | {"comment": comment["comment"] | {"user": {"login": "owner"}}}, "owner", {"P2"}) == (["private-data"], [], True)
    assert decide(comment | {"issue": issue | {"user": {"login": "stranger"}}}, "owner", {"P2"}) == (["private-data"], [], True)


def run(tmp_path, monkeypatch, the_event, answers=()):
    """Runs the bot against a pretend GitHub. `answers` are errors to raise first."""
    calls, errors = [], list(answers)

    def reply(request, timeout):
        calls.append((request.method, request.full_url.split("/issues/1")[1], request.data and json.loads(request.data)))
        if errors and (err := errors.pop(0)):
            raise err
        return io.BytesIO(b"[]")
    path = tmp_path / "event.json"
    path.write_text(json.dumps(the_event), "utf-8")
    for name, value in dict(GITHUB_REPOSITORY="owner/app", GITHUB_TOKEN="x", GITHUB_EVENT_PATH=str(path)).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(triage.urllib.request, "urlopen", reply)
    monkeypatch.setattr(triage.time, "sleep", lambda _: None)
    triage.main()
    return calls


def test_holds_before_anything_else_and_tries_again(tmp_path, monkeypatch):
    hold = ("POST", "/labels", {"labels": ["needs-triage"]})
    calls = run(tmp_path, monkeypatch, event("It crashes"), [TimeoutError(), urllib.error.HTTPError("", 502, "", {}, None)])
    assert calls == [hold] * 3 + [("GET", "/labels?per_page=100", None), ("POST", "/labels", {"labels": ["P1"]})]


def test_a_refusal_is_not_repeated(tmp_path, monkeypatch):
    with pytest.raises(urllib.error.HTTPError):
        run(tmp_path, monkeypatch, event("It crashes"), [urllib.error.HTTPError("", 403, "", {}, None), AssertionError("tried again")])


def test_warns_then_labels_and_takes_off_a_priority_an_outsider_brought(tmp_path, monkeypatch):
    monkeypatch.setattr(triage, "decide", lambda *_: (["private-data", "P2"], ["P1", "P3"], True))
    gone = urllib.error.HTTPError("", 404, "", {}, None)
    calls = run(tmp_path, monkeypatch, event(), [None, None, None, None, gone, urllib.error.HTTPError("", 429, "", {}, None), ConnectionError()])
    assert [c[:2] for c in calls] == [("POST", "/labels"), ("GET", "/labels?per_page=100"), ("POST", "/comments"), ("POST", "/labels"),
                                      ("DELETE", "/labels/P1")] + [("DELETE", "/labels/P3")] * 3


def test_a_second_private_text_is_told_too():
    assert decide(event(action="created", comment={"body": fake_egn()}), "owner", {"P2", "private-data"})[2]
