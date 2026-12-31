"""An invented person's year, to try the app without any files.

The statements are made as PDF files and read like real ones. Every name, security and figure in them is invented.
"""
import json

YEAR = 2026
NOTE = "EXAMPLE. All the data is invented. Not a real statement."
STATE = {"year": YEAR, "used": ["ibkr", "lendermarket"], "salary": {}, "reliefs": {"none": True}, "purchases": [], "income": [], "isins": [], "review": {}}

SECURITIES = """Financial Instrument Information
Stocks
EXMO EXAMPLE MOTORS 10001 US000EXAMP01 EXMO NYSE 1 COMMON
EXFO EXAMPLE FOODS 10002 US000EXAMP02 EXFO NYSE 1 COMMON
EXEN EXAMPLE ENERGY 10003 DE000EXAMP03 EXEN IBIS 1 COMMON"""

TRADES = f"""Interactive Brokers
Trade Confirmation Report
January 1, {YEAR} - December 31, {YEAR}
Trades
Acct ID Symbol Trade Date/Time Settle Date Exchange Type Quantity Price Proceeds Comm Fee Order Type Code
Stocks
EUR
X000 EXEN {YEAR}-04-14, 10:00:00 {YEAR}-04-16 - BUY 16 18.7500 -300.00 -3.00 0.00 LMT O
X000 EXEN {YEAR}-04-14, 10:00:00 {YEAR}-04-16 IBIS BUY 16 18.7500 -300.00 -3.00 0.00 LMT O
X000 EXEN {YEAR}-11-10, 10:00:00 {YEAR}-11-12 - SELL -16 24.0000 384.00 -3.00 0.00 LMT C
X000 EXEN {YEAR}-11-10, 10:00:00 {YEAR}-11-12 IBIS SELL -16 24.0000 384.00 -3.00 0.00 LMT C
USD
X000 EXMO {YEAR}-02-10, 16:00:00 {YEAR}-02-11 - BUY 20 50.0000 -1,000.00 -1.00 0.00 LMT O
X000 EXMO {YEAR}-02-10, 16:00:00 {YEAR}-02-11 NYSE BUY 20 50.0000 -1,000.00 -1.00 0.00 LMT O
X000 EXFO {YEAR}-03-03, 16:00:00 {YEAR}-03-04 - BUY 5 40.0000 -200.00 -1.00 0.00 LMT O
X000 EXFO {YEAR}-03-03, 16:00:00 {YEAR}-03-04 NYSE BUY 5 40.0000 -200.00 -1.00 0.00 LMT O
X000 EXMO {YEAR}-09-15, 16:00:00 {YEAR}-09-16 - SELL -10 65.0000 650.00 -1.00 0.00 LMT C
X000 EXMO {YEAR}-09-15, 16:00:00 {YEAR}-09-16 NYSE SELL -10 65.0000 650.00 -1.00 0.00 LMT C
X000 EXFO {YEAR}-10-06, 16:00:00 {YEAR}-10-07 - SELL -5 30.0000 150.00 -1.00 0.00 LMT C
X000 EXFO {YEAR}-10-06, 16:00:00 {YEAR}-10-07 NYSE SELL -5 30.0000 150.00 -1.00 0.00 LMT C
""" + SECURITIES

ACTIVITY = f"""Interactive Brokers
Activity Statement
January 1, {YEAR} - December 31, {YEAR}
Cash Report
Total Securities Futures
Base Currency Summary
Deposits 1,500.00 1,500.00 0.00
EUR
Deposits 400.00 400.00 0.00
Commissions -6.00 -6.00 0.00
USD
Deposits 1,200.00 1,200.00 0.00
Commissions -4.00 -4.00 0.00
Dividends 10.00 10.00 0.00
Withholding Tax -1.00 -1.00 0.00
Open Positions
Symbol Quantity Mult Cost Price Cost Basis Close Price Value Unrealized P/L Code
Stocks
USD
EXMO 10 1 50.0000 500.00 68.0000 680.00 180.00
Forex Balances
""" + SECURITIES
PAID = [("Dividends", "USD", f"{YEAR}-06-15", "EXMO(US000EXAMP01) Cash Dividend USD 0.50 per Share (Ordinary Dividend)", "10.00"),
        ("Withholding Tax", "USD", f"{YEAR}-06-15", "EXMO(US000EXAMP01) Cash Dividend USD 0.50 per Share - US Tax", "-1.00")]

