"""What the page shows about each file before any tax: every row is read, left out with a reason, or shown as not read. Invented data only."""
import json
from datetime import date

import pytest

import samples
from bgtax import cli, readback, web
from bgtax.readers import p2p
from test_page import FILES, fits, pdf, tab  # noqa: F401


def card(name, change=lambda text: text, year=2026):
    kind = name.split("/")[0]
    text = change(samples.text(name))
    return readback.card(kind, text, cli.READERS[kind](text, year, "x"), year)


# The one sample with a row that can't be read: that row, and the total that it is missing from.
UNREAD = {"ibkr-activity/13-dividends-corrected": (["2026-09-15 Dividends: Something new 7.00 USD"], [["Dividends", "44.00 USD", "51.00 USD"]])}


@pytest.mark.parametrize("name", [n for n, _, refused in samples.layouts() if not refused])
def test_nothing_is_called_unread_in_a_statement_that_is_read_in_full(name):
    c = card(name, year=2025 if name.startswith("return/") else 2026)
    assert (c["unread"], c["differs"]) == UNREAD.get(name, ([], []))
    assert bool(c["first"]) == (not name.startswith(("amundi", "return/", "revolut-excel/", "revolut-crypto/", "revolut-profit-loss/", "trading212/", "mintos-csv/", "certificate/"))) and (c["read"] or name.endswith("-empty"))


def test_the_card_of_a_yearly_statement_of_an_employee_plan():
    assert card("amundi/03-yearly-statement")["read"] == [("2 plans owned at the end", [])]


def test_the_card_tells_interest_added_from_interest_paid_out():
    assert card("bondora/01-go-and-grow")["read"] == [("Interest added", ["7.00 EUR"]), ("Interest paid out", ["5.00 EUR"]), ("Bonuses and other income", ["3.00 EUR"])]


def test_a_share_that_you_own_is_never_left_out_without_a_word():
    """A row that can't be read becomes a question, but the rows of the next section don't, whatever its title."""
    row, text = "TWO WORDS HERE 20 1 2.15 43.00 2.5000 50.00 7.00", samples.text("ibkr-activity/01-accruals-only")
    cut = text.replace("\nForex Balances\n", f"\n{row}\nMark-to-Market Performance Summary\nTST 1 2 3.00 4.00 5.00 6.00 7.00 8.00\n")
    assert cut != text
    found, before = (cli.READERS["ibkr-activity"](t, 2026, "x") for t in (cut, text))
    assert [q.text for q in found.questions if q not in before.questions] == [f"This row of Open Positions could not be read, so the list of shares may leave a share out: {row}."]
    assert before.lists_owned and not found.lists_owned and found.holdings == before.holdings
    assert readback.card("ibkr-activity", cut, found, 2026)["unread"] == [row]


PRIZES = [
    ("iuvo/01-with-iuvosave", "{}\nOriginators", ["Loyalty prize 12.00 EUR", "Loyalty prize 12.00 EUR (gross)", "Loyalty prize 12.00 EUR *", "iuvoSAVE prize 12.00 EUR", "Total rewards from friends 12.00 EUR", "Bonus without fees 12.00 EUR",
                                                    "Loyalty prize\n12.00 EUR", "Loyalty prize 12", "Loyalty prize\n12", "Loyalty prize 1 200", "Loyalty prize 120 15", "Interest earned at fixed rate\n120"]),
    ("bondora/01-go-and-grow", None, ["Bonus income received from friends 12.00€", "Loyalty prize 12.00€ *"]),
    ("robocash/01-tax-report", None, ["Invested bonus from friends €12.00", "Taxes withheld abroad €12.00", "Loyalty prize €12.00 *"]),
    ("revolut-flexible-cash/01-one-currency", None, ["Loyalty prize 12.00 *", "Loyalty prize 12", "Loyalty prize €12"]),
    ("mintos/01-with-income", "See detailed information in Annex No.4\n{}", ["Loyalty prize EUR 12.00 12.00"]),
    ("mintos/01-with-income", "Reporting year: 2026\n{}", ["Loyalty prize EUR 12.00 12.00"]),
    ("revolut-securities/01-several-years", None, ["16 Sept 2026 10:00:00 GMT BBB Dividend €20 €0 €0", "6 Aug 2026 10:00:00 GMT BBB Dividend €20 €0 €0", "16 Aug 2026 AAB Merger - Stock 4 €20",
                                                    "2026-03-08 10:00:00 GMT BBB Dividend €5 €0 €0", "08 MAR 2026 10:00:00 GMT BBB Dividend €5 €0 €0", "Interest on cash €5 €0 €0"]),
    ("mintos/01-with-income", "The amounts in the table above\n{}", ["the investor received the following campaign rewards:\nCashback EUR 12.00 12.00"]),
    ("mintos/01-with-income", "Interest earned from investments in Claims:\n{}", ["Campaign rewards received:\nCashback EUR 12.00 12.00", "Other:\nCashback EUR 12.00 12.00", "the investor received the following campaign rewards:\nCashback EUR 12.00 12.00"]),
    ("mintos/01-with-income", "From investments in\n{}", ["Referral bonus EUR 12", "Referral bonus 12,00 EUR"]),
    ("revolut-flexible-cash/01-one-currency", None, ["Total Bonus Paid\n12.00", "Bonus Paid\n12.00", "Loyalty prize: 12", "Bonus Value\n12.00", "Other income\n12"]),
    ("iuvo/01-with-iuvosave", None, ["Bonus for the year: 12", "Prize of the year 300", "Referral code bonus: 15", "Bonus issued: 25", "Income with no tax: 12", "VAT: 12", "Date bonus 12", "Loyalty prize: 1234567", "Cashback 03/2026: 12"]),
    ("mintos/01-with-income", "The amounts in the table above\n{}", ["The Investor earned the following campaign rewards:\nCashback EUR 12.00 12.00", "Campaign rewards received by the investor:\nCashback EUR 12.00 12.00"]),
]


