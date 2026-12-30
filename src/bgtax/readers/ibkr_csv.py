"""Interactive Brokers Activity Statement as a CSV file, for one account or several together.

It has the trades, dividends, interest and shares in one file. It doesn't say on which market a sale was made or when it was settled, so
the Trade Confirmation Report still helps.
"""
import csv
import re
from collections import Counter
from datetime import date, datetime

from ..model import Question, Records, Trade
from .ibkr import CASH, CURRENCY, ISIN, KINDS, MONTHS, PLATFORM, TITLES, _role, payments, place, same_second
from .pdf import UnreadableStatement, number

ZERO = number("0")


def sections(text):
    """{section: its rows as {column: value}}. Each row has the columns of the last heading above it, because a section can have several."""
    out, heads = {}, {}
    for row in csv.reader(text.lstrip("\ufeff").splitlines()):
        if len(row) > 2 and row[1] == "Header":
            heads[row[0]] = row[2:]
        elif len(row) > 2 and row[1] == "Data" and row[0] in heads:
            out.setdefault(row[0], []).append(dict(zip(heads[row[0]], row[2:])))
    return out


def cash_report(parts):
    """{currency: {line: amount}}. The sums have up to nine decimals, and the last ones can be off."""
    out = {}
    for r in parts.get("Cash Report", []):
        if CURRENCY.match(r["Currency"]):
            exact = number(r["Total"])
            cents = round(exact, 2)
            out.setdefault(r["Currency"], {})[r["Currency Summary"].strip()] = cents if abs(exact - cents) < number("0.000001") else exact
    return out


def _period(fields, year, source):
    """The last day of the file. It must start with the year. If it ends early, the draft says so."""
    title, day = fields.get("Title", ""), rf"({'|'.join(MONTHS)}) (\d+), (\d{{4}})"
    if title not in ("Activity Statement", "Activity Summary"):
        raise UnreadableStatement((f"{source} is the file \"{title}\" of Interactive Brokers" if title else f"{source} is not a CSV from Interactive Brokers") + ". Download the Activity Statement as a CSV instead")
    if not (found := re.fullmatch(rf"{day} - {day}", fields.get("Period", ""))):
        raise UnreadableStatement(f"{source}: expected an Activity Statement for {year}, but it shows no period")
    first, last = (date(int(found[i + 2]), MONTHS.index(found[i]) + 1, int(found[i + 1])) for i in (1, 4))
    if first != date(year, 1, 1) or last.year != year:
        raise UnreadableStatement(f"{source} covers {first} to {last}. It must start on {year}-01-01 and end in {year}")
    return last


def statement(text, year, source):
    try:
        return _statement(sections(text), year, source)
    except KeyError as column:
        raise UnreadableStatement(f"{source}: the column {column} is missing. Download the statement again, in English") from None
    except ValueError as wrong:             # a date that another program wrote its own way
        raise UnreadableStatement(f"{source}: {wrong}. If another program saved this file, such as Excel, download it again") from None


def _statement(parts, year, source):
    about = {r["Field Name"]: r["Field Value"] for r in parts.get("Statement", [])}
    last, names, cash = _period(about, year, source), {}, cash_report(parts)
    if not cash:
        raise UnreadableStatement(f"{source}: Cash Report not found")
    for r in parts.get("Financial Instrument Information", []):
        for symbol in r["Symbol"].split(", ") if r["Asset Category"] == "Stocks" else ():
            names[symbol] = (r["Security ID"] if re.fullmatch(ISIN, r.get("Security ID", "")) else "", r["Description"] or symbol, r.get("Type", ""))
    changes = [f"{r['Currency']}\n{date.fromisoformat(r['Report Date'])} {datetime.fromisoformat(r['Date/Time'].replace(', ', ' ')):%Y-%m-%d, %H:%M:%S} {r['Description']} " + " ".join(r[k] or "0" for k in ("Quantity", "Proceeds", "Value", "Realized P/L"))
               for r in parts.get("Corporate Actions", []) if CURRENCY.match(r["Currency"])]
    rows = ["\t".join((title, r["Currency"], r["Date"], " ".join(r["Description"].split()), r["Amount"])) for title in TITLES for r in parts.get(title, []) if CURRENCY.match(r["Currency"])]
    held, others = {}, set()
    for r in parts.get("Open Positions", []):
        if r["DataDiscriminator"] == "Summary" and r["Asset Category"] == "Stocks":
            held[r["Symbol"], r["Currency"]] = held.get((r["Symbol"], r["Currency"]), ZERO) + number(r["Quantity"])
        elif r["DataDiscriminator"] == "Summary" and KINDS.get(r["Asset Category"]) is None:
            others.add(f"{r['Symbol']} ({r['Asset Category']})")
    out = payments("\n".join((about.get("BrokerName", ""), "Corporate Actions", *changes, "Withholding Tax")) + CASH + "\n".join(rows), names, cash,
                   ([(symbol, n, cur) for (symbol, cur), n in held.items()], last == date(year, 12, 31)), source)
    out.names = {symbol: name for symbol, (_, name, _) in names.items()}
    if others:
        out.questions.append(Question("holding", f"You owned {', '.join(sorted(others))}. The app doesn't know this type. Check if it belongs in Appendix 8, part I.", source))
    return out.add(_trades(parts.get("Trades", []), names, cash, source)).add(_transfers(parts.get("Transfers", []), source))


