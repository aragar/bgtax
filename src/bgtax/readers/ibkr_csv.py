"""Interactive Brokers Activity Statement as a CSV file, for one account or several together.

It has the trades, dividends, interest and shares in one file. It doesn't say on which market a sale was made or when it was settled, so
the Trade Confirmation Report still helps.
"""
import csv
import re
from collections import Counter
from datetime import date

from ..model import Question, Records, Trade
from .ibkr import CASH, CURRENCY, ISIN, KINDS, MONTHS, PLATFORM, REPAID, TITLES, _role, bond_owned, in_bulgaria, name_bond, offset, one_name, payments, per_hundred, place, plain, unknown, used
from .pdf import UnreadableStatement, covers, number
from .table import Row, of_kind

ZERO = number("0")
DAY = "%Y-%m-%d"
PAID = "Currency", "Account", "Date", "Description", "Amount", "Code"
COLUMNS = {     # of the sections that the app reads. A star stands for any name: other columns of the cash report are parts of its total, and the instruments have no amounts
    "Trades": ("DataDiscriminator", "Asset Category", "Currency", "Account", "Symbol", "Date/Time", "Quantity", "T. Price", "C. Price", "Proceeds", "Notional Value", "Comm/Fee", "Comm in ???", "Basis",
               "Realized P/L", "Realized P/L %", "MTM P/L", "MTM in ???", "Code"),
    "Open Positions": ("DataDiscriminator", "Asset Category", "Currency", "Account", "Symbol", "Open", "Quantity", "Mult", "Accrued Int", "Cost Price", "Cost Basis", "Close Price", "Value", "Unrealized P/L", "Unrealized P/L %", "Code"),
    "Corporate Actions": ("Asset Category", "Currency", "Account", "Report Date", "Date/Time", "Description", "Quantity", "Proceeds", "Value", "Realized P/L", "Code"),
    "Transfers": ("Asset Category", "Currency", "Account", "Symbol", "Date", "Type", "Direction", "Xfer Company", "Xfer Account", "Qty", "Xfer Price", "Market Value", "Realized P/L", "Cash Amount", "Code"),
    "Statement": ("Field Name", "Field Value"), "Cash Report": ("*",), "Financial Instrument Information": ("*",), **dict.fromkeys(TITLES, PAID)}


def sections(text, source=""):
    """{section: its rows}. Each row has the columns of the last heading above it, because a section can have several."""
    out, heads = {}, {}
    for n, row in enumerate(csv.reader(text.lstrip("\ufeff").splitlines()), 1):
        if len(row) > 2 and row[1] == "Header":
            heads[row[0]] = row[2:]
        elif len(row) > 2 and row[1] == "Data" and row[0] in heads:
            out.setdefault(row[0], []).append(Row(heads[row[0]], [*map(plain, row[2:])], COLUMNS.get(row[0], ("*",)), source, n, "."))
        elif len(row) > 2 and row[0] in COLUMNS and row[1] not in ("Data", "SubTotal", "Total", "Notes", "Disclaimer"):
            raise UnreadableStatement(f"{source}, row {n}: the app doesn't know the kind of row {row[1]!r} in {row[0]}")
    return out


def cash_report(parts):
    """{currency: {line: amount}}. The sums have up to nine decimals, and the last ones can be off."""
    out = {}
    for r in parts.get("Cash Report", []):
        if CURRENCY.match(r["Currency"]):
            exact = r.amount("Total")
            cents = round(exact, 2)
            out.setdefault(r["Currency"], {})[r["Currency Summary"].strip()] = cents if abs(exact - cents) < number("0.000001") else exact
    return out


def _when(row):
    """The day and the time of a row. Not every row has a time."""
    time = row["Date/Time"].partition(", ")[2]
    return row.day("Date/Time", DAY + ", %H:%M:%S" * bool(time)), time or "00:00:00"


def _period(fields, year, source):
    """The last day of the file. It must start with the year. If it ends early, the draft says so."""
    title, day = fields.get("Title", ""), rf"({'|'.join(MONTHS)}) (\d+), (\d{{4}})"
    if title not in ("Activity Statement", "Activity Summary"):
        raise UnreadableStatement((f"{source} is the file \"{title}\" of Interactive Brokers" if title else f"{source} is not a CSV from Interactive Brokers") + ". Download the Activity Statement as a CSV instead")
    if not (found := re.fullmatch(rf"{day} - {day}", fields.get("Period", ""))):
        raise UnreadableStatement(f"{source}: expected an Activity Statement for {year}, but it shows no period")
    first, last = (date(int(found[i + 2]), MONTHS.index(found[i]) + 1, int(found[i + 1])) for i in (1, 4))
    if not covers(first, last, year, partial=True):
        raise UnreadableStatement(f"{source} covers {first} to {last}. It must start on {year}-01-01 and end in {year}")
    return last