@pytest.mark.parametrize("name, place, row", [(n, p, r) for n, p, rows in PRIZES for r in rows])
def test_a_row_that_the_reader_passes_over_is_shown(name, place, row):
    """The reader takes the statement without a word about this row, or the row is checked against what it read before."""
    kind, text = name.split("/")[0], samples.text(name)
    found = cli.READERS[kind](text, 2026, "x")
    where = (place or "").replace("{}", "").strip()
    assert where in text
    more = text.replace(where, place.format(row), 1) if place else text.rstrip() + f"\n{row}\n"
    unread = readback.card(kind, more, found, 2026)["unread"]
    assert unread[0] == row.replace(":\n", ":@").rpartition("@")[2].replace("\n", " ") and (len(unread) == 1 or "Claims:" in place)          # below a new heading nothing is known


FUND, MINTOS = "revolut-flexible-cash/01-one-currency", "mintos/01-with-income"


@pytest.mark.parametrize("name, old, new", [
    *((FUND, "", f"{line}\n") for line in ("Testgrad\n1000", "Ivana Testova\n12", "Revolut Securities Europe UAB\n2")),
    *((n, None, line) for n in (FUND, "iuvo/01-with-iuvosave", "bondora/01-go-and-grow", "robocash/03-income-statement") for line in ("Page: 2", "Phone: 0888123456", "Generated: 05.01.2027", "Year: 2026", "Customer ID: 123456", "Interest rate 12%", "Support 0700 12 345", "Phone: 088 812 3456", "Tax ID\n1234567", "Company code: 305799582")),
    *((FUND, None, line) for line in ("Testgrad\n1000", "Ivana Testova\n12", "Date Description Value\n12.00", "Date Description Value, EUR Units\n12.00", "Sept 2026, 08:00:00\n4 BUY EUR Class R\nIE000TEST012\n100.00 1.00 100.00", "Interest PAID\n0.50", "Units\n12.00")),
    (MINTOS, "From investments in\n", "From investments in\nLoans, of which:\n"), (MINTOS, "Bonus EUR", "Including:\nBonus EUR"), (MINTOS, None, "Annex No.2\nPayments received from borrowers:\nLoan 123 EUR 4.00 4.00"),
    (MINTOS, None, "Deposits & Withdrawals\nIn the period from 01.01.2026 to 31.12.2026 the investor made the following transfers:\n01.01.2026 – 31.12.2026 EUR 5.00 Deposit"),
    (MINTOS, None, "Deposits & Withdrawals\nAmounts received:\nDeposits EUR 500.00 500.00")])
def test_other_lines_are_not_shown_as_a_row_that_was_not_read(name, old, new):
    kind, text = name.split("/")[0], samples.text(name)
    assert (old or "") in text
    more = f"{text.rstrip()}\n{new}\n" if old is None else text.replace(old, new, 1) if old else new + text
    assert not readback.card(kind, more, cli.READERS[kind](text, 2026, "x"), 2026)["unread"]


def test_a_lender_in_a_robocash_statement_explains_the_interest_or_is_not_read():
    text = samples.text("robocash/03-income-statement")
    found = cli.READERS["robocash"](text, 2026, "x")
    assert not readback.card("robocash", text, found, 2026)["unread"]
    assert "Loyalty prize €12.00" in readback.card("robocash", text.replace("Lender Two", "Loyalty prize €12.00\nLender Two"), found, 2026)["unread"]


def test_other_parts_of_an_activity_statement_are_not_positions():
    text = samples.text("ibkr-activity/02-cash-rows")
    without = text.replace("\nForex Balances\n", "\nTrades\nStocks\nXYZ 2026-03-02, 10:00:00 -3 5.00 5.00 15.00 -1.00 1.50 C\n")
    assert without != text and not card("ibkr-activity/02-cash-rows", lambda _: without)["unread"]