LOANS = f"""Tax statement for operations on Lendermarket from 01.01.{YEAR} - 31.12.{YEAR}
Account value as of 31.12.{YEAR} 1 090.00 €
Available funds as of 31.12.{YEAR} 90.00 €
Deposits 1 000.00 €
Withdrawals 0.00 €
Invested funds 1 000.00 €
Payments Received 290.00 €
- Principal Amount 200.00 €
- Interest 84.00 €
- Late Payment Fees 0.00 €
- Campaign rewards and bonuses 6.00 €"""

WIDE = {".": .278, "-": .333}


def _lines(text):
    return [(40, 40 + 12 * n, line) for n, line in enumerate((NOTE + "\n" + text).splitlines())]


def _paid():
    """The tables of what was paid, one row each. The amounts end where their heading ends, as on a real page."""
    out, top = [(40, 40, NOTE)], 70
    for title, currency, day, what, amount in PAID:
        edge = 700 + 8 * 3.446 - 8 * sum(WIDE.get(c, .556) for c in amount)
        out += [(40, top, title), (40, top + 12, "Date"), (110, top + 12, "Description"), (700, top + 12, "Amount"), (40, top + 24, currency),
                (40, top + 36, day), (110, top + 36, what), (edge, top + 36, amount)]
        top += 70
    return out


def _pdf(*pages, width=842, height=595):
    """A small PDF. Each page is a list of (x, distance from the top, text) in Helvetica, 8 points high."""
    escaped = lambda t: t.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)").encode("cp1252")
    kids = " ".join(f"{4 + 2 * n} 0 R" for n in range(len(pages)))
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", f"<</Type/Pages/Count {len(pages)}/Kids[{kids}]>>".encode(),
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"]
    for n, page in enumerate(pages):
        content = b"BT/F1 8 Tf " + b"".join(b"1 0 0 1 %.2f %d Tm(%s)Tj " % (x, height - top, escaped(t)) for x, top, t in page) + b"ET"
        objects += [f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {width} {height}]/Resources<</Font<</F1 3 0 R>>>>/Contents {5 + 2 * n} 0 R>>".encode(),
                    b"<</Length %d>>stream\n%s\nendstream" % (len(content), content)]
    out, places = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (n, body)
    table = b"".join(b"%010d 00000 n \n" % p for p in places)
    return out + b"xref\n0 %d\n0000000000 65535 f \n%strailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, table, len(objects) + 1, len(out))


def files():
    """The example's statements: {file name: PDF}."""
    return {"Example trades.pdf": _pdf(_lines(TRADES)), "Example account.pdf": _pdf(_lines(ACTIVITY), _paid()), "Example loans.pdf": _pdf(_lines(LOANS))}


def register(shares, today):
    """What ESMA's register could show for the invented shares: all on the regulated market of Xetra."""
    docs = [{"isin": isin, "mic": "XETA", "mrkt_trdng_start_date": "2015-05-04T07:00:00Z", "status_label": "Unchanged", "valid_from_date": "2015-05-05T00:00:00Z"} for isin in sorted(shares)]
    asked = {"q": f"isin:({' OR '.join(sorted(shares))})", "fq": "{!terms f=mic }" + ",".join(sorted({m for of in shares.values() for m in of})), "day": str(today)}
    return json.dumps({"responseHeader": {"status": 0, "params": asked}, "response": {"numFound": len(docs), "docs": docs}})
