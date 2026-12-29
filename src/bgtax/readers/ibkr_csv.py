"""Interactive Brokers Activity Statement as a CSV file, for one account or several together.

It holds the trades, dividends, interest and holdings in one file. It doesn't say on which market a sale was made,
so the Trade Confirmation Report still helps with sales in Europe."""
import csv
import re
from datetime import date, datetime

from ..model import Question, Records, Trade
from .ibkr import CASH, ISIN, KINDS, MONTHS, _paid, assemble
from .pdf import UnreadableStatement, number

ZERO = number("0")


def _sections(text):
    """section -> rows as {column: value}. A section can change its columns halfway, with a new Header row."""
    out, heads = {}, {}
    for row in csv.reader(text.lstrip("\ufeff").splitlines()):
        if len(row) < 3:
            continue
        if row[1] == "Header":
            heads[row[0]] = row[2:]
        elif row[1] == "Data" and row[0] in heads:
            out.setdefault(row[0], []).append(dict(zip(heads[row[0]], row[2:])))
    return out


def _period(fields, year, source):
    """The file must start on 1 January. One that ends before 31 December is read, but the draft says it is not complete."""
    day = rf"({'|'.join(MONTHS)}) (\d+), (\d{{4}})"
    found = re.fullmatch(rf"{day} - {day}", fields.get("Period", ""))
    if not found or not re.match(r"Activity (Statement|Summary)", fields.get("Title", "")):
        raise UnreadableStatement(f"{source}: expected an Activity Statement from Interactive Brokers for {year}")
    first, last = (date(int(found[i + 2]), MONTHS.index(found[i]) + 1, int(found[i + 1])) for i in (1, 4))
    if first != date(year, 1, 1) or last.year != year:
        raise UnreadableStatement(f"{source} covers {first} to {last}. It must start on {year}-01-01 and end in {year}")
    return last


def statement(text, year, source):
    try:
        return _statement(text, year, source)
    except KeyError as column:
        raise UnreadableStatement(f"{source}: the column {column} is missing. Download the statement again in English") from None


def _statement(text, year, source):
    parts = _sections(text)
    last = _period({r["Field Name"]: r["Field Value"] for r in parts.get("Statement", [])}, year, source)
    table = lambda name: [r for r in parts.get(name, []) if not next(iter(r.values())).startswith("Total")]
    names = {}
    for r in table("Financial Instrument Information"):
        for symbol in r["Symbol"].split(", "):
            isin = r.get("Security ID", "")
            names[symbol] = (isin if re.fullmatch(ISIN, isin) else "", r.get("Description", ""), r.get("Type", ""))
    cash = {}
    for r in table("Cash Report"):
        if re.fullmatch(r"[A-Z]{3}", r["Currency"]):
            cash.setdefault(r["Currency"], {})[r["Currency Summary"].strip()] = number(r["Total"])
    if not cash:
        raise UnreadableStatement(f"{source}: Cash Report not found")
    paid_rows = CASH + "\n".join("\t".join((title, r["Currency"], r["Date"], r["Description"].replace("\t", " "), r["Amount"]))
                                 for title in ("Dividends", "Withholding Tax") for r in table(title))
    changes = [(r["Currency"], " ".join([r["Report Date"], r["Date/Time"], *(r[k] or "0" for k in ("Description", "Quantity", "Proceeds", "Value", "Realized P/L"))]))
               for r in table("Corporate Actions") if r.get("Report Date")]
    held, other = {}, set()
    for r in table("Open Positions"):
        if r.get("DataDiscriminator") == "Summary":
            if r["Asset Category"] == "Stocks":
                key = r["Symbol"], r["Currency"]
                held[key] = held.get(key, 0) + number(r["Quantity"])
            elif KINDS.get(r["Asset Category"]) is None:
                other.add(f"{r['Symbol']} ({r['Asset Category']})")
    out = assemble(names, cash, lambda cur, lines: _paid(paid_rows, cur, names, source, lines), True, changes,
                   [(s, n, c) for (s, c), n in held.items()], "\n".join(r["Description"] for r in table("Withholding Tax")), source)
    ask = lambda topic, words: out.questions.append(Question(topic, words, source))
    if other:
        ask("holding", f"You held {', '.join(sorted(other))}. The app doesn't know this type yet. Check by hand if it belongs in Appendix 8, part I.")
    out.add(_trades(table("Trades"), names, cash, source))
    _transfers(table("Transfers"), ask)
    if last != date(year, 12, 31):
        ask("period", f"The Interactive Brokers file ends on {last}, so this draft is not complete. Download it again after 31 December.")
    return out


