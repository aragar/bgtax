"""Reads tables by the names of their columns. What it can't be sure about is refused, with the file and the row.

A reader only says which columns there are, how the file writes amounts and dates, and what each kind of row means.
"""
import re
from collections import Counter
from datetime import datetime
from fnmatch import fnmatchcase
from itertools import zip_longest

from .pdf import UnreadableStatement, number

SWAP = str.maketrans(".,", ",.")
SIGNS = {"€": ("EUR",), "£": ("GBP",), "$": ("USD", "AUD", "CAD", "HKD", "NZD", "SGD")}
PENCE = {"GBX": "GBP", "GBp": "GBP"}
MONEY = re.compile(rf"(-?) ?([{''.join(SIGNS)}]|[A-Z]{{3}}|GBp|) ?(-?) ?([\d.,][\d., ]*(?:E-?\d+)?) ?([{''.join(SIGNS)}]|[A-Z]{{3}}|GBp|)")


def amount(text, decimal=""):
    """The number, if there is only one way to read it. decimal: "." or ",", if the reader knows which one the file uses."""
    found = {}
    for sign in decimal or ".,":
        try:
            found[number(text if sign == "." else text.translate(SWAP))] = sign
        except UnreadableStatement:
            pass
    if not found:
        raise UnreadableStatement(f"The amount {text!r} is not in a form the app can read")
    if len(found) > 1:
        raise UnreadableStatement(f"The amount {text!r} can be {' or '.join(f'{x:f}' for x in sorted(found))}")
    return found.popitem()[0]


def money(text, currency="", decimal=""):
    """(amount, currency). The currency is written next to the amount, or the reader knows it, for example from another column. If both, they have to agree."""
    if not (m := MONEY.fullmatch(" ".join(text.split()))) or m[1] and m[3] or m[2] and m[5]:
        raise UnreadableStatement(f"The amount {text!r} is not in a form the app can read")
    printed = m[2] or m[5]
    can = SIGNS.get(printed, (printed,) if printed else (currency,))
    if currency not in can if currency else len(can) > 1 or not can[0]:
        raise UnreadableStatement(f"The amount {text!r} is not in {currency}" if currency else f"The currency of the amount {text!r} is not clear")
    n, currency = amount((m[1] or m[3]) + m[4], decimal), currency or can[0]
    return (n / 100, PENCE[currency]) if currency in PENCE else (n, currency)


def day(text, form):
    """The date, only as the reader says that the file writes it, for example %d/%m/%Y."""
    try:
        return datetime.strptime(text, form).date()
    except ValueError:
        raise UnreadableStatement(f"{text!r} is not a date as this file should write it. If another program saved it, such as Excel, download it again") from None


class Row(dict):
    """{column: what it says}. If two columns have the same name, the first is row[name, 1] and the second row[name, 2]."""

    def __init__(self, names, cells, columns, source, n, decimal=""):
        """columns: all that the reader knows, also those that it doesn't use. "*" stands for any name, and "?" for one sign."""
        self.source, self.n, self.decimal = source, n, decimal
        names, seen = [x.strip() for x in names], Counter()
        for name, cell in zip_longest(names, map(str.strip, cells)):
            if cell is None:
                break                           # the row is shorter than the heading
            seen[name := name or ""] += 1
            self[(name, seen[name]) if names.count(name) > 1 else name] = cell
            if cell and not any(fnmatchcase(name, known.replace("[", "[[]")) for known in columns):
                raise self.wrong(f"the app doesn't know the column {name!r}, and it says {cell!r}. That could be a fee or a tax")

    def __missing__(self, column):
        raise self.wrong(f"the column {column!r} is there twice" if (column, 1) in self else f"the column {column!r} is missing. Download the statement again, in English")

    def get(self, column, default=""):
        return self[column] if column in self or (column, 1) in self else default

    def wrong(self, what):
        return UnreadableStatement(f"{self.source}, row {self.n}: {what}")

    def _read(self, how, column, *more):
        try:
            return how(self[column], *more)
        except UnreadableStatement as wrong:
            raise wrong if column not in self else self.wrong(f"{column}: {wrong}") from None

    def amount(self, column, decimal=None):
        return self._read(amount, column, self.decimal if decimal is None else decimal)

    def money(self, column, currency=""):
        return self._read(money, column, currency, self.decimal)

    def day(self, column, form):
        return self._read(day, column, form)


def rows(table, columns, source, decimal=""):
    """The rows of a table under its first line, which has the names of the columns. Empty ones are left out. They have the numbers that a spreadsheet shows, where a cell with a line break is still one row."""
    names, *rest = [*table] or [[]]
    return [Row(names, cells, columns, source, n, decimal) for n, cells in enumerate(rest, 2) if any(map(str.strip, cells))]


def of_kind(rows, column, wanted, others=()):
    """The rows of the kinds that the reader wants. others: the kinds that it leaves out on purpose. Any other one stops the reading."""
    if isinstance(wanted, str) or isinstance(others, str):
        raise TypeError("of_kind needs lists of kinds, because a text would be compared letter by letter")
    for x in rows:
        if x[column] not in (*wanted, *others):
            raise x.wrong(f"the app doesn't know the kind of row {x[column]!r}")
        if x[column] in wanted:
            yield x
