"""Official exchange rates. One row means: `units` of `base` equal `rate` of `quote`."""
import csv
from datetime import date, timedelta
from decimal import Decimal
from importlib.resources import files

LEV_PER_EURO = Decimal("1.95583")
UNITS = {"USD": 1, "GBP": 1, "CHF": 1, "CAD": 1, "AUD": 1, "CZK": 100, "JPY": 100, "HUF": 1000}     # what the BNB's price in leva was for. The others: 10


class MissingRate(Exception):
    pass


class Rates:
    def __init__(self, rows=()):
        self.eur, self.until, self.preliminary = {}, None, False         # preliminary: a day that has no rate yet takes the newest one
        self.known = None                           # for a file of your own: the rates in the app, which show if the BNB published one on a day that the file leaves out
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

    @classmethod
    def official(cls):
        """The rates that come with the app: ECB reference rates, which the BNB publishes unchanged since 2026.
        Until 2025 it published the price of 1, 10, 100 or 1000 units in leva, with five decimals, worked out from them.
        A row is empty when the BNB published nothing new, mostly on Bulgarian holidays. The rate before it applies then."""
        self = cls()
        with (files("bgtax") / "data" / "rates.csv").open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                day = date.fromisoformat(r.pop("date"))
                for cur, per_euro in r.items():
                    if per_euro:
                        self.until = day            # not an empty row at the end: a rate may still come out for it
                        value = 1 / Decimal(per_euro)
                        if day.year < 2026:
                            units = 100 if cur == "TRY" and day >= date(2022, 12, 2) else UNITS.get(cur, 10)
                            value = round(LEV_PER_EURO * units * value, 5) / LEV_PER_EURO / units
                        self.eur[cur, day] = value
        return self

    def convert(self, amount, currency, day, to):
        """No rate is published on days off, so the last one before them applies."""
        if currency == to:
            return amount
        if self.preliminary and self.until and day > self.until:
            day = self.until
        if currency == "EUR":
            euro = amount
        elif currency == "BGN":
            euro = amount / LEV_PER_EURO
        elif self.until and day > self.until:
            raise MissingRate(f"The exchange rates in the app end on {self.until}, and {day} is needed. Update the app, or add your own rates")
        else:
            for back in range(6):           # the BNB never paused longer: test_no_day_is_missing_in_the_table
                last = day - timedelta(days=back)
                value = self.eur.get((currency, last))
                if value is not None:
                    euro = amount * value
                    break
                if self.known and last.weekday() < 5:
                    self._left_out(currency, last)
            else:
                raise MissingRate(f"No BNB rate for {currency} on {day}")
        return euro * LEV_PER_EURO if to == "BGN" else euro

    def _left_out(self, currency, day):
        """Your own file has no rate for this weekday. That's right only if the BNB published none."""
        if self.preliminary and day > max((d for c, d in self.eur if c == currency), default=day):
            return
        known, what = self.known.eur, f"Your file with exchange rates has none for {currency} on {day}"
        if (currency, day) in known:
            raise MissingRate(f"{what}, but the BNB published one. Add it")
        if ("USD", day) in known or not min(d for _, d in known) <= day <= self.known.until:          # not in the app's table: this currency, or this time
            raise MissingRate(f"{what}, and the app doesn't know if the BNB published one. Add a row for that day. If nothing was published, give it the rate of the day before")
