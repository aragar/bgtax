"""Every sample in tests/statements is read, and the whole result is compared with the file next to it."""
import json
from dataclasses import MISSING, fields
from datetime import date
from decimal import Decimal

import pytest

import pdfs
import samples
from bgtax import cli
from bgtax.readers import amundi, ibkr
from bgtax.readers.pdf import UnreadableStatement, text_of

NAMES = [name for name, _, _ in samples.layouts()]


def shown(value):
    if isinstance(value, Decimal):
        return f"{value.normalize():f}"
    if isinstance(value, (tuple, list)):
        return [shown(x) for x in value]
    return value.isoformat() if isinstance(value, date) else value


def plain(record):
    """What was read, without the fields that kept their default, a source that is only the file, and the row number."""
    if isinstance(record, (tuple, str)):
        return shown(record)
    found = {f.name: shown(getattr(record, f.name)) for f in fields(record) if f.name not in ("seq", "row") and (f.default is MISSING or getattr(record, f.name) != f.default)}
    return {k: v for k, v in found.items() if (k, v) != ("source", "sample.txt")}


def read(kind, text, year):
    records = cli.READERS[kind](text, year, "sample.txt")
    amundi.finish(records, year)
    return records


def compare(records, expected):
    questions = {k: expected.get(k, []) for k in ("questions", "notes")}
    found = {f.name: getattr(records, f.name) for f in fields(records) if f.name not in questions}
    found = {k: v if isinstance(v, dict) else [plain(x) for x in v] for k, v in found.items() if v}
    assert found == {k: v for k, v in expected.items() if k not in ("layout", "year", *questions)}
    for name, wanted in questions.items():
        asked = getattr(records, name)
        assert [q.topic for q in asked] == [q["topic"] for q in wanted], [q.text for q in asked]
        for q, w in zip(asked, wanted):
            assert w["says"] and all(part in q.text for part in w["says"]), q.text


@pytest.mark.parametrize("name", NAMES)
def test_sample(name):
    expected = json.loads((samples.FOLDER / f"{name}.json").read_text("utf-8"))
    kind = name.split("/")[0]
    if "refused" in expected:
        assert set(expected) == {"layout", "year", "refused"}
        with pytest.raises(UnreadableStatement) as error:
            read(kind, samples.text(name), expected["year"])
        assert expected["refused"] in str(error.value)
    else:
        compare(read(kind, samples.text(name), expected["year"]), expected)


def test_every_document_type_has_a_sample():
    assert {name.split("/")[0] for name, _, refused in samples.layouts() if not refused} == set(cli.READERS)
    assert {p.relative_to(samples.FOLDER).as_posix() for p in samples.FOLDER.rglob("*") if p.is_file()} == {"README.md"} | {n + end for n in NAMES for end in (".txt", ".json")}


def changed(value, words=False):
    """Copies of the expected result, each with one figure, date or name changed, or one record left out."""
    if isinstance(value, (dict, list)):
        for key in value if isinstance(value, dict) else range(len(value)):
            if key in ("layout", "year"):
                continue
            for other in changed(value[key], key == "says"):
                copy = value.copy()
                copy[key] = other
                yield copy
            if not words:                   # one word fewer to look for in a question is not wrong
                copy = value.copy()
                del copy[key]
                yield copy
    elif isinstance(value, str):
        yield value + "1"
    elif isinstance(value, bool):
        yield not value


@pytest.mark.parametrize("name", NAMES)
def test_a_wrong_expected_result_is_noticed(name):
    expected = json.loads((samples.FOLDER / f"{name}.json").read_text("utf-8"))
    if "refused" in expected:
        return
    records, wrong = read(name.split("/")[0], samples.text(name), expected["year"]), list(changed(expected))
    assert len(wrong) > 3 or not set(expected) - {"layout", "year"}
    for other in wrong:
        with pytest.raises((AssertionError, KeyError)):
            compare(records, other)


def test_a_pdf_with_a_page_break(tmp_path):
    text = samples.text("iuvo/01-with-iuvosave").splitlines()
    path = pdfs.pdf(tmp_path / "a.pdf", pdfs.lines("\n".join(text[:4])), pdfs.lines("\n".join(text[4:])))
    assert text_of(path).splitlines() == text


def test_a_pdf_with_tables_side_by_side_and_wrapped_rows(tmp_path):
    """The Interactive Brokers layout: a long description takes the line above and the line below its date."""
    heads = [(38, 57, "Date"), (90, 57, "Description"), (330, 57, "Amount"), (412, 57, "Date"), (482, 57, "Description"), (730, 57, "Amount")]
    first = [(40, 42, "Withholding Tax"), (414, 42, "Dividends"), *heads, (38, 68, "USD"), (412, 68, "USD"),
             (38, 83, "2026-06-01"), (90, 83, "TST(DE000TEST001) Tax"), (339, 83, "-1.00"), (366, 83, "7"),         # a number next to the amounts
             (482, 79, "TST(DE000TEST001) Cash Dividend"), (412, 83, "2026-06-01"), (737, 83, "10.00"), (482, 87, "USD 1.00 per Share")]
    second = [(40, 42, "Withholding Tax"), (414, 42, "Dividends"), *heads,             # the table goes on, and its currency isn't printed again
              (412, 70, "2026-07-01"), (482, 70, "TST(DE000TEST001) Second"), (741, 70, "2.00"), (418, 81, "Total"), (737, 81, "12.00")]            # longer than the amount above it
    third = [(40, 120, "Interest"), (38, 135, "Date"), (90, 135, "Description"), (330, 135, "Amount"), (38, 146, "EUR"), (38, 157, "2026-02-04"), (90, 157, "EUR Credit Interest"), (343, 157, "5.00")]
    text = text_of(pdfs.pdf(tmp_path / "a.pdf", first + third, second), rows=ibkr.cash_rows)
    assert text.split(ibkr.CASH)[1].splitlines() == [
        "Withholding Tax\tUSD\t2026-06-01\tTST(DE000TEST001) Tax\t-1.00",
        "Dividends\tUSD\t2026-06-01\tTST(DE000TEST001) Cash Dividend USD 1.00 per Share\t10.00",
        "Interest\tEUR\t2026-02-04\tEUR Credit Interest\t5.00",
        "Dividends\tUSD\t2026-07-01\tTST(DE000TEST001) Second\t2.00"]


@pytest.mark.parametrize("name", ["ibkr-activity/04-split-on-three-lines", "mintos/01-with-income", "lendermarket/01-itemised"])
def test_a_sample_reads_the_same_from_a_pdf(tmp_path, name):
    lines = samples.text(name).splitlines()
    from_pages(tmp_path, name, *(lines[n:n + 20] for n in range(0, len(lines), 20)))


@pytest.mark.parametrize("name, heading", [("04-split-on-three-lines", "Activity Statement - January"), ("15-more-splits", "Generated:")])
def test_a_page_that_ends_inside_a_split(tmp_path, name, heading):
    """The heading of the next page stands between the lines of one row."""
    lines = samples.text(f"ibkr-activity/{name}").splitlines()
    n = next(n for n, line in enumerate(lines) if line.startswith(heading))
    from_pages(tmp_path, f"ibkr-activity/{name}", lines[:n], lines[n:])


def from_pages(folder, name, *pages):
    expected = json.loads((samples.FOLDER / f"{name}.json").read_text("utf-8"))
    path = pdfs.pdf(folder / "a.pdf", *(pdfs.lines("\n".join(lines)) for lines in pages))
    compare(read(name.split("/")[0], text_of(path), expected["year"]), expected)
