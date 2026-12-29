"""Give each new issue a priority. Run by .github/workflows/triage.yml.

Fixed rules only: the text of an issue is matched against word lists and never followed, whatever it says.
An issue from anyone but the owner also gets `needs-triage`, and nobody works on it until the owner removes that.
A text that looks like it holds personal data gets `private-data` and one comment. What was found is never printed,
because the logs of a public repository are public too.
"""
import json
import os
import re
import sys
import urllib.request

from tools.check_private import is_iban, problems

PRIORITIES = ("P1", "P2", "P3")
FIRST = r"""wrong (tax|figure|amount|total|result|rate|sum)|(tax|figure|amount|total|result|rate|sum)s? (is|are) wrong|incorrect
|miscalculat|refuse[sd]?\b|crash|traceback|(can|could|does|did|is|are|was)(n?['’]?t| ?not) (be )?(read|open|start|load|recogni[sz]ed)
|missing (dividend|sale|row|payment|interest)|греш(ен|на|но|ни)|не (се )?(чете|отваря|стартира|зарежда|разпознава)|отказва|липсва"""
LATER = r"\bidea\b|nice to have|would be (nice|great|good)|feature request|some ?day|\bидея\b|би било (добре|хубаво)|предложение"
FILES = r"github\.com/(user-attachments/|[\w.-]+/[\w.-]+/files/)|user-images\.githubusercontent\.com"
COMMENT = """@{owner} This {place} may hold personal data: an attached file or picture, or something that looks like a personal, \
bank or broker number.

If it does, please remove it now. An edit isn't enough, because GitHub keeps the old text for everyone to see: open \
"edited" above the text and delete the old version too. For an attached file, the owner needs to delete the issue.

This is an automatic check and it can be wrong."""


def matches(pattern, text):
    return re.search(pattern.replace("\n", ""), text, re.I) is not None


def priority(text):
    """P1 for a wrong figure or something that doesn't work, P3 for an idea, P2 for the rest."""
    return "P1" if matches(FIRST, text) else "P3" if matches(LATER, text) else "P2"


def looks_private(text):
    if matches(FILES, text) or problems("issue", text.encode("utf-8", "replace")):
        return True
    for m in re.finditer(r"\b[A-Z]{2}\d\d(?:[ \u00a0][A-Z0-9]{1,4}){3,8}\b", text):       # an IBAN written in groups
        groups = m[0].replace("\u00a0", " ").split(" ")
        if any(is_iban("".join(groups[:n])) for n in range(4, len(groups) + 1)):
            return True
    return False


def must_wait(event, owner):
    """An outsider's issue waits when it's new, and again when they edit or reopen it, so approved text can't be swapped."""
    return "comment" not in event and owner not in (event["issue"]["user"]["login"], event["sender"]["login"])


def decide(event, owner, labels):
    """The labels to add and remove, and whether to comment. `labels` are the ones on the issue right now."""
    issue, item = event["issue"], event.get("comment") or event["issue"]
    text = f"{item.get('title') or ''}\n{item.get('body') or ''}"
    private = looks_private(text) and "private-data" not in labels
    add, remove = ["private-data"] if private else [], []
    if "comment" in event:
        return add, remove, private
    has = [p for p in PRIORITIES if p in labels]
    outsider = issue["user"]["login"] != owner
    if outsider and event["action"] == "opened":
        remove, has = has, []
    if not has:
        add.append(priority(text))
        remove = [p for p in remove if p not in add]
    return add, remove, private


def main():
    repo, token = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
        event = json.load(f)
    number = int(event["issue"]["number"])

    def api(method, path, body=None):
        request = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/issues/{number}{path}", method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(request, timeout=30) as answer:
            return json.load(answer)

    owner = repo.split("/")[0]
    if must_wait(event, owner):
        api("POST", "/labels", {"labels": ["needs-triage"]})        # first, so a failure below can't let it through
    labels = {label["name"] for label in api("GET", "/labels?per_page=100")}
    add, remove, private = decide(event, owner, labels)
    if add:
        api("POST", "/labels", {"labels": add})
    for name in remove:
        api("DELETE", f"/labels/{name}")
    if private:
        api("POST", "/comments", {"body": COMMENT.format(owner=owner, place="comment" if "comment" in event else "issue")})
    print(f"#{number}: added {add}, removed {remove}")


if __name__ == "__main__":
    sys.exit(main())
