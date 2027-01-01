"""Reads a year folder and writes a draft return. Input files are never changed.

The folder holds the statements and a profile.toml that says what each file is.
See docs/usage.md for an example.
"""
import argparse
import csv
import json
import re
import sys
import tomllib
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from . import bonds, compare, copies, example, filed, guide, history, phone, readback, report, salary, screen, withheld, workbooks
from .engine import COUNTRY, FREE, Engine, asks_market, load_rules, named_markets, place_id
from .model import APPENDIX_6, OPEN_INCOME, Income, Lot, Question, Records
from .rates import MissingRate, Rates
from .readers import amundi, certificate, etoro, ibkr, ibkr_csv, loans, mintos_csv, p2p, revolut, revolut_crypto, revolut_excel, trading212
from .readers.pdf import UnreadableStatement, text_of

READERS = {"ibkr-trades": ibkr.trades, "ibkr-activity": ibkr.activity, "ibkr-csv": ibkr_csv.statement, "iuvo": p2p.iuvo, "mintos": p2p.mintos, "mintos-csv": mintos_csv.statement,
           "bondora": p2p.bondora, "robocash": p2p.robocash, "lendermarket": loans.lendermarket,
           "peerberry": loans.peerberry, "crowdestor": loans.crowdestor, "debitum": loans.debitum, "revolut-flexible-cash": p2p.revolut_flexible_cash,
           "revolut-securities": revolut.statement, "revolut-excel": revolut_excel.statement, "revolut-crypto": revolut_crypto.statement, "revolut-profit-loss": revolut.profit_and_loss, "trading212": trading212.history, "etoro": etoro.statement, "amundi": amundi.transactions, "certificate": certificate.certificate, filed.TYPE: filed.read}


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


EARLY = {"ibkr-trades", "ibkr-activity", "iuvo", "bondora", "robocash", "lendermarket", "peerberry", "crowdestor", "debitum", "revolut-flexible-cash", "revolut-securities", "etoro"}     # refused if they end before the year does, unless the person says `partial = true`
SHARES = {"ibkr-trades": "Interactive Brokers", "ibkr-activity": "", "ibkr-csv": "Interactive Brokers", "revolut-securities": "", "revolut-excel": revolut.PLATFORM, "trading212": trading212.PLATFORM, "etoro": "", "amundi": ""}     # what can say which shares you own, and whose trades it covers
BROKERS = {"ibkr-trades": ibkr.PLATFORM, "ibkr-activity": ibkr.PLATFORM, "ibkr-csv": ibkr.PLATFORM, "revolut-securities": revolut.PLATFORM, "revolut-excel": revolut.PLATFORM, "trading212": trading212.PLATFORM, "etoro": etoro.PLATFORM}
TYPED = {**{p.casefold(): p for p in BROKERS.values()}, "ibkr": ibkr.PLATFORM, "revolut securities": revolut.PLATFORM, "trading212": trading212.PLATFORM}          # how people can write them


def now():
    """The time in Bulgaria when a year ends: in winter it is two hours ahead of UTC."""
    return datetime.now(timezone(timedelta(hours=2)))


def running(year):
    """If the year isn't over yet, so that its draft can only be preliminary."""
    return now().year <= year


def held_on(days):
    """The day that the list of shares is about, from the last day of each statement that can show shares."""
    return readback.long(now().date()) if not days else readback.long(max(days)) if len(set(days)) == 1 else "the last day of each statement"


def text_for(path, kind, pictures):
    """The text of a statement, the way the reader of this type needs it."""
    return text_of(path, pictures, recognise=kind == "amundi", rows=ibkr.cash_rows if kind == "ibkr-activity" else None)