def statement(text, year, source):
    parts = sections(text, source)
    about = {r["Field Name"]: r["Field Value"] for r in parts.get("Statement", [])}
    last, names, cash = _period(about, year, source), {}, cash_report(parts)
    if not cash:
        raise UnreadableStatement(f"{source}: Cash Report not found")
    for r in parts.get("Financial Instrument Information", []):
        if KINDS.get(r["Asset Category"]) == "bond" and re.fullmatch(ISIN, r.get("Security ID", "")):
            name_bond(names, r["Symbol"], r["Security ID"])
        for symbol in r["Symbol"].split(", ") if r["Asset Category"] == "Stocks" else ():
            names[symbol] = (r["Security ID"] if re.fullmatch(ISIN, r.get("Security ID", "")) else "", r["Description"] or symbol, r.get("Type", ""))
    for r in parts.get("Corporate Actions", []):
        if KINDS.get(r["Asset Category"]) == "bond" and r.amount("Proceeds") and not REPAID.match(f"{r['Description']} -1 1 1 1"):
            raise r.wrong(f"the app doesn't know what happened to this bond, so what you got for it would be missing from the draft: {r['Description']}")
    changes = [f"{r['Asset Category']}\n{r['Currency']}\n{r.day('Report Date', DAY)} {', '.join(map(str, _when(r)))} {r['Description']} " + " ".join(r[k] or "0" for k in ("Quantity", "Proceeds", "Value", "Realized P/L"))
               for r in parts.get("Corporate Actions", []) if CURRENCY.match(r["Currency"])]
    rows = ["\t".join((title, r["Currency"], str(r.day("Date", DAY)), " ".join(r["Description"].split()), r["Amount"])) for title in TITLES for r in parts.get(title, []) if CURRENCY.match(r["Currency"])]
    held, others, bonds = {}, set(), []
    for r in of_kind(parts.get("Open Positions", []), "DataDiscriminator", ("Summary",), ("Lot",)):
        if r["Asset Category"] == "Stocks":
            held[r["Symbol"], r["Currency"]] = held.get((r["Symbol"], r["Currency"]), ZERO) + r.amount("Quantity")
        elif KINDS.get(r["Asset Category"]) == "bond":
            bonds.append(bond_owned(r["Symbol"], r.amount("Quantity"), r["Currency"], names, source))
        elif KINDS.get(r["Asset Category"]) is None:
            others.add(f"{r['Symbol']} ({r['Asset Category']})")
    out = payments("\n".join((about.get("BrokerName", ""), "Corporate Actions", *changes, "Withholding Tax")) + CASH + "\n".join(rows), names, cash,
                   ([(symbol, n, cur) for (symbol, cur), n in held.items()], last == date(year, 12, 31)), source)
    out.bonds = bonds
    out.names = {symbol: name for symbol, (_, name, _) in names.items()}
    out.questions += unknown(others, source)
    trades = _trades(parts.get("Trades", []), names, cash, source, [(t.currency, t.amount) for t in out.trades if t.repaid])
    return out.add(trades).add(_transfers(parts.get("Transfers", []), source))


def _trades(rows, names, cash, source, repaid=()):
    """One record per order, with the day of the trade. Subtotals, and lots that a sale closed, are other kinds of rows. repaid: (currency, amount) of the bonds that were paid back, which the cash report counts as sales."""
    r, moved, conversions, accounts = Records(), {}, {}, {}
    for n, x in enumerate(of_kind(rows, "DataDiscriminator", ("Order",), ("Trade", "SubTotal", "Total", "ClosedLot", "WashSale"))):
        kind, cur, symbol = x["Asset Category"], x["Currency"], x["Symbol"]
        if KINDS.get(kind) is None:
            raise x.wrong(f"trades of type {kind} are not supported yet")
        quantity, amount = x.amount("Quantity"), x.amount("Proceeds")
        if KINDS[kind] == "bond":
            symbol = one_name(symbol)
            per_hundred(symbol, quantity, x.amount("T. Price"), amount, source)
        for c, m in [(cur, amount)] + [(symbol.split(".")[0], quantity)] * (kind == "Forex"):
            moved[c, m > 0] = moved.get((c, m > 0), ZERO) + m
        if kind == "Forex":
            conversions.setdefault(cur, []).append(abs(amount))
            continue
        isin, _, sec_type = names.get(symbol, ("", "", ""))
        ended, (day, time) = used(x["Code"] or "-", KINDS[kind], symbol, quantity, amount), _when(x)
        role = _role(x["Code"] or "-") or "close" * (kind != "Stocks" and bool(ended))
        r.trades.append(Trade(PLATFORM, symbol, KINDS[kind], day, day, "", quantity, amount, cur, source, isin, place(time, n, quantity > 0 and role in ("close", "both")),
                              "Ep" in x["Code"].split(";"), sec_type, role=role, row=x.n, used=ended, local=in_bulgaria(day, time),
                              account=accounts.setdefault(x.get("Account"), len(accounts))))
    for cur, amount in repaid:
        moved[cur, True] = moved.get((cur, True), ZERO) + amount
    offset(r, source)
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
        r.questions.append(Question("market report", "This file doesn't show on which market a share was sold, and only a sale on a regulated market or a growth market in the EU or the EEA is tax-free. Add the Trade Confirmation Report "
                                    "for the same days. Until then every sale counts as taxable.", source))
    return r


def _transfers(rows, source):
    """Shares moved between your own accounts are not sold. If both accounts are in the file, each one shows the move, and the two rows cancel out."""
    r, moves = Records(), Counter()
    for x in rows:
        if x["Symbol"] and re.search(r"\d", x["Qty"]):
            moves[x["Symbol"], x["Date"], x.get("Account", ""), x["Xfer Account"], x.amount("Qty")] += 1
    outside = {}
    for (symbol, day, own, other, n), times in moves.items():
        if n and (alone := times - (own and moves.get((symbol, day, other, own, -n), 0) or 0)) > 0:             # a file for one account doesn't name its own
            outside.setdefault((symbol, n > 0), []).append((day, n * alone))
    for (symbol, came), found in outside.items():
        what = f"{abs(sum(n for _, n in found)).normalize():f} {symbol} {'came from' if came else 'went to'} an account that is not in this file ({', '.join(sorted({day for day, _ in found}))}). "
        r.questions.append(Question("transfer", what + ("That is not a purchase. If no other file shows when you bought them, add the purchase. For free shares from your employer, the price is the value that was taxed with your salary." if came else
                                    "That is not a sale if the account is yours. If it isn't, check if this was a sale or a gift."), source))
    return r
