"""The account statement of Mintos as a CSV: what the draft makes of it, and what it refuses. Every figure and loan is invented."""
import json
from decimal import Decimal as D

import pytest

import samples
from bgtax import mask, readback, recognise, web
from bgtax.readers import mintos_csv
from bgtax.readers.pdf import UnreadableStatement
from test_copies import draft  # noqa: F401
from test_page import session, state  # noqa: F401

KIND = "mintos-csv"
CSV, OTHER = (samples.text(f"mintos-csv/{name}") for name in ("01-notes-claims-and-loans-sold", "02-newest-first-with-bonds"))
REPORT = samples.text("mintos/01-with-income")
HEAD = CSV.splitlines(True)[0]
LOAN = "ISIN: LVX000TEST01 (Loan 70000001-01) "


def file(*rows, start=0):
    """A statement with these payments: (time, kind, amount), or also what it is about."""
    out, balance = [HEAD], D(start)
    for n, (time, kind, amount, *about) in enumerate(rows):
        balance += D(amount)
        out.append(f'"{time}",N-{time[5:10]}-{n},"{about[0] if about else LOAN}{kind}",{amount},{balance},EUR,"{kind}"\n')
    return "".join(out)


def read(text):
    return mintos_csv.statement(text, 2026, "m.csv")


def said(result, topic):
    return [q.text for q in result.questions if q.topic == topic]


def test_the_draft(draft):  # noqa: F811
    """Interest is 7.00 from Notes, 2.50 from a claim and 1.00 as a late fee, which starts as interest too: 10.50 with code 603, and 5.00 of bonus with code 606.
    Latvia took 0.35 of the 7.00. The Bulgarian tax on the 9.50 of interest from there is 0.95, so all of it is credited. The 0.05 that was taken from the late fee isn't.
    The sold loans give 0.60 of gains and 0.45 of losses."""
    r = draft({"m.csv": (KIND, CSV)})
    assert sorted((i["code"], i["amount"]) for i in r.income) == [("603", 1), ("603", D("2.5")), ("603", 7), ("606", 5)]
    credit, = r.credits
    assert (credit["country"], credit["income"], credit["foreign_tax"], credit["credit"]) == ("LV", D("9.5"), D("0.35"), D("0.35"))
    gain, = r.platform_gains
    assert (gain["gains"], gain["losses"]) == (D("0.6"), D("0.45"))
    assert any("0.05 EUR of foreign tax is not credited" in text for text in said(r, "foreign tax"))


def test_a_tax_that_was_given_back_lowers_the_credit():
    """0.40 was taken from interest of 2.00, and 0.30 came back a month later. In the last case 0.50 comes back, of the 0.40 taken from Notes and the 0.20 from a bond, so 0.10 is left."""
    r = read(file(("2026-05-01 08:00:00", "Interest received", "2"), ("2026-05-01 08:00:00", "Tax withholding", "-0.4"), ("2026-06-01 08:00:00", "Tax withholding", "0.3")))
    assert [(i.code, i.amount, i.tax, i.taxed) for i in r.income] == [("notes", 2, D("0.1"), 2)]
    r = read(file(("2026-05-01 08:00:00", "Interest received", "2"), ("2026-06-01 08:00:00", "Tax withholding", "0.3")))
    assert [i.tax for i in r.income] == [0] and "gave back 0.30 EUR" in said(r, "foreign tax")[0]
    bond = "ISIN: LVX000TEST04 "
    r = read(file(("2026-05-01 08:00:00", "Interest received", "2"), ("2026-05-01 08:00:00", "Tax withholding", "-0.4"), ("2026-05-01 08:00:00", "Bond interest income", "4", bond), ("2026-05-01 08:00:00", "Bond tax withholding", "-0.2", bond),
                  ("2026-06-01 08:00:00", "Interest received", "1"), ("2026-06-01 08:00:00", "Tax withholding", "0.5")))
    assert [(i.code, i.amount, i.tax) for i in r.income] == [("notes", 3, 0), ("603", 4, D("0.1"))]