def test_a_bond_is_an_open_position_that_the_app_knows():
    left = dict(card("ibkr-activity/10-bonds")["left"])
    assert [x[:18] for x in left["an open position that is not a share or a fund"]] == ["DEMCO 4.5 06/30/29"] and "asked about in your draft" not in left


def test_a_type_that_the_app_has_no_name_for_is_never_a_share():
    """Its row looks like the one of a share. So it's a question, and the card says so, in the PDF and in the CSV."""
    row, text = "XTST 10 1 2.00 20.00 2.5000 25.00 5.00", samples.text("ibkr-activity/01-accruals-only")
    with_it = text.replace("\nForex Balances\n", f"\nMetals\nUSD\n{row}\nForex Balances\n")
    found, before = (cli.READERS["ibkr-activity"](t, 2026, "x") for t in (with_it, text))
    asks = ["You owned XTST (Metals). The app doesn't know this type. Check if it belongs in Appendix 8, part I."]
    assert with_it != text and found.holdings == before.holdings and found.lists_owned and [q.text for q in found.questions if q not in before.questions] == asks
    shown = readback.card("ibkr-activity", with_it, found, 2026)
    assert not shown["unread"] and row in dict(shown["left"])["asked about in your draft"]
    table = samples.text("ibkr-csv/02-one-account")
    line = next(x for x in table.splitlines() if x.startswith("Open Positions,Data,Summary,Stocks,"))
    with_it = table.replace(line, line + "\n" + line.replace(",Stocks,", ",Metals,"))
    found = cli.READERS["ibkr-csv"](with_it, 2026, "x")
    symbol = found.holdings[0].symbol
    (asks,) = [q.text for q in found.questions if q.topic == "holding"]
    assert f"{symbol} (Metals). The app doesn't know this type." in asks
    assert [x for x in dict(readback.card("ibkr-csv", with_it, found, 2026)["left"])["asked about in your draft"] if x.startswith(f"{symbol} ")]


def test_a_trade_that_got_lost_is_noticed_twice():
    text = samples.text("ibkr-trades/01-order-and-executions")
    found = cli.READERS["ibkr-trades"](text, 2026, "x")
    found.trades = [t for i, t in enumerate(t for t in found.trades if t.kind == "stock") if i] + [t for t in found.trades if t.kind != "stock"]
    c = readback.card("ibkr-trades", text, found, 2026)
    assert "1 more trades in the statement" in c["unread"][0] and c["differs"]


def test_rows_that_are_left_out_have_a_reason():
    c = card("lendermarket/01-itemised")
    assert dict(c["left"])["a balance"] and all(why and rows for why, rows in c["left"])
    assert ["Interest", ["100.00 EUR"]] == list(c["read"][0]) and c["matches"] == 1


def test_letters_printed_twice_are_read_once():
    assert p2p.once("TToottaall 1100€€\nA hill 11€") == "Total 10€\nA hill 11€"


def test_gaps_and_days_in_two_files_are_said():
    def file(first, last, account="417", kind="ibkr-trades"):
        return kind, {"first": first, "last": last, "account": account}
    said = readback.between({"b": file("2026-07-02", "2026-12-31"), "a": file("2026-01-01", "2026-06-30")})
    assert said == {"b": ["No file covers 1 Jul 2026 to 1 Jul 2026."]}
    assert "same account" in readback.between({"a": file("2026-01-01", "2026-12-31"), "b": file("2026-12-31", "2026-12-31")})["b"][0]
    assert "two accounts" in readback.between({"a": file("2026-01-01", "2026-12-31", ""), "b": file("2026-01-01", "2026-12-31", "")})["b"][0]
    assert not readback.between({"a": file("2026-01-01", "2026-12-31"), "b": file("2026-01-01", "2026-12-31", "418"), "c": file(None, None), "d": file("2026-01-01", "2026-12-31", kind="iuvo")})
    assert readback.period("mintos", "Reporting year: 2026") == (date(2026, 1, 1), date(2026, 12, 31))


def test_a_file_can_be_wrong_for_one_year_and_right_for_another(tmp_path):
    s = web.Session(tmp_path)
    kind = s.add("iuvo.pdf", pdf(FILES["iuvo.pdf"]))["type"]
    asked = json.dumps({"iuvo.pdf": kind})
    assert s.check(asked, 2025)["iuvo.pdf"]["card"]["last"] == "2025-12-31"
    wrong = s.check(asked, 2026)["iuvo.pdf"]
    assert "card" not in wrong and "2026" in wrong["why"]


