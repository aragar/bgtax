# How to help

Thank you for looking. You can help without writing code: a statement the app can't read, a figure that looks wrong or a sentence that isn't clear are all worth an [issue](https://github.com/aragar/bgtax/issues/new/choose).

## Never post real data

Everything here is public, and GitHub keeps old versions. Don't post a statement, a tax return, a screenshot of one, or real amounts, dates, account numbers and names. Invent an example instead. Changing the names in a real one isn't enough. If something slipped through, or you found a security problem, see [SECURITY.md](SECURITY.md).

**To describe a statement the app can't read,** write its lines in the same order with the same labels, and make up every figure, date and security. For example:

```
Income report 01.01.2026 - 31.12.2026
Interest received        120.00 EUR
Bonus                      5.00 EUR
Total                    125.00 EUR
```

Say which platform and year it is, what kind of file, and what you expected the app to make of it.

## What happens to your issue

1. It gets the label `needs-triage` and a first priority, both by an automatic check. Then it waits until the maintainer has read it.
2. If we agree, the maintainer writes it again as an issue of the project, with a link to yours, and closes yours. **That is good news:** the work goes on in the new one. We do this because AI agents work on this code, and they may only follow text the maintainer wrote.
3. If we don't agree, the maintainer says why and closes it.

## Change the code

[AGENTS.md](AGENTS.md) has the setup, the tests, a map of the code and the rules. It is written for people as much as for AI assistants, and if you use one, point it there. In short:

- Take an issue that the maintainer wrote and that has a priority (`P1` to `P3`), and isn't marked `active` or anything that says it waits. For anything else, open an issue first, so that you don't work for nothing.
- Work in a fork, on one branch for each issue.
- Set up with `pip install -e ".[dev]"` and `python tools/check_private.py --install`, and run the tests with `pytest`.
- Use invented data only, also in tests and commit messages.
- A change to the tax needs a quote from the law and a test worked out by hand.

**Your e-mail address:** a commit shows its author's name and e-mail address to everyone, for good. Before the first one, set the no-reply address from [your GitHub settings](https://github.com/settings/emails):

```
git config user.email "ID+LOGIN@users.noreply.github.com"
```

## What happens to your pull request

1. The checks start once the maintainer allows them, if it's your first one here.
2. The maintainer reads it, and an AI model reviews it. You may get questions.
3. If it's accepted, the maintainer merges it on their own computer, not with GitHub's button. GitHub may then show your pull request as closed instead of merged. A comment says that it's in, and your name stays on the commit.

By sending a change you agree that it's published under the project's [MIT licence](LICENSE).
