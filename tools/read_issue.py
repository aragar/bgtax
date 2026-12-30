"""Show an agent the issues it can work on.

    python3 -m tools.read_issue        lists them, the most urgent first
    python3 -m tools.read_issue 12     prints one, or says why it must be left alone

Agents look at issues only through this, never through a plain list. It shows only what the owner wrote: never an issue or a comment by someone else.
Needs the GitHub command line tool.
"""
import json
import re
import subprocess
import sys

from tools.triage import PRIORITIES

REPO = "aragar/bgtax"
WAITING = ("needs-triage", "private-data", "needs-owner", "on-hold")


def by(item, owner):
    return (item.get("user") or {}).get("login") == owner       # a deleted account has no user


def why_not(issue, owner):
    """The reason to leave the issue alone, or None."""
    labels = {label["name"] for label in issue["labels"]}
    if issue["state"] != "open" or "pull_request" in issue:
        return "it isn't an open issue"
    if not by(issue, owner):
        return "someone else wrote it. If the owner agrees with it, they file it again in their own words"
    if held := [name for name in WAITING if name in labels]:
        return f"it is marked {held[0]}"
    if not labels & set(PRIORITIES):
        return "it has no priority yet"
    return None


def render(issue, comments, owner):
    parts = [f"#{issue['number']} {issue['title']}", issue["body"] or ""]
    return "\n\n".join(parts + [f"Comment:\n{c['body'] or ''}" for c in comments if by(c, owner)])


def fetch(path):
    return json.loads(subprocess.run(["gh", "api", f"repos/{REPO}/issues{path}"], check=True, capture_output=True).stdout)


def pages(path):
    found, page = [], 1
    while batch := fetch(f"{path}per_page=100&page={page}"):
        found += batch
        page += 1
    return found


def main():
    owner = REPO.split("/")[0]
    if len(sys.argv) < 2:
        rank = lambda issue: next(p for p in PRIORITIES if p in {label["name"] for label in issue["labels"]})
        ready = [issue for issue in pages("?state=open&") if why_not(issue, owner) is None]
        for issue in sorted(ready, key=lambda i: (rank(i), i["number"])):
            print(f"{rank(issue)} #{issue['number']} {issue['title']}{' (active: someone is working on it)' if 'active' in {label['name'] for label in issue['labels']} else ''}")
        return
    if not (given := re.fullmatch(r"#?(\d{1,9})", sys.argv[1], re.ASCII)):
        sys.exit("Give the number of one issue, such as 12.")
    number = int(given[1])
    issue = fetch(f"/{number}")
    if reason := why_not(issue, owner):
        sys.exit(f"Leave issue {number} alone: {reason}.")
    print(render(issue, pages(f"/{number}/comments?"), owner))


if __name__ == "__main__":
    main()