def test_an_earlier_draft_for_another_year_checks_the_files_again(tab):  # noqa: F811
    tab.get_by_label("Income year").select_option("2025")
    tab.locator("#statements").set_input_files([{"name": "iuvo.pdf", "mimeType": "application/pdf", "buffer": pdf(FILES["iuvo.pdf"])}])
    tab.get_by_text("All read").wait_for(timeout=90000)
    tab.locator("#wait").wait_for(state="hidden")
    tab.get_by_text("Continue from an earlier draft").click()
    tab.locator("#answers").set_input_files([{"name": "a.json", "mimeType": "application/json", "buffer": json.dumps({"year": 2026, "used": ["iuvo"]}).encode()}])
    tab.get_by_text("Not used", exact=True).wait_for(timeout=60000)
    assert tab.get_by_text("All read").count() == 0


def test_it_is_on_the_page_before_the_tax(tab):  # noqa: F811
    tab.get_by_label("Income year").select_option("2025")
    odd, refused = "Loyalty prize 12.00 EUR", "16 Aug 2025 10:00:00 GMT AAB Merger - Stock 4 €20"
    text = samples.text("revolut-securities/01-several-years").replace("2026", "2025").rstrip() + f"\n{refused}\n"
    tab.locator("#statements").set_input_files([{"name": n, "mimeType": "application/pdf", "buffer": pdf(t)} for n, t in {"iuvo.pdf": FILES["iuvo.pdf"] + odd, "bondora.pdf": FILES["bondora.pdf"], "shares.pdf": text}.items()])
    tab.get_by_text(refused).wait_for(timeout=90000)
    tab.locator("#wait").wait_for(state="hidden")
    assert tab.locator(".read").count() == 3 and tab.get_by_text("All read").count() == 1
    assert sorted(tab.locator(".read.bad .tag").all_inner_texts()) == ["1 row not read", "Not used"] and tab.locator(".read.bad pre").first.inner_text() == odd
    read = tab.locator(".read:not(.bad)")                # a file without problems is closed, one with a problem is open
    assert read.get_attribute("open") is None and tab.locator("details.read.bad").get_attribute("open") is not None and not read.get_by_role("button").is_visible()
    read.locator("summary").first.click()
    tab.locator("details.read.bad > summary").click()
    tab.get_by_role("button", name="Other", exact=True).click()
    tab.get_by_role("button", name="Files", exact=True).click()
    assert read.get_by_role("button").is_visible() and tab.locator("details.read.bad").get_attribute("open") is None        # as they were left
    for d in tab.locator(".read details").all():
        d.evaluate("d => d.open = true")
    assert fits(tab)
    tab.get_by_label("Income year").select_option("2026")
    tab.locator(".read.bad").nth(2).wait_for(timeout=60000)
    tab.locator("#wait").wait_for(state="hidden")
    assert tab.get_by_text("Not used", exact=True).count() == 3
    tab.get_by_label("Income year").select_option("2025")
    tab.get_by_text("All read").wait_for(timeout=60000)
    assert tab.locator(".read").count() == 3 and tab.get_by_text("Not used", exact=True).count() == 1 and not tab.errors


def test_a_capital_loss_is_asked_about_and_the_total_still_matches():
    """10 + 5 + 5 - 1 - 2 = 17: the app doesn't deduct the 2, but the statement counts it in its total."""
    seen = card("crowdestor/01-numbered", lambda t: t.replace("Capital loss\n0.00", "Capital loss\n2.00").replace("19.00", "17.00"))
    assert (seen["matches"], seen["differs"], seen["unread"]) == (1, [], []) and ["a loss that the app asks about", ["2.4. Capital loss 2.00"]] in seen["left"]
    seen = card("crowdestor/01-numbered")
    assert (seen["matches"], seen["differs"]) == (1, []) and ["zero", ["2.4. Capital loss 0.00"]] in seen["left"]


def test_a_note_that_comes_later_opens_a_closed_card(tab):  # noqa: F811
    """Two reports for the same days: the first was read well and closed again, so the note has to open it and change its tag."""
    tab.get_by_label("Income year").select_option("2025")
    send = lambda name, text: tab.locator("#statements").set_input_files([{"name": name, "mimeType": "application/pdf", "buffer": pdf(text)}])
    send("z.pdf", FILES["iuvo.pdf"])
    tab.get_by_text("All read").wait_for(timeout=90000)
    tab.locator("#wait").wait_for(state="hidden")
    for _ in range(2):
        tab.locator("details.read > summary").click()
    assert tab.locator("details.read").get_attribute("open") is None
    send("a.pdf", FILES["iuvo.pdf"] + "\n")
    tab.locator("details.read.bad[open]", has_text="z.pdf").wait_for(timeout=60000)
    assert tab.locator("details.read .tag").first.inner_text() == "Check" and tab.locator("details.read", has_text="z.pdf").get_by_text("same days").is_visible() and not tab.errors
