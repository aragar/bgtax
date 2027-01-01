"""The shared way to read tables: columns by name, and nothing that can be read in two ways. Every figure is invented."""
import ast
import csv
import re
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from bgtax import readers
from bgtax.readers import table
from bgtax.readers.pdf import UnreadableStatement

COLUMNS = ("Date", "Kind", "Share", "Amount", "Currency", "Note *")


def rows(text, decimal=""):
    return table.rows(csv.reader(text.splitlines()), COLUMNS, "a.csv", decimal)


def refused(what, how, *more):
    with pytest.raises(UnreadableStatement) as error:
        how(*more)
    assert what in str(error.value), error.value


def test_columns_are_found_by_name():
    one, two = rows("Date,Share,Amount\n2026-02-03,TST,5"), rows("\n".join(("Amount,Note 1, Date ,Share", ",,,", "5,,2026-02-03,TST")))
    assert [(r["Date"], r["Share"], r.amount("Amount")) for r in (*one, *two)] == [("2026-02-03", "TST", 5)] * 2
    assert (one[0].n, two[0].n) == (2, 3) and one[0].get("Currency", "") == ""                      # the empty row isn't one
    refused("a.csv, row 2: the column 'Currency' is missing", lambda: one[0]["Currency"])
    refused("a.csv, row 2: the column 'Currency' is missing", one[0].money, "Currency")
    short = rows("Date,Share,Amount\n2026-02-03,TST")[0]                                             # the end of the row is cut off
    assert short["Share"] == "TST" and short.get("Amount") == ""
    refused("a.csv, row 2: the column 'Amount' is missing", short.amount, "Amount")


def test_an_empty_table_has_no_rows():
    assert rows("") == [] == rows("Date,Share\n")


def test_two_columns_with_one_name():
    (r,) = rows("Amount,Currency,Amount,Currency\n5,EUR,6,USD")
    assert r["Amount", 1] == "5" and r.money(("Amount", 2), r["Currency", 2]) == (6, "USD")
    refused("the column 'Amount' is there twice", lambda: r["Amount"])
    refused("the column 'Amount' is there twice", r.get, "Amount")


def test_a_column_that_nobody_knows():
    assert rows("Amount,Fee\n5,\n")[0]["Fee"] == ""
    refused("a.csv, row 3: the app doesn't know the column 'Fee', and it says '1'", rows, "Amount,Fee\n5,\n6,1")
    refused("doesn't know the column ''", rows, "Amount\n5,1")                                      # more cells than names


def test_a_kind_of_row_that_nobody_knows():
    found = rows("Kind,Amount\nBuy,1\nTotal,2\nGift,3")
    assert [r["Amount"] for r in table.of_kind(found[:2], "Kind", ("Buy",), ("Total",))] == ["1"]
    refused("a.csv, row 4: the app doesn't know the kind of row 'Gift'", list, table.of_kind(found, "Kind", ("Buy",), ("Total",)))


def test_one_kind_is_a_list_too():
    """In a text, "Buy" would also find a row of the kind "B"."""
    found = rows("Kind,Amount\nB,1")
    for wrong in (("Buy",), (("Buy",), "B")):
        with pytest.raises(TypeError, match="lists of kinds"):
            list(table.of_kind(found, "Kind", *wrong))


def test_a_known_column_with_brackets():
    read = lambda head: table.rows([[head], ["5"]], ("Amount [EUR]",), "a.csv")
    assert read("Amount [EUR]")[0]["Amount [EUR]"] == "5"
    refused("doesn't know the column 'Amount E'", read, "Amount E")


def test_a_cell_with_a_line_break_is_one_row():
    """As in a spreadsheet, where people look for the row."""
    found = rows('Share,Amount\n"Two\nlines",5\nTST,6')
    assert [(r.n, r["Amount"]) for r in found] == [(2, "5"), (3, "6")]


@pytest.mark.parametrize("text, value", [
    ("1234.5", "1234.5"), ("1234,5", "1234.5"), ("1,234.50", "1234.5"), ("1.234,50", "1234.5"), ("1 234,5", "1234.5"), ("1,234,567", "1234567"), ("0,123", "0.123"), ("-12", "-12"), ("1.5E-05", "0.000015"), ("1,5E-05", "0.000015"), ("1.2345", "1.2345")])