def read(doc, path, year, source, text_for=text_for, mark=""):
    """What one document shows, its text, and if some of its pages are pictures."""
    if doc["type"] not in READERS:
        raise ValueError(f"Unknown document type {doc['type']}. Known types: {', '.join(READERS)}")
    partial = doc.get("partial", False)
    if type(partial) is not bool or partial and doc["type"] not in (*EARLY, "ibkr-csv"):
        raise ValueError(f"{source}: partial has to be true or false" if type(partial) is not bool else f"{source}: partial is not for the type {doc['type']}. It is for {', '.join(sorted(EARLY))}")
    pictures = []
    text = text_for(path, doc["type"], pictures)
    if example.NOTE in text and mark != "example":
        raise UnreadableStatement(f"{source} is from the app's example. It is not a real statement")
    if text:
        found = READERS[doc["type"]](text, year, source, **({"partial": True} if partial and doc["type"] in EARLY else {}))
        if partial and not readback.period(doc["type"], text):
            raise UnreadableStatement(f"{source}: its last day could not be read, so it can't count as a part of {year}")
    elif doc["type"] == "amundi":
        found = Records()            # the purchases can be typed in, see the question below
    else:
        raise UnreadableStatement(f"{path.name} has no readable text. It is a picture.")
    if lacks := next((x for its in vars(found).values() if isinstance(its, list) for x in its if not getattr(x, "currency", True)), None):
        day = next((day for k in ("traded", "paid", "on", "acquired") if (day := getattr(lacks, k, None))), "")
        raise UnreadableStatement(f"{source}: the app can't find the currency of {getattr(lacks, 'symbol', '') or lacks.platform}" + f" on {day}" * bool(day))
    if pictures:
        how = (f' Install the "pictures" part of the app to read it, or enter its purchases under '
               f'opening_purchases with the symbol "{amundi.SYMBOL}" and the name of the plan after it.') if doc["type"] == "amundi" else ""
        found.questions.append(Question("picture", f"Not read, because it is a picture: page {', '.join(map(str, pictures))}.{how}", source))
    broker = BROKERS.get(doc["type"], "")
    found.dividends, found.holdings = ([replace(x, platform=broker) for x in rows] for rows in (found.dividends, found.holdings))
    if platform := SHARES.get(doc["type"]):
        found.covered.append((platform, year))
    found.accounts[source], found.types[source] = copies.account(doc["type"], text), doc["type"]
    return found, text, pictures


def purchases(path, year):
    """(purchases you entered, those to count in any case, what the app saved with an earlier return)."""
    if any(path.stem.endswith(f" {mark}") for mark in report.MARKS):
        raise ValueError(f"{path.name} belongs to a draft that can't be filed, so it can't be used for another year")
    found = rows(path)
    if found and (lacks := [k for k in ("symbol", "acquired", "quantity", "cost", "currency") if k not in found[0]]):
        raise ValueError(f"{path.name} has no column {', '.join(lacks)}")
    found = [r for r in found if Decimal(r["quantity"]) or Decimal(r["cost"])]          # an older version of the app saved a line of zeros for a purchase that a split had used up
    if empty := next((r for r in found if not Decimal(r["quantity"])), None):
        raise ValueError(f"{path.name}: the purchase of {empty['symbol']} on {empty['acquired']} has 0 shares. Enter how many you bought, or delete the line")

    def lot(r):
        symbol, isin, platform = r["symbol"], r.get("isin") or "", r.get("platform") or ""
        for p in BROKERS.values():                    # the names in securities.py can stand instead of the ticker
            if symbol.endswith(f" at {p}"):
                symbol, platform = symbol.removesuffix(f" at {p}"), p
        if re.fullmatch(ibkr.ISIN, symbol):
            isin = isin or symbol
        if "deductible" in r and "platform" not in r and not isin and not amundi.ours(symbol):
            platform = "an unknown platform"          # an older version of the app saved it without saying where the share was
        broker = (r.get("broker") or ("" if "deductible" in r else platform)).replace(";", " ").strip()          # the app's file says in `platform` where the share is known, which can be more than one place
        broker = TYPED.get(broker.casefold(), broker)
        now_at = [re.fullmatch(r"(.+) (\d+(?:\.\d+)?)", x.strip()) for x in (r.get("now_at") or "").split(";") if x.strip()]
        if None in now_at:
            raise ValueError(f"{path.name}: the column now_at of {symbol} should look like Revolut 5; Interactive Brokers 3")
        return Lot(symbol, date.fromisoformat(r["acquired"]), Decimal(r["quantity"]), Decimal(r["cost"]), r["currency"], r.get("source") or path.name,
                   Decimal(r["deductible"]) if r.get("deductible") else None, r.get("deductible_currency") or r["currency"], isin, platform, broker=broker, interest=Decimal(r.get("interest") or 0), deductible_interest=Decimal(r.get("deductible_interest") or 0), now_at=tuple((TYPED.get(x[1].casefold(), x[1] * (x[1] != "?")), Decimal(x[2])) for x in now_at))

    if found and "deductible" in found[0]:        # the app saved it. A purchase added there by hand can leave that column empty
        named = history.LIST.fullmatch(path.name)
        start = int(named[1]) if named else year
        if start > year:
            raise ValueError(f"{path.name} says what you owned when {start} began, so it can't be used for {year}")
        lots, whole = [lot(r) for r in found], defaultdict(list)
        for x in lots:
            whole[x.symbol, x.isin].append(x)
        # Each line says where all shares of the security are. After you changed a line, that can be wrong.
        clear = {k for k, its in whole.items() if len({x.now_at for x in its}) == 1 and abs(sum(q for _, q in its[0].now_at) - sum(x.quantity for x in its)) < history.CLOSE}
        return [], [], (start, path.name, [x if (x.symbol, x.isin) in clear else replace(x, now_at=()) for x in lots])
    separate = [(r.get("separate") or "").strip().lower() in ("yes", "y", "true", "1") for r in found]
    return [lot(r) for r, s in zip(found, separate, strict=True) if not s], [lot(r) for r, s in zip(found, separate, strict=True) if s], None


