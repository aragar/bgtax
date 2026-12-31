"""Give each new issue a priority. Run by .github/workflows/triage.yml.

Fixed rules only: the text of an issue is matched against word lists and never followed, whatever it says.
An issue from anyone but the owner also gets `needs-triage`. Agents never work from it: if the owner agrees with it,
it is written again as an issue of the owner's. tools/read_issue.py makes sure of that.
A text that looks like it holds personal data gets `private-data` and one comment. If it is someone else's comment on
the owner's issue, it gets only the comment. What was found is never printed, because the logs of a public repository
are public too.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

from tools.check_private import is_iban, problems

PRIORITIES = ("P1", "P2", "P3")
FIRST = r"""wrong|incorrect|miscalculat|refuse[sd]?\b|crash|traceback|\berrors?\b|exception|\bbugs?\b|\bbroken\b|\bfail(s|ed|ure)?\b|unable to
|\b(does|do|did|is|are|was|will|wo|ca|can|could)(n['’]?t|['’]t| ?not) (be )?(work|match|correct|right|calculated|shown|add up|read|open|start|load|import\b|recogni[sz]ed)(?![ -]source)
|\bnot (working|recogni[sz]ed)|\bnothing (works|happens)|\b(no longer|never|hardly) works?\b|\bstop(s|ped)? working|\b(draft|page|result|screen) (is|stays?|comes? out) (empty|blank)\b|\b(app|page|it) (hangs|freezes)\b|missing (dividend|sale|row|payment|interest)|(dividend|sale|row|payment|interest|share)s? (is|are) missing|counted twice|too (high|low)\b
|греш(к|ен|на|но|ни)|сгрешен|неправилн|невярн|\bбъг|не (се )?(чете|отваря|стартира|зарежда|разпознава|работи|тръгва|показва|излиза|смята|мога да)|не е (вярн|правилн)|спря да работи|забива|гърми|отказва|липсва"""
LATER = r"""\b(an|my|new) idea\b|\bidea:|nice to have|would be (nice|great|good)|feature request|\bsome ?day\b
|\b(имам|една|моята|нова) идея\b|\bидея:|би било (добре|хубаво)|предложение"""
NONE = r"""(?<![\d.,])\b(no|0|zero|without( any| an)?) (errors?|bugs?|crash(es)?|exceptions?|failures?)\b|\b(без|няма) (никакви )?(греш(ки|ка)|бъгове)\b"""
THANKS = r"""(thanks?( you)?|great( app| work)?|благодаря|мерси|браво)"""
WORKS = r"""((it |all |everything |всичко )?(works?|работи)( fine| well| great| perfectly| добре| отлично)?|(it is |it's |all |всичко е )?(fine|good|ok|наред))"""
# "No errors" is good news only if the text says nothing else. In all others it can be a failure without a message, or a fault can follow.
GOOD = rf"""[^\w?(]*({THANKS}\W+)?({WORKS}\W+(and |with |и )?({NONE})|({NONE})(\W+(and |и )?{WORKS})?)([^\w?(]+{THANKS})?[^\w?(]*"""
FILES = r"""github\.com/(user-attachments/|[\w.-]+/[\w.-]+/(files|assets)/)|user-images\.githubusercontent\.com|!\[[^\]]{0,300}\]\(|<img\b|(drive|docs|gist)\.(google|github)\.com"""
COMMENT = """This {place} may hold personal data: an attached file or picture, or something that looks like a personal, \
bank or broker number.

If it does, please remove it now. An edit isn't enough, because GitHub keeps the old text for everyone to see: open \
"edited" above the text and delete the old version too. For an attached file, the owner needs to delete the issue.

This is an automatic check and it can be wrong. @{owner} is told too."""


def matches(pattern, text):
    return re.search(pattern.replace("\n", ""), text, re.I) is not None


def priority(text):
    """P1 for a wrong figure or something that doesn't work, P3 for an idea, P2 for the rest."""
    return "P1" if matches(FIRST, text) and not re.fullmatch(GOOD, text, re.I) else "P3" if matches(LATER, text) else "P2"


def looks_private(text):
    """Common ways of writing personal numbers. Someone who hides one on purpose can get past this."""
    text = re.sub(r"\s+", " ", re.sub(r"[*`\u200b-\u200d]", "", text.upper()))
    joined = re.sub(r"\b(\d{6})[ -](\d{4})\b", r"\1\2", text)
    if matches(FILES, text) or re.search(r"\bDU\d{6,8}\b", text) or any(problems("issue", t.encode("utf-8", "replace")) for t in (text, joined)):
        return True
    for m in re.finditer(r"\b[A-Z]{2}\d\d(?:[ -][A-Z0-9]{4}){2,7}(?:[ -][A-Z0-9]{1,3})?\b", text):       # an IBAN written in groups
        groups = re.split("[ -]", m[0])
        if any(is_iban("".join(groups[:n])) for n in range(4, len(groups) + 1)):
            return True
    return False


def must_wait(event, owner):
    """An outsider's issue waits when it's new, and again when anyone but the owner changes it."""
    if "comment" in event or event["issue"]["user"]["login"] == owner:
        return False
    return event["action"] == "opened" or event["sender"]["login"] != owner


def decide(event, owner, labels):
    """The labels to add and remove, and whether to comment. `labels` are the ones on the issue right now."""
    issue, item = event["issue"], event.get("comment") or event["issue"]
    text = f"{item.get('title') or ''}\n{item.get('body') or ''}"
    private = looks_private(text) and not (event["action"] == "edited" and "private-data" in labels)     # a new text is always told
    add, remove = ["private-data"] if private else [], []
    if "comment" in event:          # a stranger's comment is told, but it can't stop the work on one of the owner's issues
        stranger = (item.get("user") or {}).get("login") != owner
        return [] if stranger and issue["user"]["login"] == owner else add, remove, private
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
        for wait in (3, 15, None):
            try:
                with urllib.request.urlopen(request, timeout=30) as answer:
                    return json.load(answer)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as err:
                if isinstance(err, urllib.error.HTTPError) and err.code == 404 and method == "DELETE":
                    return None         # someone else took the label off already
                if wait is None or isinstance(err, urllib.error.HTTPError) and err.code < 500 and err.code != 429:
                    raise
                time.sleep(wait)

    owner = repo.split("/")[0]
    if must_wait(event, owner):
        api("POST", "/labels", {"labels": ["needs-triage"]})        # first, so a failure below can't let it through
    labels = {label["name"] for label in api("GET", "/labels?per_page=100")}
    add, remove, private = decide(event, owner, labels)
    if private:         # before the label, so that a second try after a failure doesn't skip it
        api("POST", "/comments", {"body": COMMENT.format(owner=owner, place="comment" if "comment" in event else "issue")})
    if add:
        api("POST", "/labels", {"labels": add})
    for name in remove:
        api("DELETE", f"/labels/{name}")
    print(f"#{number}: added {add}, removed {remove}")


if __name__ == "__main__":
    sys.exit(main())
