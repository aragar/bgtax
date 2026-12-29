"""Applies the rules of one tax year. Every line carries its decision and its source document."""
import csv
import tomllib
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from importlib.resources import files

from .model import Dividend, Question

ZERO = Decimal(0)
CENT = Decimal("0.01")
COUNTRY = {"US": "САЩ", "IE": "Ирландия", "LU": "Люксембург", "DE": "Германия", "FR": "Франция", "PL": "Полша",
           "NL": "Нидерландия", "SE": "Швеция", "JP": "Япония", "GB": "Великобритания", "CA": "Канада",
           "CH": "Швейцария", "AT": "Австрия", "ES": "Испания", "IT": "Италия", "BG": "България"}
EXEMPT_TYPES = {"COMMON", "ETF"}


def country_of(isin):
    return COUNTRY.get(isin[:2], "?")


def cents(x):
    return x.quantize(CENT, ROUND_HALF_UP)


def load_rules(year):
    path = files("bgtax") / "rules" / f"{year}.toml"
    if not path.is_file():
        raise ValueError(f"There are no rules for {year} yet")
    return tomllib.loads(path.read_text("utf-8"))


def _table(name):
    return list(csv.DictReader((files("bgtax") / "data" / name).read_text("utf-8").splitlines()))


@dataclass
class Sale:
    symbol: str
    day: object
    venue: str
    quantity: Decimal
    proceeds: Decimal
    cost: Decimal
    status: str          # taxable, exempt, doubtful or "not counted"
    decisions: list
    sources: list
    reason: str = ""
    amount: Decimal = ZERO      # in the original currency
    currency: str = ""
    kind: str = "stock"
    matches: list = field(default_factory=list)
    isin: str = ""

    @property
    def result(self):
        return self.proceeds - self.cost


@dataclass
class Return:
    year: int
    currency: str
    sales: list = field(default_factory=list)
    platform_gains: list = field(default_factory=list)
    income: list = field(default_factory=list)
    dividends: list = field(default_factory=list)
    liquidation_cost: dict = field(default_factory=dict)   # security -> purchase price set against liquidation shares
    fund_dividends: list = field(default_factory=list)
    holdings: list = field(default_factory=list)
    questions: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    settled: list = field(default_factory=list)      # (question, your note)
    totals: dict = field(default_factory=dict)
    if_exempt: dict = field(default_factory=dict)
    open_points: list = field(default_factory=list)


def venue_status(trade, answers):
    """Exempt only when the venue is proven. `answers` maps (isin, venue) to a segment you confirmed."""
    if trade.kind != "stock":
        return "taxable", "Options are not on the list of exempt instruments"
    mics = {m["mic"]: m for m in _table("mics.csv")}
    venue = next((v for v in _table("venues.csv") if v["platform"] == trade.platform and v["code"] == trade.venue), None)
    if venue is None:
        if not trade.isin or trade.currency != "USD":
            return "doubtful", f"Venue {trade.venue} is not known to the app" if trade.venue else "The statement doesn't show the market"
        return "taxable", f"{trade.venue or 'No venue'}: US dollar trade outside the EU venues the app knows"
    mic = answers.get((trade.isin, trade.venue))
    if mic and trade.sec_type in EXEMPT_TYPES:
        if mic not in mics:
            return "doubtful", f"Segment {mic} has not been checked in ESMA's register"
        return ("exempt" if mics[mic]["status"] == "regulated" else "taxable"), f"{mic}: {mics[mic]['name']}"
    if venue["status"] == "not_regulated":
        return "taxable", venue["note"]
    if trade.sec_type not in EXEMPT_TYPES:
        return "doubtful", f"The app has not confirmed that type {trade.sec_type or 'not printed'} can be exempt"
    return "doubtful", f"{venue['name']}: {venue['note']}"