def test_a_tax_belongs_to_the_loan_that_paid():
    """Two loans pay on one day, and tax is taken from one of them."""
    other = "ISIN: LVX000TEST02 (Loan 70000002-01) "
    i, = read(file(("2026-05-01 08:00:00", "Interest received", "2"), ("2026-05-01 08:00:00", "Interest received", "3", other), ("2026-05-01 08:00:00", "Tax withholding", "-0.15", other))).income
    assert (i.amount, i.tax, i.taxed) == (5, D("0.15"), 3)


def test_only_sums_are_rounded():
    """Three times 0.004 is 0.012, so 0.01. Each one alone would be nothing."""
    i, = read(file(*[(f"2026-05-0{n} 08:00:00", "Interest received", "0.004") for n in (1, 2, 3)])).income
    assert i.amount == D("0.01")


def test_interest_that_was_taken_back():
    i, = read(file(("2026-05-01 08:00:00", "Interest received", "2"), ("2026-05-02 08:00:00", "Interest received", "-0.5"))).income
    assert i.amount == D("1.5")
    with pytest.raises(UnreadableStatement, match="an income is negative"):
        read(file(("2026-05-02 08:00:00", "Interest received", "-0.5"), start=10))


@pytest.mark.parametrize("value, gains", [("20", [("0.6", "0.45")]), ("-20", [])])
def test_only_a_sale_gives_a_gain(value, gains):
    """The value of a loan comes in when it's sold, and goes out when it's bought."""
    r = read(file(*[(f"2026-05-0{day} 08:00:00", f"Secondary market transaction{kind}", amount) for day, price in ((4, "0.6"), (5, "-0.45")) for kind, amount in (("", value), (" - discount or premium", price))], start=100))
    assert [(g.gains, g.losses) for g in r.gains] == [(D(a), D(b)) for a, b in gains]
    assert any("for 0.60 EUR less than their value" in text for text in said(r, "mintos")) == (not gains)


def test_payments_that_are_missing():
    """The balance shows it, in whatever order the file has the rows."""
    lines = CSV.splitlines(True)
    for text in (HEAD + "".join(lines[1:4] + lines[5:]), HEAD + "".join((lines[1:4] + lines[5:])[::-1])):
        with pytest.raises(UnreadableStatement, match="payments in EUR don't add up to the balance"):
            read(text)
    assert {*read(HEAD + "".join(lines[:0:-1])).income} == {*read(CSV).income}


@pytest.mark.parametrize("old, new, says", [
    ("Payment Type", "Tipo de pago", "doesn't know the column 'Tipo de pago'"), ("2026-", "2025-", "has no rows for 2026"), ('"2026-04-01 12:00:00"', '"01.04.2026 12:00"', "is not a date as this file should write it"),
    (",Currency,", ",Currency,Fee,", "doesn't know the column")])
def test_what_is_refused(old, new, says):
    with pytest.raises(UnreadableStatement, match=says):
        read(CSV.replace(old, new) if "Fee" not in new else CSV.replace(old, new).replace(",EUR,", ",EUR,1.50,"))


def test_which_file_it_is():
    assert recognise.kind(CSV) == recognise.kind("\ufeff" + CSV) == KIND and recognise.is_csv(CSV)
    other_order = '"Transaction ID:",Date,Details,Turnover,Balance,Currency,"Payment Type"\nN-1,"2026-02-05 08:00:00","Bonus",5,5,EUR,Bonus\n'
    assert recognise.kind(other_order) == KIND and read(other_order).income[0].amount == 5
    assert recognise.kind(CSV.replace(",", ";")) is None and "another program saved" in recognise.other(CSV.replace(",", ";"))


def halves(text):
    rows = text.splitlines(True)[1:]
    return [HEAD + "".join(x for x in rows if (x[6:8] < "04") == first) for first in (True, False)]


def test_two_halves_of_a_year_add_up(draft):  # noqa: F811
    whole, parts = draft({"m.csv": (KIND, CSV)}), draft({f"{n}.csv": (KIND, text) for n, text in enumerate(halves(CSV))})
    sums = lambda r: (sum(i["amount"] for i in r.income), sum(c["credit"] for c in r.credits), [(g["gains"], g["losses"]) for g in r.platform_gains], r.totals["tax"])
    assert sums(parts) == sums(whole) and not said(parts, "two accounts")


