"""Foreign tax on dividends whose statement shows only what was left after it. Another file shows it, or you enter it. The app never works it out by itself."""
import re
from collections import defaultdict
from dataclasses import replace
from decimal import Decimal
from typing import NamedTuple

from .model import CENT, Question, cents
from .rates import MissingRate


def _sum(amounts):
    """[(amount, currency)] in words."""
    total = defaultdict(Decimal)
    for amount, currency in amounts:
        total[currency] += amount
    return " and ".join(f"{total[c]} {c}" for c in sorted(total))


class Asked(NamedTuple):
    """Dividends of one symbol whose foreign tax is not known."""
    symbol: str
    paid: str           # each of them in words. An answer counts only for exactly these
    example: str        # how an answer can look
    elsewhere: bool     # not from the USA, so the tax can be zero
    unclear: str        # why the file that has the tax doesn't help, if there is one
    first: object       # the first of these dividends, as the statement shows it


def _doubt(d, row, shown, rates):
    """Why the two are not about the same amount, or nothing. A bank has its own exchange rate, so 5% is close enough, and a cent can be rounding.
    If the amount before a small tax is that close too, the statement could show either. At a few cents a usual tax of 10% or more is as close, but that is only rounding."""
    if row.currency == d.currency:
        return "" if row.gross - row.tax == d.gross else f"{shown}, not {d.gross}."
    try:
        euro, other, whole, *cents = (rates.convert(abs(x), currency, d.paid, "EUR") for x, currency in ((d.gross, d.currency), (row.gross - row.tax, row.currency), (row.gross, row.currency), (CENT, d.currency), (CENT, row.currency)))
    except MissingRate:
        return f"{shown}, and there is no exchange rate to compare it with {d.gross} {d.currency}."
    if abs(euro - other) > euro / 20 + sum(cents):
        return f"{shown}, and that isn't {d.gross} {d.currency} at the rate of that day."
    if abs(euro - whole) <= euro / 20 and row.tax < row.gross / 10:
        return f"{shown}. Before the tax it was {row.gross} {row.currency}. Both are about {d.gross} {d.currency}, so the app can't tell if the account statement shows it before or after the tax."
    return ""


def matched(dividends, rows, rates):
    """The dividends, with the tax that a file shows for them, and what to ask. rows: what the file has, see model.Withheld.

    A dividend from a file that has a place for the tax itself has nothing to do with these rows.
    A dividend and a row belong together if they are about the same share on the same day, and nothing else is. If the row is in another
    currency, only the share of the tax in it counts. rates: only to see if both are about the same amount. A country that the file names counts for all dividends of the share.
    """
    same = lambda d, row: d.after_tax and not d.says_none and d.paid == row.paid and (d.symbol == row.symbol or bool(d.isin) and d.isin == row.isin)
    files, out = " and ".join(sorted({row.source for row in rows})), []
    other = {x: row.named for row in rows if row.named for x in (row.symbol, row.isin) if x}
    for d in dividends:
        if not d.after_tax or d.says_none or not rows:
            out.append(d)
            continue
        d = replace(d, named=other.get(d.isin or d.symbol, ""))
        its = [row for row in rows if same(d, row)]
        row = its[0] if its else None
        shown = f"{row.source} shows {row.gross - row.tax} {row.currency} after tax on {d.paid}" if row else ""
        if not row:
            why = f"{files} shows no dividend of {d.symbol} on {d.paid}."
        elif len(its) > 1 or sum(any(same(x, y) for y in its) for x in dividends) > 1:
            why = f"There is more than one dividend of {d.symbol} on {d.paid}, so the app can't tell which tax in {files} belongs to which."
        elif d.isin and row.isin and d.isin != row.isin:
            why = f"{row.source} gives {d.symbol} the ISIN {row.isin}, not {d.isin}."
        elif row.gross * d.gross <= 0 or row.tax / row.gross >= Decimal("0.5"):
            why = f"{row.source} shows {row.gross} {row.currency} before tax and {row.tax} of tax on {d.paid}. Check it."
        elif not row.tax:
            why = f"{row.source} shows no tax on {d.paid}. The app doesn't rely on that, because public examples of this file say so for US shares too. If the Revolut app shows none either, enter 0."
        else:
            why = _doubt(d, row, shown, rates)
        if not why:
            gross = cents(d.gross * row.gross / (row.gross - row.tax))
            out.append(replace(d, gross=gross, tax=gross - d.gross, after_tax=False, isin=d.isin or row.isin, payer=d.payer if d.isin else row.payer or d.payer))
        else:
            out.append(replace(d, unclear=why))
    alone = [row for row in rows if not any(same(d, row) for d in dividends)]
    listed = "; ".join(f"{row.gross - row.tax} {row.currency} from {row.symbol} on {row.paid}" for row in alone[:3]) + (f"; and {len(alone) - 3} more" if len(alone) > 3 else "")
    return out, [Question("dividend missing", f"No account statement of Revolut has a dividend for {listed}. So {'it is' if len(alone) == 1 else 'they are'} not in the draft. Check if a statement is missing.", files)] if alone else []