def identified(records, isins):
    """ISINs from the profile, where a statement doesn't print them."""
    for items in (records.trades, records.earlier, records.dividends):
        items[:] = [replace(x, isin=isins[x.symbol]) if not x.isin and x.symbol in isins else x for x in items]


def before(base, folder, profile, seen=(), text_for=text_for):
    """What the profile says about earlier years: (documents read, files with purchases you entered, lists the app saved, files with rates)."""
    year, isins = profile["year"], profile.get("isins", {})
    parts, entered, lists, rates = [], [], [], []

    def add(doc, path, its_year, source):
        if its_year >= year:
            raise ValueError(f"{source} is listed as an earlier document, but its year {its_year} is not before {year}")
        if doc["type"] == filed.TYPE and its_year != year - 1:
            raise ValueError(f"{source} is a filed return for {its_year}. Only the one for {year - 1} says what you owned when {year} began")
        if doc["type"] not in (*SHARES, filed.TYPE):
            raise ValueError(f"{source}: only documents that show purchases of shares are used from earlier years. Known types: {', '.join(SHARES)}")
        found, text, _ = read(doc, path, its_year, source, text_for)
        if doc["type"] in (*EARLY, "ibkr-csv") and (short := readback.missing(doc["type"], text, its_year)):         # what was owned when it ended says nothing about the next year
            raise UnreadableStatement(f"{source}: {short} Download one that covers the whole year.")
        parts.append(found)

    for name in profile.get("earlier", []):
        place = (base / name).resolve()
        if place in seen:
            continue
        saved = [(int(m[1]), p) for p in (place.iterdir() if place.is_dir() else []) if (m := history.LIST.fullmatch(p.name)) and int(m[1]) <= year]
        if saved:
            start, path = max(saved)
            rows, separate, listed = purchases(path, year)
            if rows or separate:            # only purchases that you entered yourself
                entered.append((path.name, rows, separate))
            else:
                lists.append(listed or (start, path.name, []))
        elif (place / "profile.toml").is_file():
            its = tomllib.loads((place / "profile.toml").read_text("utf-8"))
            if its["year"] >= year:
                raise ValueError(f"{name} is listed as an earlier year, but its year {its['year']} is not before {year}")
            older = before(place, place, its, (*seen, base.resolve(), place))
            if any(p.filed for p in older[0]):
                raise ValueError(f"{name} uses a filed return of an even earlier year. Name the folder that the app saved for {its['year']} instead, with the file Покупки за {its['year'] + 1}.csv")
            for mine, more in zip((parts, entered, lists, rates), older, strict=True):
                mine += more
            for doc in its.get("documents", []):
                if doc["type"] in SHARES:
                    add(doc, place / doc["file"], its["year"], f"{name}/{doc['file']}")
                    identified(parts[-1], its.get("isins", {}))
            parts.append(amundi.payouts(its.get("payouts", []), its["year"], f"Payouts in {name}/profile.toml"))
        else:
            raise ValueError(f"{name} is not a folder of an earlier year. It needs the file Покупки за <year>.csv that the app saved, or the profile.toml of that year")
    for doc in profile.get("earlier_documents", []):
        add(doc, folder / doc["file"], doc["year"], doc["file"])
    if name := profile.get("opening_purchases"):
        path = base / name
        rows, separate, saved = purchases(path, year)
        if saved:
            lists.append(saved)
        else:
            entered.append((path.name, rows, separate))
    for p in parts:
        identified(p, isins)
    if "rates" in profile:
        rates.append(base / profile["rates"])
    return parts, entered, lists, rates


