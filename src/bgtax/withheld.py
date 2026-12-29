"""Foreign tax on dividends whose statement shows only what was left after it. You enter the tax, the app never works it out by itself."""
import re
from collections import defaultdict
from dataclasses import replace
from decimal import Decimal
from typing import NamedTuple

CENT = Decimal("0.01")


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


def left(dividends):
    """What was left after foreign tax, for each symbol: {(symbol, each dividend in words): [Dividend]}."""
    found = defaultdict(list)
    for d in sorted(dividends, key=lambda d: (d.paid, d.currency, d.gross)):
        if d.after_tax:
            found[d.symbol].append(d)
    return {(symbol, ", ".join(f"{d.gross} {d.currency} on {d.paid}" for d in rows)): rows for symbol, rows in sorted(found.items())}


def asked(dividends):
    example = lambda rows: f"10%, {'1.50' if len(rows) == 1 else '1.50 + 2.10' + ' + …' * (len(rows) > 2)} {rows[0].currency} or 0"
    return [Asked(symbol, paid, example(rows), rows[0].isin[:2] not in ("", "US")) for (symbol, paid), rows in left(dividends).items()]


def before(symbol, rows, says):
    """The full dividends of one symbol. `says`: one rate or 0 for all of them, or the tax of each, such as 1.50 + 2.10 USD."""
    parts = [re.fullmatch(r"(\d+(?:\.\d+|,\d\d?)?) ?(%|[A-Z]{3})?", x.strip()) for x in str(says).split("+")]
    if all(parts) and len(parts) == 1 and (parts[0][2] == "%" or not Decimal(parts[0][1].replace(",", "."))):
        parts *= len(rows)
    if not all(parts) or len(parts) != len(rows):
        raise ValueError(f"Foreign tax of {symbol}: enter a rate, {'the amount' if len(rows) == 1 else f'an amount for each of the {len(rows)} dividends'}, or 0, such as {asked(rows)[0].example}")
    out, currency = [], parts[-1][2] if parts[-1][2] != "%" else None           # 1.50 + 2.10 USD are both dollars, but in 1.50 + 10% the first can be anything
    for d, part in zip(rows, parts):
        number, unit = Decimal(part[1].replace(",", ".")), part[2] or currency
        if number and unit not in ("%", d.currency):
            raise ValueError(f"Foreign tax of {symbol}: " + (f"the dividend is in {d.currency}, not in {unit}" if unit else f"is {part[1]} an amount or a rate? Write {part[1]} {d.currency} or {part[1]}%"))
        if number and number >= (50 if unit == "%" else abs(d.gross)):
            raise ValueError(f"Foreign tax of {symbol}: {part[0]} is half of the dividend or more. Check it")
        gross = (d.gross / (1 - number / 100)).quantize(CENT) if unit == "%" and number else d.gross + number.copy_sign(d.gross)      # brokers pay in whole cents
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
        raise ValueError(f"foreign_tax, {', '.join(unknown)}: no statement on file shows dividends of it after tax. Write the symbol as the statement does")
    for (symbol, paid), rows in found.items():
        if (says := review.get(f"{symbol}|{paid}", profile.get(symbol))) is not None:
            whole |= {id(d): new for d, new in zip(rows, before(symbol, rows, says))}
    return [whole.get(id(d), d) for d in dividends]