def _trades(rows, names, cash, source):
    r, totals, conversions = Records(), {}, {}
    rows = sorted((x for x in rows if x.get("DataDiscriminator") == "Order"), key=lambda x: x["Date/Time"])
    for n, x in enumerate(rows):
        kind, cur, symbol = x["Asset Category"], x["Currency"], x["Symbol"]
        if KINDS.get(kind) is None:
            raise UnreadableStatement(f"{source}: trades of type {kind} are not supported yet")
        quantity, amount = number(x["Quantity"]), number(x["Proceeds"])
        moved = [(cur, amount)]
        if kind == "Forex":
            moved.append((symbol.split(".")[0], quantity))
            conversions.setdefault(cur, []).append(abs(amount))
        for c, m in moved:
            totals[c, m > 0] = totals.get((c, m > 0), 0) + m
        if kind == "Forex":
            continue
        day = datetime.strptime(x["Date/Time"][:10], "%Y-%m-%d").date()
        isin, _, sec_type = names.get(symbol, ("",) * 3)
        r.trades.append(Trade("Interactive Brokers", symbol, KINDS[kind], day, day, "", quantity, amount, cur, source, isin, n,
                              "Ep" in x["Code"].split(";"), sec_type))
    for cur, amounts in conversions.items():
        r.notes.append(Question("currency_conversion", f"{len(amounts)} conversions between euro and {cur}, {sum(amounts)} {cur} in total.", source))
    for cur, lines in cash.items():
        for sold, what in ((True, "Trades (Sales)"), (False, "Trades (Purchase)")):
            shown, read = lines.get(what, lines.get("Net " + what, ZERO)), totals.get((cur, sold), ZERO)
            if abs(shown - read) > number("0.05"):
                r.questions.append(Question("trade total", f"{what} in {cur} add up to {read}, but the cash report shows {shown}. Check them by hand.", source))
    if r.trades:
        r.questions.append(Question("settlement date", "This file has no settlement dates. The trade date is used.", source))
    if any(t.kind == "stock" and t.quantity < 0 and t.currency != "USD" for t in r.trades):
        r.questions.append(Question("market report", "This file doesn't show on which market each sale was made. Add the Trade Confirmation Report too. "
                                    "Without it, sales in Europe count as taxable.", source))
    return r


def _transfers(rows, ask):
    """Shares moved between your own accounts are not a sale. When both sides are in the file they cancel out."""
    moved = {}
    for r in rows:
        if r.get("Symbol") and re.fullmatch(r"-?[\d,.]+", r.get("Qty", "")):
            moved[r["Symbol"]] = moved.get(r["Symbol"], 0) + number(r["Qty"])
    for symbol, n in moved.items():
        if n > 0:
            ask("transfer", f"{n.normalize():f} {symbol} came in from an account that is not in this file. Add when you bought them and what you paid.")
        elif n:
            ask("transfer", f"{-n.normalize():f} {symbol} went to an account that is not in this file. That is not a sale if the account is yours. Add that account's file too.")


def combine(found):
    """found: [(type, records)]. The CSV holds the same trades as the Trade Confirmation Report, and that report also prints
    the market, so its trades are used when both agree."""
    files = [r for t, r in found if t == "ibkr-csv"]
    if not files:
        return
    if any(t == "ibkr-activity" for t, _ in found):
        raise ValueError("The Interactive Brokers Activity Statement is there twice, as a PDF and as a CSV. Keep only one")
    reports = [r for t, r in found if t == "ibkr-trades"]
    if not reports:
        return

    def totals(records):
        out = {}
        for t in (t for r in records for t in r.trades if not t.delisted):
            key = t.isin or t.symbol, t.traded, t.quantity > 0
            out[key] = out.get(key, 0) + t.quantity
        return out
    if totals(files) == totals(reports):
        for r in files:
            r.trades = [t for t in r.trades if t.delisted]
            r.notes = [n for n in r.notes if n.topic != "currency_conversion"]
            r.questions = [q for q in r.questions if q.topic not in ("settlement date", "market report")]
    else:
        for r in reports:
            r.trades, r.notes, r.questions = [], [], []
        files[0].questions.append(Question("trades differ", "The Trade Confirmation Report and the CSV don't show the same trades, so only the CSV is used. "
                                           "Download both for the same accounts and the same period."))