def _trades(rows, names, cash, source):
    """One record per order, with the day of the trade. Subtotals, and lots that a sale closed, are other kinds of rows."""
    r, moved, conversions = Records(), {}, {}
    for n, x in enumerate(x for x in rows if x["DataDiscriminator"] == "Order"):
        kind, cur, symbol, quantity, amount = x["Asset Category"], x["Currency"], x["Symbol"], number(x["Quantity"]), number(x["Proceeds"])
        if KINDS.get(kind) is None:
            raise UnreadableStatement(f"{source}: trades of type {kind} are not supported yet")
        for c, m in [(cur, amount)] + [(symbol.split(".")[0], quantity)] * (kind == "Forex"):
            moved[c, m > 0] = moved.get((c, m > 0), ZERO) + m
        if kind == "Forex":
            conversions.setdefault(cur, []).append(abs(amount))
            continue
        day, _, time = x["Date/Time"].partition(", ")
        isin, _, sec_type = names.get(symbol, ("", "", ""))
        role, day = _role(x["Code"] or "-"), date.fromisoformat(day)
        r.trades.append(Trade(PLATFORM, symbol, KINDS[kind], day, day, "", quantity, amount, cur, source, isin, place(time, n, quantity > 0 and role in ("close", "both")),
                              "Ep" in x["Code"].split(";"), sec_type, role=role))
    same_second(r, source)
    for cur, amounts in conversions.items():
        r.notes.append(Question("currency_conversion", f"{len(amounts)} conversions between euro and {cur}, {sum(amounts)} {cur} in total.", source))
    for cur in sorted({*cash, *(c for c, _ in moved)}):
        for sold, what in ((True, "Trades (Sales)"), (False, "Trades (Purchase)")):
            lines = cash.get(cur, {})
            shown, read = lines.get(what, lines.get(f"Net {what}", ZERO)), moved.get((cur, sold), ZERO)
            if abs(shown - read) > number("0.05"):
                raise UnreadableStatement(f"{source}: {what} in {cur} add up to {read}, but the cash report shows {shown}. Download the statement again, with all its sections")
    if r.trades:
        r.questions.append(Question("settlement date", "This file doesn't show when a trade was settled. The day of the trade is used.", source))
    if any(t.kind == "stock" and t.quantity < 0 for t in r.trades):
        r.questions.append(Question("market report", "This file doesn't show on which market a share was sold, and only a sale on a regulated market in the EU is tax-free. Add the Trade Confirmation Report "
                                    "for the same days. Until then every sale counts as taxable.", source))
    return r


def _transfers(rows, source):
    """Shares moved between your own accounts are not sold. If both accounts are in the file, each one shows the move, and the two rows cancel out."""
    r, moves = Records(), Counter()
    for x in rows:
        if x["Symbol"] and re.search(r"\d", x["Qty"]):
            moves[x["Symbol"], x["Date"], x.get("Account", ""), x["Xfer Account"], number(x["Qty"])] += 1
    outside = {}
    for (symbol, day, own, other, n), times in moves.items():
        if n and (alone := times - (own and moves.get((symbol, day, other, own, -n), 0) or 0)) > 0:             # a file for one account doesn't name its own
            outside.setdefault((symbol, n > 0), []).append((day, n * alone))
    for (symbol, came), found in outside.items():
        what = f"{abs(sum(n for _, n in found)).normalize():f} {symbol} {'came from' if came else 'went to'} an account that is not in this file ({', '.join(sorted({day for day, _ in found}))}). "
        r.questions.append(Question("transfer", what + ("That is not a purchase. If no other file shows when you bought them, add the purchase." if came else
                                    "That is not a sale if the account is yours. If it isn't, check if this was a sale or a gift."), source))
    return r
