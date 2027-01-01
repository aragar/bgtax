"""The guides and the picture in the README keep up with the code."""
import json
import re
import subprocess
from pathlib import Path

import pdfs
from bgtax import cli

ROOT = Path(__file__).parents[1]
GUIDE = (ROOT / "AGENTS.md").read_text("utf-8")


def test_every_file_is_on_the_map():
    package = ROOT / "src" / "bgtax"
    files = [p.relative_to(package).as_posix() for p in package.rglob("*.py")]
    app, tools = GUIDE.split("## Where things are")[1].split("`tools/` is for development only:")
    tools = tools.split("\n")[0]
    assert not [f for f in files if not f.endswith("__init__.py") and f"`{f}`" not in app]
    assert not [p.name for p in (ROOT / "tools").glob("*.py") if p.name != "__init__.py" and f"`{p.name}`" not in tools]


def test_the_map_names_only_tests_that_exist():
    assert not [t for t in set(re.findall(r"\btest_\w+\.py", GUIDE)) if not (ROOT / "tests" / t).exists()]


def test_links_between_files_work():
    names = subprocess.run(["git", "ls-files", "-z", "*.md"], cwd=ROOT, check=True, capture_output=True).stdout.decode().split("\0")
    pages = [ROOT / name for name in names if name]
    assert pages
    assert not [(p.name, link) for p in pages for link in re.findall(r"\]\((?!https?:|#|mailto:)([^)#]+)", p.read_text("utf-8")) if not (p.parent / link).exists()]


def test_every_year_links_its_official_form():
    notes = (ROOT / "docs" / "law" / "README.md").read_text("utf-8")
    linked = re.findall(r"^\| (\d{4}) \| \[№ ЗМФ-\d+ of [^]]+\]\(https://\S+\) \| issue \d+ of ", notes, re.M)
    assert linked == [p.stem for p in sorted((ROOT / "src" / "bgtax" / "rules").glob("*.toml"))]


def test_the_picture_shows_what_the_app_works_out(tmp_path):
    """The statement in the README's picture goes through the app, and the draft next to it has to show the same rows and figures."""
    texts = re.findall(r"<text[^>]*>([^<]+)</text>", (ROOT / "docs" / "example.svg").read_text("utf-8"))
    middle = texts.index("Your draft")
    lines = [f"{name} {value}" for name, value in zip(texts[2:middle:2], texts[3:middle:2])]
    heading = "Your income for the period 2026-01-01 - 2026-12-31, generated on iuvo marketplace is:"
    pdfs.pdf(tmp_path / "iuvo.pdf", pdfs.lines("\n".join([heading, *lines, "Total 111.50 EUR"])))
    (tmp_path / "profile.toml").write_text('year = 2026\n[[documents]]\ntype = "iuvo"\nfile = "iuvo.pdf"\n')
    cli.main([str(tmp_path), "--out", str(tmp_path / "out")])
    data = json.loads(next(tmp_path.glob("out/*/*.json")).read_text("utf-8"))
    t, draft = data["totals"], dict(zip(texts[middle + 1:], texts[middle + 2:]))
    assert draft["Appendix 6, code 603: interest"] == t["603"]
    assert draft["Appendix 5, code 508"] == f"gains {t['gains']}, losses {t['losses']}"      # in full, as in the form
    assert (draft["Gains minus losses"], draft["Costs, 10%"]) == (t["net_sales"], t["sale_costs"])
    assert draft["Appendix 5: taxable income from sales"] == t["taxable_sales"]
    assert draft["Appendix 6, code 606: other income"] == t["606"]
    assert draft["Tax, 10%"] == t["tax"]
    assert any(q["text"].startswith(draft["One of its questions for you"][:-1]) for q in data["questions"])