def load(folder, profile_path):
    return open_case(folder, tomllib.loads(profile_path.read_text("utf-8")), profile_path.parent)


def _in_a_whole_csv(name, records):
    """If a trade report ends early, but a CSV has the whole year of the same account. `copies.markets` checked that both have the same trades, so nothing was traded later.
    A PDF statement of another account has no trades of its own, so a report without a number can be the only one that shows them."""
    kinds = records.types
    return kinds[name] == "ibkr-trades" and (records.accounts[name] or "ibkr-activity" not in kinds.values()) and any(kind == "ibkr-csv" and file not in records.ends and not copies.apart(records.accounts[name], records.accounts[file]) for file, kind in kinds.items())


def open_case(folder, profile, base, text_for=text_for, mark=""):
    """Everything that is read from files, once. `Case.draft` can then be repeated quickly."""
    rules, files, documents, ends, short = load_rules(profile["year"]), [], [], [], {}
    mark = mark or ("preliminary" if running(profile["year"]) else "")
    for doc in profile.get("documents", []):
        path, label = folder / doc["file"], None
        if doc["type"] == filed.TYPE:
            raise ValueError(f"{doc['file']} is a filed return. Name last year's under earlier_documents")
        found, text, pictures = read(doc, path, profile["year"], doc["file"], text_for, mark)
        if doc["type"] == "amundi":
            years = {x.acquired.year for x in found.lots}
            label = f"_{profile['year']}" if found.plans and not years else f".1_{years.pop()}_transaction" if len(years) == 1 and not pictures else ".1" if text else None
        elif found.income:
            label = found.income[0].currency
        documents.append((doc["type"], path, label))
        files.append((doc["type"], doc["file"], text, found))
        days = readback.period(doc["type"], text)
        if gone := readback.missing(doc["type"], text, profile["year"]):
            found.ends[doc["file"]], short[doc["file"]] = days[1], gone
        if doc["type"] in SHARES and days and (found.holdings or mark):
            ends.append(days[1])
    parts, entered, lists, rate_files = before(base, folder, profile, text_for=text_for)
    asks = copies.pdf_first([*((kind, name, found) for kind, name, _, found in files), *((kind, name, p) for p in parts for name, kind in p.types.items())])
    records = copies.once(files, profile["year"]).add(Records(questions=asks)).add(amundi.payouts(profile.get("payouts", []), profile["year"], "Payouts that you entered"))
    late = {name: day for name, day in records.ends.items() if records.types[name] in SHARES and not _in_a_whole_csv(name, records)}
    until = None if mark else min(late.values(), default=None)
    for name in records.ends if not mark else ():
        shares = " The draft doesn't know what you bought or sold after that day, so its list of shares isn't the one of 31 December, and the file with your purchases for the next year can be wrong too." * (name in late)
        records.questions.append(Question("missing days", f"{short[name]} Download one that covers the whole year.{shares}", name, lacks=f"What you bought or sold after {late[name]:%d.%m.%Y}, the last day of {name}. Correct Part I by hand." if name in late else ""))
    employment, less, asks = salary.together(records.salaries, profile, rules["currency"])
    records.questions += asks
    profile = profile | {"employment": employment, "reliefs": less}
    saved, other = base / "review.json", base / "review preliminary.json"
    if mark == "preliminary":
        saved, other = other, saved
    case = Case(profile, rules, records, Rates() if "rates" in profile else Rates.official(), documents, saved,
                mark=mark, held=held_on(ends) if mark == "preliminary" or until and ends and min(ends) < date(profile["year"], 12, 31) else report.YEAR_END, until=until)
    case.rates.preliminary = mark == "preliminary"
    case.rates.known = Rates.official() if "rates" in profile else None
    if case.saved.exists():
        case.review |= json.loads(case.saved.read_text("utf-8"))
    elif other.exists():             # a question settled before the year was over, or the other way round, is asked again
        case.review |= json.loads(other.read_text("utf-8")) | {"settled": {}}
    identified(records, profile.get("isins", {}))
    for year in {y for p in parts for _, y in p.covered}:
        copies.markets([(kind, name, p, p.accounts[name]) for p in parts if year in {y for _, y in p.covered} for name, kind in p.types.items()])
    bonds.with_prices([records])
    bonds.with_prices(parts)
    for path in rate_files:
        case.rates.eur |= Rates.load(path).eur
    records.dividends, asks = withheld.matched(records.dividends, records.withheld, case.rates)
    records.questions += asks
    listed, typed = max(reversed(lists), key=lambda x: x[0], default=None), []          # the newest list, yours before one from a folder
    entered, listed = amundi.together([records, *parts], entered, listed)
    lines = [x for p in parts for x in p.filed]
    if len(sources := sorted({x.source for x in lines} | ({listed[1]} if lines and listed and profile.get("filed_lines") else set()))) > 1:
        raise ValueError(f"{' and '.join(sources)} each say what you owned when {profile['year']} began. Keep only one")
    if lines and listed and listed[0] < profile["year"]:
        raise ValueError(f"{lines[0].source} says what you owned when {profile['year']} began, and {listed[1]} what you owned when {listed[0]} began. Keep only the return, or only the list with your statements since then")
    amundi.complete([records, *parts])
    for q in (q for p in parts for q in p.questions if q.topic == etoro.UNPROVEN):
        if all(q.text != x.text for x in records.questions):
            records.questions.append(q)
    records.questions += amundi.differing([records, *parts], listed[0] if listed and any(amundi.ours(x.symbol) for x in listed[2]) else 0)
    for m in profile.get("manual_income", []):
        if str(m["code"]) not in (*APPENDIX_6, *OPEN_INCOME):
            raise ValueError(f"manual_income, {m['platform']}: the app knows only the codes {', '.join(APPENDIX_6)}")
        if not 0 <= Decimal(str(m.get("tax", 0))) <= max(Decimal(str(m["amount"])), 0):
            raise ValueError(f"manual_income, {m['platform']}: tax must be between 0 and the amount")
        try:
            day = date.fromisoformat(str(m["date"])) if "date" in m else None
        except ValueError:
            raise ValueError(f"manual_income, {m['platform']}: {m['date']} isn't a day such as {profile['year']}-05-04") from None
        typed.append(Income(m["platform"], str(m["code"]), Decimal(str(m["amount"])), m["currency"], m["source"], day,
                                     tax=Decimal(str(m.get("tax", 0))), taxed=Decimal(str(m["amount"])) if m.get("tax") else Decimal(0), country=m.get("country", "").upper()))

    if profile.get("filed_lines") and not lines:
        raise ValueError(f'filed_lines is about the lines of a filed return, but there is none under earlier_documents, with type = "{filed.TYPE}"')

    def built(returned=None):
        def merge(paid, day=date(profile["year"], 12, 31)):
            own = records.copy().add(Records(trades=[t for t in paid if t.traded.year == profile["year"]]))
            older, typed_in = [*parts, Records(earlier=[t for t in paid if t.traded.year < profile["year"]])], entered
            if returned and day.year >= profile["year"] - 1:             # neither it nor a saved list says anything about the time before it
                own, *older = (returned.cut(p) for p in [own, *older])
                typed_in = [*((name, *(returned.cut(Records(lots=rows)).lots for rows in both)) for name, *both in entered), (lines[0].source, [], returned.rows)]
            return history.merge(own, older, typed_in, listed if listed and listed[0] <= day.year else None, profile["year"], case.engine, case.answers)

        went = amundi.gone(merge, records.plans)
        found = merge(went)
        amundi.finish(found, profile["year"], went, bool(listed and listed[0] == profile["year"]) or any(day.year == profile["year"] - 1 for day, *_ in records.plans),
                      amundi.before([records, *parts], entered, listed, profile["year"]))
        return found, went

    def join():
        found, went = built()
        if lines:
            case.filed = filed.Return(found, [records, *parts, Records(earlier=went)], lines, profile.get("filed_lines", {}), case.review["filed"], case.engine, profile["year"], only_compare=bool(listed))
            if case.filed.rows:
                found, _ = built(case.filed)
            found.questions += case.filed.questions
        case.records = found
        found.questions = [q for q in found.questions if q.topic != "isin" or any(not x.isin for x in [*found.trades, *found.dividends] if x.source == q.source)]
        found.questions += copies.entered(typed, found, case.engine.choices)
        found.income += typed
        for name in profile.get("compare", []):
            found.questions += compare.differences(base / name, found, profile["year"])
        found.questions += case.more

    case.join = join
    join()
    case.completed(), case.countries  # stops here if the profile has a foreign tax, a market or a country that can't be right
    return case