def left(dividends):
    """What was left after foreign tax, for each symbol: {(symbol, each dividend in words): [Dividend]}."""
    found = defaultdict(list)
    for d in sorted(dividends, key=lambda d: (d.paid, d.currency, d.gross)):
        if d.after_tax:
            found[d.symbol].append(d)
    return {(symbol, ", ".join(f"{d.gross} {d.currency} on {d.paid}" for d in rows)): rows for symbol, rows in sorted(found.items())}


def asked(dividends):
    example = lambda rows: f"10%, {'1.50' if len(rows) == 1 else '1.50 + 2.10' + ' + …' * (len(rows) > 2)} {rows[0].currency} or 0"
    return [Asked(symbol, paid, example(rows), rows[0].isin[:2] not in ("", "US"),
                  " ".join(dict.fromkeys(d.unclear for d in rows if d.unclear)), rows[0]) for (symbol, paid), rows in left(dividends).items()]


def before(symbol, rows, says):
    """The full dividends of one symbol. `says`: one rate or 0 for all of them, or the tax of each, such as 1.50 + 2.10 USD."""
    parts = [re.fullmatch(r"(\d+(?:\.\d+|,\d\d?)?) ?(%|[A-Z]{3})?", x.strip()) for x in str(says).split("+")]
    if all(parts) and len(parts) == 1 and (parts[0][2] == "%" or not Decimal(parts[0][1].replace(",", "."))):
        parts *= len(rows)
    if not all(parts) or len(parts) != len(rows):
        raise ValueError(f"Foreign tax of {symbol}: enter a rate, {'the amount' if len(rows) == 1 else f'an amount for each of the {len(rows)} dividends'}, or 0, such as {asked(rows)[0].example}")
    out, currency = [], parts[-1][2] if parts[-1][2] != "%" else None           # 1.50 + 2.10 USD are both dollars, but in 1.50 + 10% the first can be anything
    for d, part in zip(rows, parts, strict=True):
        number, unit = Decimal(part[1].replace(",", ".")), part[2] or currency
        if number and unit not in ("%", d.currency):
            raise ValueError(f"Foreign tax of {symbol}: " + (f"the dividend is in {d.currency}, not in {unit}" if unit else f"is {part[1]} an amount or a rate? Write {part[1]} {d.currency} or {part[1]}%"))
        if number and number >= (50 if unit == "%" else abs(d.gross)):
            raise ValueError(f"Foreign tax of {symbol}: {part[0]} is half of the dividend or more. Check it")
        gross = cents(d.gross / (1 - number / 100)) if unit == "%" and number else d.gross + number.copy_sign(d.gross)      # brokers pay in whole cents
        out.append(replace(d, gross=gross, tax=gross - d.gross, after_tax=False))
    return out


def told(symbol, rows, says):
    """What the app makes of an answer."""
    whole = before(symbol, rows, says)
    return _sum((d.gross, d.currency) for d in whole) + (f" before tax, with {_sum((d.tax, d.currency) for d in whole)} withheld" if any(d.tax for d in whole) else ", without foreign tax")


def entered(dividends, profile, review):
    """All dividends, with the tax that you entered in the profile or on the review screen."""
    whole, found = {}, left(dividends)
    if unknown := [s for s in profile if s not in {symbol for symbol, _ in found}]:
        known = [s for s in unknown if s in {d.symbol for d in dividends}]
        raise ValueError(f"foreign_tax, {', '.join(known)}: the statements on file already show this tax. Delete it from the profile" if known else
                         f"foreign_tax, {', '.join(unknown)}: no statement on file shows dividends of it after tax. Write the symbol as the statement does")
    for (symbol, paid), rows in found.items():
        if (says := review.get(f"{symbol}|{paid}", profile.get(symbol))) is not None:
            whole |= {id(d): new for d, new in zip(rows, before(symbol, rows, says), strict=True)}
    return [whole.get(id(d), d) for d in dividends]