def test_files_with_a_payment_in_common(draft):  # noqa: F811
    with pytest.raises(UnreadableStatement, match="have a row in common"):
        draft({"m.csv": (KIND, CSV), "a.csv": (KIND, halves(CSV)[0])})
    r = draft({"m.csv": (KIND, CSV), "again.csv": (KIND, CSV)})
    assert sum(i["amount"] for i in r.income) == D("15.5") and any("counts them once" in text for text in said(r, "copy"))


def test_the_tax_report_comes_first(draft):  # noqa: F811
    """The report has 110 of interest with 5 of tax, and the file 10.50 with 0.40. Only the report counts, and both figures are shown."""
    alone, both = draft({"r.pdf": ("mintos", REPORT)}), draft({"m.csv": (KIND, CSV), "r.pdf": ("mintos", REPORT)})
    assert [both.income, both.credits, both.platform_gains, both.totals] == [alone.income, alone.credits, alone.platform_gains, alone.totals]
    says, = said(both, "copy")
    assert says == "r.pdf and m.csv are both from Mintos, so the draft counts only what the tax report shows. They don't show the same: interest 110.00 or 10.50 EUR, tax withheld 5.00 or 0.40 EUR. Check which one is right."
    assert not said(both, "new file") and not said(both, "period")


def test_a_report_with_the_same_interest(draft):  # noqa: F811
    """10 from a claim and 100 from Notes with 5 of tax, as the report has them. Also with the year in two files, and with another currency."""
    first = file(("2026-02-01 08:00:00", "Interest received", "10", "Loan 70000009-01 - "), ("2026-02-02 08:00:00", "Interest received", "60"), ("2026-02-02 08:00:00", "Tax withholding", "-3"))
    last = file(("2026-08-02 08:00:00", "Interest received", "40"), ("2026-08-02 08:00:00", "Tax withholding", "-2"), start=67)
    says, = said(draft({"r.pdf": ("mintos", REPORT), "1.csv": (KIND, first), "2.csv": (KIND, last)}), "copy")
    assert says == "r.pdf and 1.csv, 2.csv are both from Mintos, so the draft counts only what the tax report shows. They show the same interest and the same tax withheld."
    says, = said(draft({"r.pdf": ("mintos", REPORT), "m.csv": (KIND, OTHER)}), "copy")
    assert "also has payments in GBP, so the app didn't compare them" in says


def test_its_card_on_the_page(session):  # noqa: F811
    """It takes the place of the tax report, and every row has a name."""
    assert session.add("m.csv", CSV.encode())["type"] == KIND and "mintos" in web.about(2026)["csv"][KIND]["replaces"]
    shown = session.draft(json.dumps(state({"m.csv": {"type": KIND}}, year=2026, used=["mintos"])))["html"]
    assert "gains or losses from sales" in shown and "is missing" not in shown
    c = readback.card(KIND, CSV, read(CSV), 2026)
    assert not c["unread"] and not c["differs"] and ["Interest on Notes", ["7.00 EUR"]] in [list(x) for x in c["read"]] and sum(len(rows) for _, rows in c["left"]) == 10
    c = readback.card(KIND, CSV.replace('"Bonus"', '"Invented"'), read(CSV), 2026)
    assert len(c["unread"]) == 1


def test_a_safe_copy_keeps_what_a_row_is():
    """Its numbers are invented, but it still shows if a payment is for Notes or for a claim."""
    copied = mask.Mask(2026).table(CSV, KIND)
    shape = lambda text: [(mintos_csv.what(row), *map(bool, mintos_csv.about(row)), row["Currency"]) for _, row in mintos_csv.table(text)]
    assert shape(copied) == shape(CSV) and not {"LVX000TEST01", "70000001", "1000.0000000000000000"} & {*copied.replace("-", " ").replace(",", " ").split()}
