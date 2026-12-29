"""Cross-check with a Portfolio Performance file. It only lists differences. No figure in the draft ever comes from it."""
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import date
from decimal import Decimal

from .model import Question

ACCOUNTS = {"account", "portfolio", "accountFrom", "accountTo", "portfolioFrom", "portfolioTo", "referenceAccount"}


def read(path):
    """(kind, type, day, currency, amount, gross, shares, security, isin, account) for every booking."""
    root = ET.parse(path).getroot()
    if root.tag != "client":
        raise ValueError(f"{path.name} is not a Portfolio Performance file saved as XML")
    parent = {child: p for p in root.iter() for child in p}

    def follow(e):
        while e is not None and (ref := e.get("reference")):
            for part in ref.split("/"):
                if part == "..":
                    e = parent[e]
                else:
                    tag, n = re.fullmatch(r"([^\[]+)(?:\[(\d+)\])?", part).groups()
                    e = [c for c in e if c.tag == tag][int(n or 1) - 1]
        return e

    found = []
    for e in root.iter():
        kind = {"account-transaction": "cash", "accountTransaction": "cash", "portfolio-transaction": "shares", "portfolioTransaction": "shares"}.get(e.tag)
        if not kind or e.find("uuid") is None:
            continue
        owner = parent[e]
        while owner is not None and owner.tag not in ACCOUNTS:
            owner = parent.get(owner)
        security = follow(e.find("security"))
        text = lambda x, tag: (x.findtext(tag) or "") if x is not None else ""
        amount = Decimal(text(e, "amount")) / 100
        tax = sum((Decimal(u.find("amount").get("amount")) / 100 for u in e.iterfind("units/unit") if u.get("type") == "TAX" and u.find("amount") is not None), Decimal(0))
        found.append(dict(kind=kind, type=text(e, "type"), day=date.fromisoformat(text(e, "date")[:10]), currency=text(e, "currencyCode"), amount=amount, gross=amount + tax,
                          shares=Decimal(text(e, "shares") or 0) / 10**8, name=text(security, "name"), isin=text(security, "isin"), account=text(follow(owner), "name")))
    return found


def _near(a, b):
    return abs(a - b) <= max(Decimal("0.05"), abs(b) / 100)


def differences(path, records, year):
    """What the file shows for the year and the statements don't."""
    rows = [r for r in read(path) if r["day"].year == year]
    out = defaultdict(list)
    sales = [[t.traded, -t.quantity] for t in records.trades if t.quantity < 0 and not t.expired and not t.delisted]
    by_day = defaultdict(Decimal)
    for day, quantity in sales:
        by_day[day, quantity] += 1
    orders = defaultdict(Decimal)                # a sale can be split into executions
    for t in records.trades:
        if t.quantity < 0:
            orders[t.traded, t.symbol] += -t.quantity
    left = [[day, q] for (day, _), q in orders.items()]
    for r in rows:
        if r["kind"] != "shares" or r["type"] != "SELL":
            continue
        # an option contract stands for 100 shares in the file
        hit = next((x for x in left if abs((x[0] - r["day"]).days) <= 5 and any(_near(x[1] * k, r["shares"]) for k in (1, 100))), None)
        if hit:
            left.remove(hit)
        else:
            out[r["account"], "sales", r["currency"]].append(r["amount"])
    paid = [[d.paid, d.gross, d.tax, d.currency] for d in records.dividends if d.gross]
    for r in rows:
        if r["kind"] != "cash" or r["type"] != "DIVIDENDS":
            continue
        hit = next((x for x in paid if x[3] == r["currency"] and abs((x[0] - r["day"]).days) <= 10 and
                    any(_near(a, b) for a in (x[1], x[1] - x[2]) for b in (r["amount"], r["gross"]))), None)
        if hit:
            paid.remove(hit)
        else:
            out[r["account"], "dividends", r["currency"]].append(r["amount"])
    totals = defaultdict(Decimal)
    for i in records.income:
        totals[i.platform, i.currency] += i.amount
    for g in records.gains:
        totals[g.platform, g.currency] += g.gains - g.losses
    booked = defaultdict(list)
    for r in rows:
        if r["kind"] == "cash" and r["type"] == "INTEREST":
            booked[r["account"], r["currency"]].append(r["amount"])
    for (account, currency), amounts in booked.items():
        hit = next((k for k, v in totals.items() if k[1] == currency and _near(v, sum(amounts))), None)
        if hit:
            totals.pop(hit)
        else:
            out[account, "interest payments", currency] = amounts
    return [Question("cross-check", f"Portfolio Performance shows {len(v)} {what} in {account}, {sum(v)} {currency} in total, that the statements don't show. "
                     "Check if a statement is missing.", path.name) for (account, what, currency), v in sorted(out.items())]
