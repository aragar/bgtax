"""An invented Portfolio Performance file."""
from datetime import date
from decimal import Decimal as D

from bgtax import compare
from bgtax.model import Dividend, Income, Records, Trade


def booking(tag, kind, day, amount, shares=0, ref="", extra=""):
    return (f"<{tag}><uuid>x</uuid><date>{day}T00:00</date><currencyCode>EUR</currencyCode><amount>{amount}</amount>"
            f"{ref}<shares>{shares}</shares><type>{kind}</type>{extra}</{tag}>")


SEC = '<security reference="../../../../../securities/security[2]"/>'
FILE = ("<client><securities><security><name>One</name></security><security><name>Two</name><isin>DE000TEST001</isin></security></securities><accounts><account><name>Broker</name><transactions>"
        + booking("account-transaction", "DIVIDENDS", "2026-05-01", 900, ref=SEC, extra='<units><unit type="TAX"><amount currency="EUR" amount="100"/></unit></units>')
        + booking("account-transaction", "DIVIDENDS", "2026-06-01", 700, ref=SEC) + booking("account-transaction", "INTEREST", "2026-01-31", 5000)
        + booking("account-transaction", "INTEREST", "2026-02-28", 5010) + booking("account-transaction", "INTEREST", "2025-12-31", 99999)
        + "</transactions></account></accounts><portfolios><portfolio><name>Shares</name><transactions>"
        + booking("portfolio-transaction", "SELL", "2026-03-02", 3000, 300000000, SEC) + booking("portfolio-transaction", "SELL", "2026-04-02", 4000, 100000000, SEC)
        + "</transactions></portfolio></portfolios></client>")


def test_only_what_is_missing_is_listed(tmp_path):
    path = tmp_path / "p.xml"
    path.write_text(FILE)
    assert compare.read(path)[0]["isin"] == "DE000TEST001"
    day, r = date(2026, 3, 2), Records()
    r.trades += [Trade("B", "TWO", "stock", day, day, "X", D(-q), D(10), "EUR", "s") for q in (1, 2)]       # one order of 3 in two executions
    r.dividends.append(Dividend("TWO", "", "Two", date(2026, 5, 2), D(10), D(1), "EUR", "s"))
    r.income += [Income("Lender", "603", D(100), "EUR", "s"), Income("Lender", "606", D("0.10"), "EUR", "s")]
    before = repr(r)
    texts = [q.text for q in compare.differences(path, r, 2026)]
    assert len(texts) == 2 and "1 dividends in Broker, 7" in texts[0] and "1 sales in Shares, 40" in texts[1]
    assert repr(r) == before                # nothing in the draft changes