class Engine:
    def __init__(self, rules, rates, venue_answers=None, employment=None, policy="cautious", choices=None):
        self.rules, self.rates = rules, rates
        if policy not in ("cautious", "alternative"):
            raise ValueError(f"Unknown policy {policy}. Use cautious or alternative")
        self.choices = {k: c[policy] for k, c in rules["choices"].items()}
        for k, v in (choices or {}).items():
            if v not in rules["choices"].get(k, {}).get("options", {}):
                raise ValueError(f"Unknown choice {k} = {v}")
            self.choices[k] = v
        self.answers = venue_answers or {}
        self.employment = employment or {}

    def money(self, amount, currency, day):
        return self.rates.convert(amount, currency, day, self.rules["currency"])

    def run(self, records):
        """The draft, and for each point the law leaves open, what the other choice would cost."""
        out = self._run(records)
        used, tax = dict(self.choices), lambda r: r.totals["tax"] + r.totals["dividend_tax_due"]
        for name, point in self.rules["choices"].items():
            for other in point["options"]:
                if other != used[name]:
                    self.choices = used | {name: other}
                    other_run = self._run(records)
                    if (other_run.totals, other_run.holdings) != (out.totals, out.holdings):
                        out.open_points.append(dict(name=name, chosen=used[name], other=other,
                                                    tax_change=tax(other_run) - tax(out)))
        self.choices = used
        return out

    def _run(self, records):
        out = Return(self.rules["year"], self.rules["currency"], questions=list(records.questions), notes=records.notes)
        stock = self._sales(records, out)
        self._holdings(records, stock, out)
        self._other(records, out)
        self._dividends(records, out)
        out.totals = self._totals(out, {"taxable", "doubtful"})
        if any(s.status == "doubtful" for s in out.sales):
            out.if_exempt = self._totals(out, {"taxable"})
        return out

    def _sales(self, records, out):
        names = {t.symbol: t.isin for t in records.trades if t.isin}
        names |= {h.symbol: h.isin for h in records.holdings if h.isin}
        key = lambda symbol: names.get(symbol, symbol)
        book = defaultdict(list)            # security -> [day, quantity left, cost per unit, currency, source]
        for lot in sorted(records.lots, key=lambda x: x.acquired):
            book[key(lot.symbol)].append([lot.acquired, lot.quantity, lot.cost / lot.quantity, lot.currency, lot.source])
        both = {(t.symbol, t.traded) for t in records.trades if t.quantity > 0} & \
               {(t.symbol, t.traded) for t in records.trades if t.quantity < 0}
        for symbol, day in sorted(both):
            out.questions.append(Question("same day", f"{symbol} was bought and sold on {day}. "
                                          "The app assumes the purchase came first. Check the order."))
        grouped, missing = {}, defaultdict(lambda: [ZERO, set()])
        pool = defaultdict(lambda: [ZERO, ZERO])     # security -> quantity and cost, for the average price
        day_of = (lambda t: t.traded) if self.choices["rate_date"] == "trade" else (lambda t: t.settled)
        for symbol, lots in book.items():
            for day, quantity, unit, currency, _ in lots:
                pool[symbol][0] += quantity
                pool[symbol][1] += self.money(quantity * unit, currency, day)
        # A liquidation share is taxed only above the purchase price, so that part of the price can't be used again later.
        pending = sorted((d for d in records.dividends if d.liquidating), key=lambda d: d.paid) \
            if self.choices["liquidating_payment"] == "liquidation" else []
        repaid, out.liquidation_cost = defaultdict(lambda: ZERO), {}

        def liquidate(until):
            while pending and (until is None or pending[0].paid <= until):
                d = pending.pop(0)
                k = d.isin or key(d.symbol)
                used = min(pool[k][1] - repaid[k], self.money(d.gross, d.currency, d.paid))
                repaid[k] += used
                out.liquidation_cost[k] = out.liquidation_cost.get(k, ZERO) + used

        splits = sorted(records.splits, key=lambda s: s.day)

        def split(until):
            """The shares held at a split change in number. What was paid for them doesn't, and neither do the purchase dates."""
            while splits and (until is None or splits[0].day < until):
                s = splits.pop(0)
                new = key(s.new[0])
                olds = list(dict.fromkeys(key(x) for x in (*s.old, *s.new)))
                held = [x for k in olds for x in book.pop(k, [])]
                # Purchases entered by hand can already be in new shares.
                ratio = s.new_for / s.old_for if sum((x[1] for x in held), ZERO) != s.before * s.new_for / s.old_for else 1
                book[new] = sorted(([d, q * ratio, unit / ratio, cur, source] for d, q, unit, cur, source in held), key=lambda x: x[0])
                quantity, cost = (sum((pool[k][i] for k in olds), ZERO) for i in (0, 1))
                whole = s.before * s.new_for / s.old_for
                if s.after != whole and quantity * ratio == whole:      # the fraction leaves with its part of the price
                    kept = s.after / whole
                    book[new] = [[d, round(q * kept, 8), unit, cur, source] for d, q, unit, cur, source in book[new]]
                    quantity, cost = quantity * kept, cost * kept
                back = sum((repaid[k] for k in olds), ZERO)
                for k in olds:
                    pool.pop(k, None), repaid.pop(k, None)
                pool[new], repaid[new] = [quantity * ratio, cost], back

        for t in sorted(records.trades, key=lambda t: (t.traded, t.quantity < 0, t.seq)):
            split(t.traded)
            liquidate(t.traded)
            lots, stock, day = book[key(t.symbol)], pool[key(t.symbol)], day_of(t)
            if t.quantity > 0:
                lots.append([day, t.quantity, -t.amount / t.quantity, t.currency, t.source])
                stock[0] += t.quantity
                stock[1] += self.money(-t.amount, t.currency, day)
                continue
            left, cost, sources, matches = -t.quantity, ZERO, {t.source}, []
            decisions = ["sale_date", "currency", "cost_rate", "commissions", "lots"]
            average = stock[1] / stock[0] if stock[0] else ZERO
            while left and lots:
                lot = lots[0]
                used = min(left, lot[1])
                paid = self.money(used * lot[2], lot[3], lot[0])
                matches.append(dict(day=lot[0], quantity=used, amount=used * lot[2], currency=lot[3], base=paid))
                cost += paid
                sources.add(lot[4])
                lot[1] -= used
                left -= used
                if not lot[1]:
                    lots.pop(0)
            covered = -t.quantity - left
            if self.choices["lots"] == "average" and covered:
                cost = average * covered
                matches = [dict(day=None, quantity=covered, amount=cost, currency=self.rules["currency"], base=cost)]
            stock[0] -= covered
            full, back = cost, min(cost, repaid[key(t.symbol)])
            if back:
                cost -= back
                repaid[key(t.symbol)] -= back
            stock[1] = stock[1] - full if stock[0] else ZERO
            if left:
                decisions.append("no_cost")
                missing[t.symbol][0] += left
                missing[t.symbol][1].add(t.source)
            status, reason = venue_status(t, self.answers)
            if t.settled.year != t.traded.year:
                out.questions.append(Question("year end", f"{t.symbol} was sold on {t.traded} and settled on {t.settled}. Decide which "
                                              "year it belongs to. The law only says the date of transfer.", t.source))
            if t.expired and self.choices["expired_option"] == "no_loss":
                status, reason = "not counted", "The option expired. That is neither a sale nor an exchange"
            if t.delisted:
                status, reason = ("not counted", "The shares were removed without a payment. That is neither a sale nor an exchange") \
                    if self.choices["delisted"] == "no_loss" else ("taxable", "Counted as a sale for nothing")
            decisions.append("delisted" if t.delisted else
                             {"taxable": "taxable_market", "not counted": "expired_option"}.get(status, "exempt_market"))
            sale = Sale(t.symbol, day, t.venue, -t.quantity, self.money(t.amount, t.currency, day), cost, status, decisions,
                        sorted(sources), reason, t.amount, t.currency, t.kind, matches, t.isin)
            k = (t.symbol, t.traded, t.venue, status)
            if k in grouped:
                g = grouped[k]
                g.quantity += sale.quantity
                g.proceeds += sale.proceeds
                g.cost += sale.cost
                g.amount += sale.amount
                g.matches += matches
                g.sources = sorted({*g.sources, *sale.sources})
                g.decisions = list(dict.fromkeys(g.decisions + decisions))
            else:
                grouped[k] = sale
        split(None)
        liquidate(None)
        out.sales = list(grouped.values())
        for symbol, (left, sources) in missing.items():
            out.questions.append(Question("missing purchase", f"No purchase document covers {left} of the {symbol} sold. "
                                          "Their cost is counted as zero until you add it.", ", ".join(sorted(sources))))
        for venue in sorted({(s.venue, s.reason) for s in out.sales if s.status == "doubtful"}):
            shares = ", ".join(sorted({f"{s.symbol} ({s.isin})" if s.isin else s.symbol for s in out.sales if (s.venue, s.reason) == venue}))
            known = any(v["code"] == venue[0] and v["status"] == "mixed" for v in _table("venues.csv"))
            how = (" Search the ISIN in ESMA's instrument register (registers.esma.europa.eu, FIRDS). If it lists only one of these "
                   "segments, choose that one (market_segments in profile.toml).") if known else ""
            out.questions.append(Question("market", f"{shares}: sold on {venue[0] or 'an unknown venue'}. {venue[1]}. "
                                          f"Counted as taxable until the market segment is confirmed.{how}"))
        return book

    def _holdings(self, records, book, out):
        for h in records.holdings:
            lots = book.get(h.isin) or book.get(h.symbol) or []
            if sum((x[1] for x in lots), ZERO) != h.quantity:
                out.questions.append(Question("holding", f"The purchases on file for {h.symbol} do not add up to the "
                                              f"{h.quantity} owned on 31 December. Add the missing purchases.", h.source))
            country = COUNTRY.get(h.isin[:2] or h.country)
            if not country:
                out.questions.append(Question("country", f"The country of registration of {h.symbol} is not clear.", h.source))
            merged = {}
            for day, quantity, unit, currency, _ in lots:
                m = merged.setdefault((day, currency), [ZERO, ZERO])
                m[0] += quantity
                m[1] += quantity * unit
            for (day, currency), (quantity, cost) in merged.items():
                out.holdings.append(dict(symbol=h.symbol, name=h.name, country=country or "?", quantity=quantity, acquired=day,
                                         cost=cents(cost), currency=currency,
                                         cost_base=cents(self.money(cost, currency, day)),
                                         decision="holdings", fund=h.fund, source=h.source))

    def _other(self, records, out):
        from datetime import date
        end = date(self.rules["year"], 12, 31)
        for i in records.income:
            if not i.amount:
                continue
            code, decision = i.code, {"603": "interest", "606": "other_income"}.get(i.code)
            if code == "late_fee":
                code, decision = self.choices["late_fees"], "late_fees"
            elif code == "accrued":
                if self.choices["accrued_interest"] == "exclude":
                    continue
                code, decision = "603", "accrued_interest"
            elif code == "fund":
                if self.choices["fund_income"] == "8141":
                    out.fund_dividends.append(Dividend(i.platform, i.isin, i.platform, i.on or end, i.amount, ZERO, i.currency, i.source))
                    continue
                code, decision = "603", "fund_income"
            if i.on is None and i.currency not in ("EUR", "BGN"):
                out.questions.append(Question("rate", f"{i.platform}: income in {i.currency} has no date, so the "
                                              "rate of 31 December is used.", i.source))
            out.income.append(dict(platform=i.platform, code=code, original=i.amount, currency=i.currency,
                                   amount=self.money(i.amount, i.currency, i.on or end),
                                   decision=decision, source=i.source))
        for g in records.gains:
            if self.choices["p2p_gains"] == "606":
                if g.gains:
                    out.income.append(dict(platform=f"{g.platform}, sales of loans", code="606", original=g.gains, currency=g.currency,
                                           amount=self.money(g.gains, g.currency, end), decision="p2p_gains", source=g.source))
                continue
            out.platform_gains.append(dict(platform=g.platform, currency=g.currency, net=g.gains - g.losses, gains=self.money(g.gains, g.currency, end),
                                           losses=self.money(g.losses, g.currency, end),
                                           decision="p2p_gains", source=g.source))

    def _dividends(self, records, out):
        rate, rows = Decimal(self.rules["dividend_tax_rate"]), {}
        for d in [*records.dividends, *out.fund_dividends]:
            share = d.liquidating and self.choices["liquidating_payment"] == "liquidation"
            row = rows.setdefault((d.isin or d.symbol, share), dict(payer=d.payer, country=COUNTRY.get(d.isin[:2], "?"),
                                  code="8142" if share else "8141", cost=ZERO, gross=ZERO, foreign_tax=ZERO, decision=["dividend", "dividend_credit", "dividend_method"], source=d.source))
            row["gross"] += self.money(d.gross, d.currency, d.paid)
            row["foreign_tax"] += self.money(d.tax, d.currency, d.paid)
            if d.liquidating and "liquidating_payment" not in row["decision"]:
                row["decision"].append("liquidating_payment")
        for (security, share), row in rows.items():
            if share:
                row["cost"] = cents(out.liquidation_cost.get(security, ZERO))
            row["gross"], row["foreign_tax"] = cents(row["gross"]), cents(row["foreign_tax"])
            due = cents(max(row["gross"] - row["cost"], ZERO) * rate)
            row["method"] = "1" if row["foreign_tax"] else "3"
            row["allowed_credit"] = due if row["foreign_tax"] else ZERO
            row["credit"] = min(due, row["foreign_tax"])
            row["due"] = due - row["credit"]
            out.dividends.append(row)

    def _totals(self, out, statuses):
        r = self.rules
        sales = [s for s in out.sales if s.status in statuses]
        gains = cents(sum((s.result for s in sales if s.result > 0), ZERO) + sum((g["gains"] for g in out.platform_gains), ZERO))
        losses = cents(-sum((s.result for s in sales if s.result < 0), ZERO) + sum((g["losses"] for g in out.platform_gains), ZERO))
        net = max(gains - losses, ZERO)
        # Platforms that report only yearly gains and losses enter them as sale price and purchase price.
        t = dict(sale_price=cents(sum((s.proceeds for s in sales), ZERO) + sum((g["gains"] for g in out.platform_gains), ZERO)),
                 cost=cents(sum((s.cost for s in sales), ZERO) + sum((g["losses"] for g in out.platform_gains), ZERO)),
                 gains=gains, losses=losses, taxable_sales=net - cents(net * Decimal(r["sale_cost_rate"])))
        for code in ("603", "606"):
            t[code] = cents(sum((i["amount"] for i in out.income if i["code"] == code), ZERO))
        t["employment"] = Decimal(str(self.employment.get("taxable", 0)))
        t["base"] = t["employment"] + t["taxable_sales"] + t["603"] + t["606"]
        t["tax"] = cents(t["base"] * Decimal(r["income_tax_rate"]))
        t["withheld"] = Decimal(str(self.employment.get("tax_withheld", 0)))
        t["left_to_pay"] = t["tax"] - t["withheld"]
        t["discount"] = min(cents(max(t["left_to_pay"], ZERO) * Decimal(r["discount_rate"])), Decimal(r["discount_cap"]))
        t["due"] = (t["left_to_pay"] - t["discount"]).quantize(Decimal(1), ROUND_DOWN)
        t["dividend_tax_due"] = sum((d["due"] for d in out.dividends), ZERO)
        return t