def test_an_amount_with_one_way_to_read_it(text, value):
    assert table.amount(text) == D(value)


def test_an_amount_that_can_be_two():
    assert table.amount("1,234", ".") == 1234 and table.amount("1,234", ",") == D("1.234") and table.amount("1.234", ",") == 1234 and table.amount("1.234", ".") == D("1.234")
    for text in ("1,234", "1.234", "-12,345"):
        refused(f"The amount {text!r} can be", table.amount, text)
    refused("can be 1.234 or 1234", rows("Amount\n\"1,234\"")[0].amount, "Amount")
    assert rows("Amount\n\"1,234\"", ".")[0].amount("Amount") == 1234
    refused("a.csv, row 2: Amount: The amount '' is not in a form", rows("Amount,Share\n,TST")[0].amount, "Amount")               # never zero
    for text, decimal in (("1.234,5", "."), ("1,234.5", ","), ("12,34,5", ""), ("--5", ""), ("5-", ""), ("5%", "")):
        refused("is not in a form the app can read", table.amount, text, decimal)


@pytest.mark.parametrize("text, currency, found", [
    ("€5.10", "", ("5.1", "EUR")), ("5,10 €", "", ("5.1", "EUR")), ("$52.07", "USD", ("52.07", "USD")), ("-$0.05", "USD", ("-0.05", "USD")), ("$-0.05", "CAD", ("-0.05", "CAD")), ("USD -0.12", "", ("-0.12", "USD")), ("USD 551.32", "USD", ("551.32", "USD")),
    ("1 234.5 PLN", "", ("1234.5", "PLN")), ("5", "EUR", ("5", "EUR")), ("£1.5E-05", "", ("0.000015", "GBP")), ("1250", "GBX", ("12.5", "GBP")), ("1250 GBp", "", ("12.5", "GBP")), ("1250 GBP", "", ("1250", "GBP"))])
def test_the_sign_of_a_currency(text, currency, found):
    assert table.money(text, currency) == (D(found[0]), found[1])


@pytest.mark.parametrize("text, currency, why", [
    ("$5", "", "The currency of the amount '$5' is not clear"), ("5", "", "The currency of the amount '5' is not clear"), ("$5", "EUR", "The amount '$5' is not in EUR"), ("5 GBP", "GBX", "is not in GBX"), ("-$-5", "USD", "not in a form"), ("$5 USD", "USD", "not in a form"),
    ("5 kr", "SEK", "not in a form"), ("$", "USD", "not in a form"), ("€1,234", "", "can be 1.234 or 1234")])
def test_money_that_is_not_clear(text, currency, why):
    refused(why, table.money, text, currency)


def test_dates_only_in_the_form_of_the_file():
    (r,) = rows("Date\n03/04/2026")
    assert r.day("Date", "%d/%m/%Y") == date(2026, 4, 3) and r.day("Date", "%m/%d/%Y") == date(2026, 3, 4)
    refused("a.csv, row 2: Date: '03/04/2026' is not a date as this file should write it", r.day, "Date", "%Y-%m-%d")
    refused("'31/04/2026' is not a date", table.day, "31/04/2026", "%d/%m/%Y")


def test_readers_only_say_what_is_in_the_statement():
    """They don't use the tax rules, the exchange rates or what other years show. The calculation doesn't ask from which platform a record is."""
    for path in Path(readers.__file__).parent.glob("*.py"):
        used = {n.module or a.name for n in ast.walk(ast.parse(path.read_text("utf-8"))) if isinstance(n, ast.ImportFrom) and n.level == 2 for a in n.names}
        assert used <= {"model", "recognise"}, path.name
    for name in ("engine", "history", "securities", "withheld", "rates"):
        code = Path(readers.__file__).parents[1].joinpath(f"{name}.py").read_text("utf-8")
        assert not re.search(r"""platform\W{1,3}(?:==|!=|in|not in) ?[(\[{]?f?["']""", code), name