@dataclass
class Case:
    """One person's year: what was read, and what was decided on the review screen (kept in review.json)."""
    profile: dict
    rules: dict
    records: Records
    rates: Rates
    documents: list
    saved: Path
    review: dict = field(default_factory=lambda: {"choices": {}, "segments": {}, "foreign_tax": {}, "shares": {}, "filed": {}, "free": {}, "register": {}, "sold_on": {}, "not_companies": [], "countries": {}, "settled": {}})
    mark: str = ""               # one of report.MARKS
    held: str = report.YEAR_END  # the day of the list of shares
    until: date | None = None   # the last day of a statement that ends before a year that is over
    page: bool = False           # made by the web page
    more: list = field(default_factory=list)         # questions of the web page
    filed: object = None         # the lines of last year's filed return, see filed.Return
    join: object = None          # puts all years together again, after an answer about which shares are the same

    @property
    def today(self):
        return now().date()

    @property
    def engine(self):
        p = self.profile
        answers = {(v["isin"], v["venue"]): v["segment"] for v in p.get("market_segments", [])}
        answers |= {tuple(k.split("|")): v for k, v in self.review["segments"].items()}
        answers = {k: v for k, v in answers.items() if k[0]}            # without an ISIN it would count for every share that has none
        return Engine(self.rules, self.rates, answers, p.get("employment"), p.get("policy"), p.get("choices", {}) | self.review["choices"], self.free, p.get("reliefs"), self.review["register"], p.get("own_health"), self.review["not_companies"])

    @property
    def free(self):
        """The sales that you marked as tax-free: in the profile by symbol or ISIN and day, on the review screen by engine.sale_id."""
        marks = {k: tuple(v) for k, v in self.review["free"].items()}
        for m in self.profile.get("tax_free", []):
            if not isinstance(m, dict):
                raise ValueError("Write [[tax_free]] in two pairs of brackets, once for each sale")
            if lacks := [k for k in ("sale", "day", "why") if not m.get(k)]:
                raise ValueError(f"A sale under tax_free needs {' and '.join(lacks)}")
            if m["why"] not in FREE:
                raise ValueError(f"tax_free, {m['sale']}: why is one of {', '.join(FREE)}")
            marks[m["sale"], str(m["day"])] = m["why"], str(m.get("proof", "")).strip()
        return marks

    @property
    def answers(self):
        """{names of two securities: if you said that they are the same share}"""
        said = {}
        for pair, same in [(pair, key == "same_share") for key in ("same_share", "different_shares") for pair in self.profile.get(key, [])]:
            if not isinstance(pair, list) or [type(x) for x in pair] != [str, str] or pair[0] == pair[1] or tuple(sorted(pair)) in said:
                raise ValueError(f"same_share and different_shares need two names in each pair, and each pair once: {pair}")
            said[tuple(sorted(pair))] = same
        for pair, says in self.review["shares"].items():
            said.pop(k := tuple(sorted(pair.split("|"))), None)
            said |= {k: says == "same"} if says in ("same", "different") and len(k) == 2 else {}
        return said

    @property
    def countries(self):
        """{security: the country that you entered}: in the profile by symbol or ISIN, on the review screen by the name that Securities gives it, "" to take it back."""
        r, out = self.records, {}
        known = [(x.symbol, x.isin, r.key(x)) for x in [*r.trades, *r.dividends, *r.holdings]] + [(i.platform, i.isin, r.key.of(i.platform, i.isin)) for i in r.income if i.code == "fund"]
        for its, code in self.profile.get("countries", {}).items():
            found, code = {name for symbol, isin, name in known if its in (symbol, isin)}, str(code).upper()
            if not found or code not in COUNTRY or {out.get(name, code) for name in found} != {code}:
                raise ValueError(f"countries, {its}: " + ("no statement of this year shows it. Write the symbol or the ISIN as the statement does" if not found else
                                                          "write the country with two letters, such as JP for Japan" if code not in COUNTRY else "this share is there twice, with two countries"))
            out |= dict.fromkeys(found, code)
        return {its: code for its, code in (out | {r.key.now(its): code for its, code in self.review["countries"].items()}).items() if code}

    @property
    def sold_on(self):
        """{engine.place_id: the market that you entered}, for the sales whose statement doesn't show it."""
        out, asked = {}, {place_id(t) for t in self.records.trades if asks_market(t)}
        for x in self.profile.get("sold_on", []):
            its = f"{x['isin']}|{x['platform']}" if isinstance(x, dict) and {"isin", "platform", "market"} <= {*x} else ""
            if its not in asked:
                raise ValueError(f"sold_on, {x['isin']}: no statement of {x['platform']} has a sale of it whose market is not known" if its else "Write [[sold_on]] in two pairs of brackets, each time with isin, platform and market")
            if x["market"] not in named_markets():
                raise ValueError(f"sold_on, {x['isin']}: market is one of {', '.join(named_markets())}")
            out[its] = x["market"]
        return {its: market for its, market in (out | self.review["sold_on"]).items() if market}

    def completed(self):
        """The records, with the foreign tax and the markets that you entered."""
        said = self.sold_on
        return replace(self.records, trades=[replace(t, sold_on=said[place_id(t)]) if place_id(t) in said and asks_market(t) else t for t in self.records.trades],
                       dividends=withheld.entered(self.records.dividends, self.profile.get("foreign_tax", {}), self.review["foreign_tax"]))

    def draft(self):
        engine = self.engine
        engine.countries = self.countries           # not known yet while the years are being put together
        result = engine.run(self.completed())
        result.settled = [(q, self.review["settled"][q.id]) for q in result.questions if q.id in self.review["settled"]]
        result.questions = [q for q in result.questions if q.id not in self.review["settled"]]
        return result

    def _says(self):
        title, what = report.MARKS.get(self.mark, ("", ""))
        return title, what + (f" The shares are the ones held on {self.held}." if self.mark == "preliminary" else "")

    def write(self, out, replace=False):
        result = self.draft()
        folder = workbooks.write_year(out, self.documents, result, self.completed(), self.rates, replace, self.mark, self._says(), self.until, guide.list_for_site(result, self.rules, self.mark))
        page = folder / workbooks.named(f"Чернова {result.year}.html", self.mark)
        page.write_text(report.as_html(result, self.rules, self.mark, self.held, self.page), "utf-8")
        if guide.there(self.rules, self.mark):
            (folder / workbooks.named(f"Формуляр {result.year}.html", self.mark)).write_text(guide.as_html(result, self.rules, self.mark, self.held), "utf-8")
        page.with_suffix(".json").write_text(report.as_json(result, self.rules, self.mark, self.held, self.page), "utf-8")
        phone.save_pdf(page)
        return folder, result


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bgtax", description="Draft a Bulgarian personal tax return from statements.")
    ap.add_argument("folder", type=Path, help="folder with the statements of one year")
    ap.add_argument("--profile", type=Path, help="defaults to profile.toml in that folder")
    ap.add_argument("--out", type=Path, required=True, help="folder that gets the new year folder, for example your tax archive")
    ap.add_argument("--replace", action="store_true", help="write the summary workbooks and the draft again")
    ap.add_argument("--review", action="store_true", help="open the draft in your browser and settle its questions there")
    a = ap.parse_args(argv)
    if a.out.resolve() == a.folder.resolve():
        ap.error("--out must not be the statements folder")
    try:
        case = load(a.folder, a.profile or a.folder / "profile.toml")
        if a.review:
            screen.serve(case, a.out)
            return 0
        folder, result = case.write(a.out, a.replace)
    except (UnreadableStatement, MissingRate, ValueError, OSError) as err:
        print(f"Stopped: {err}", file=sys.stderr)
        return 1
    print(f"Draft written to {folder}. {len(result.questions)} questions to settle.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
