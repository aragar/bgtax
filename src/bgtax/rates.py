"""Official exchange rates. One row means: `units` of `base` equal `rate` of `quote`."""
import csv
from datetime import date, timedelta
from decimal import Decimal

LEV_PER_EURO = Decimal("1.95583")


class MissingRate(Exception):
    pass


class Rates:
    def __init__(self, rows=()):
        self.eur = {}
        for r in rows:
            units, rate = Decimal(r["units"]), Decimal(r["rate"])
            if r["base"] == "EUR":                      # published since 2026: euro to other currency
                cur, value = r["quote"], units / rate
            elif r["quote"] == "BGN":                   # published until 2025: other currency to lev
                cur, value = r["base"], rate / units / LEV_PER_EURO
            else:
                raise ValueError(f"Unsupported rate row: {r}")
            self.eur[cur, date.fromisoformat(r["date"])] = value

    @classmethod
    def load(cls, path):
        with open(path, encoding="utf-8-sig", newline="") as f:
            return cls(csv.DictReader(f))

    def convert(self, amount, currency, day, to):
        """No rate is published on days off, so the last one before them applies."""
        if currency == to:
            return amount
        if currency == "EUR":
            euro = amount
        elif currency == "BGN":
            euro = amount / LEV_PER_EURO
        else:
            for back in range(6):
                value = self.eur.get((currency, day - timedelta(days=back)))
                if value is not None:
                    euro = amount * value
                    break
            else:
                raise MissingRate(f"No BNB rate for {currency} on {day}")
        return euro * LEV_PER_EURO if to == "BGN" else euro
