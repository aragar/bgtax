"""Income and trades that are in two statements count once.

Almost every reader refuses a statement that doesn't cover the whole year. So two of one account show the same, and two that
differ are from two accounts, or one of them is out of date. Which of these it is stays a question if the files don't say it.
"""
import re
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from .model import Gain, Income, Question, Records, Trade
from .readers import etoro, mintos_csv, revolut_crypto, revolut_excel, trading212
from .readers.pdf import UnreadableStatement

NUMBER = {"ibkr": r"^Account (U\S*\d)$", "iuvo": r"Investor ID:? ([^\s)]*\d[^\s)]*)", "mintos": r"^Investor ID: (\S*\d\S*)", "robocash": r"^Account ID: (\S*\d\S*)",
          "revolut-flexible-cash": r"Account Number (\S*\d\S*)"}
CENTS = Decimal("0.05")          # a trade in several parts is rounded more than once
MARKS = {"revolut-excel": revolut_excel.marks, "revolut-crypto": revolut_crypto.marks, "trading212": trading212.marks, "etoro": etoro.marks, "mintos-csv": mintos_csv.marks}          # two of these files are of one account if they have a row in common
BOOKED = 10          # brokers can book the same split some days apart
DATED = ("ibkr", "revolut-securities", "revolut-excel", "revolut-crypto", "revolut-profit-loss", "trading212", "etoro", "mintos-csv")            # they list each trade and payment. The others print only totals


def account(kind, text):
    """The number of the account, or nothing if the statement doesn't print it. A CSV of Interactive Brokers can be about several accounts."""
    if kind == "ibkr-csv":
        lines = re.findall(r"^Account Information,Data,Account(?:s Included)?,(.*)$", text, re.M)
        return ", ".join(sorted({*re.findall(r"\bU\w*\d", " ".join(lines))}))
    pattern = next((p for k, p in NUMBER.items() if kind.startswith(k)), None)
    found = pattern and re.search(pattern, text, re.M)
    return found[1] if found else ""


def apart(one, two):
    """If two account numbers show that it isn't the same account."""
    return bool(one and two) and not {*one.split(", ")} & {*two.split(", ")}


def _row(x):
    """What makes two rows the same. The ISIN isn't in every statement, and the line number says nothing."""
    return type(x), *(v for k, v in vars(x).items() if k not in ("source", "seq", "isin", "name", "payer", "sec_type", "fund", "named", "row", "ref", "local", "account"))


def _money(found):
    """The rows that change the tax."""
    amounts = lambda x: (x.gains, x.losses) if isinstance(x, Gain) else (getattr(x, "amount", 0), getattr(x, "gross", 0), getattr(x, "quantity", 0))
    return {_row(x): x for x in [*found.trades, *found.dividends, *found.withheld, *found.income, *found.gains] if any(amounts(x))}


def _by_day(x):
    """A row that can be the same as another one of that day."""
    return _row(replace(x, rows=tuple((time.date(), amount) for time, amount in x.rows)) if isinstance(x, Income) else x)


def _says(x):
    if isinstance(x, Trade):
        return f"{abs(x.quantity).normalize():f} {x.symbol} {'bought' if x.quantity > 0 else 'sold'} on {x.traded} for {abs(x.amount)} {x.currency}"
    if isinstance(x, Gain):
        return f"loans sold with gains of {x.gains} and losses of {x.losses} {x.currency}"
    return f"a dividend of {x.gross} {x.currency} from {x.symbol} on {x.paid}" if hasattr(x, "gross") else f"income of {x.amount} {x.currency}"


def _list(rows):
    return "; ".join(map(_says, rows[:3])) + (f"; and {len(rows) - 3} more" if len(rows) > 3 else "")


def _same(one, two, year):
    count = lambda found, name: Counter(map(_row, getattr(found, name)))
    splits = lambda found: Counter((s.day, s.old[1], s.new[1], s.before, s.after) for s in found.splits if s.day.year == year)         # a longer statement also shows older ones
    return splits(one) == splits(two) and all(count(one, name) == count(two, name) for name in ("trades", "dividends", "withheld", "income", "gains"))


def _owned(found):
    return Counter(map(_row, found.holdings))


def _merged(one, two):
    """Two copies as one. Each can show something that the other leaves out: ISINs, what you owned, earlier years, or a line that became a question."""
    best, rest = sorted((one, two), key=lambda r: (bool(r.lists_owned), len(r.holdings), sum(bool(x.isin) for x in [*r.trades, *r.dividends])), reverse=True)
    isins = {x.symbol: x.isin for x in [*rest.trades, *rest.dividends, *rest.holdings] if x.isin}
    named = lambda rows: [replace(x, isin=x.isin or isins.get(x.symbol, "")) for x in rows]
    more = lambda name: [q for q in getattr(rest, name) if (q.topic, q.text) not in {(x.topic, x.text) for x in getattr(best, name)} and not (q.topic == "holding" and best.lists_owned)]
    return replace(best, trades=named(best.trades), dividends=named(best.dividends), earlier=[*best.earlier, *rest.earlier], splits=[*best.splits, *rest.splits], covered=[*best.covered, *rest.covered], bonds=best.bonds or rest.bonds, names=rest.names | best.names,
                   ends=max(one.ends, two.ends, key=lambda e: max(e.values())) if one.ends and two.ends else {}, accounts=best.accounts | rest.accounts, types=best.types | rest.types, questions=[*best.questions, *more("questions")], notes=[*best.notes, *more("notes")])


def markets(parts):
    """The CSV of Interactive Brokers has the same trades as the Trade Confirmation Report, but not their market or when they were settled. So they
    count once, as the report shows them. parts: [(type, name, Records, number of the account)] of one year."""
    files = [x for x in parts if x[0] == "ibkr-csv"]
    for kind, name, _, number in parts:
        if kind == "ibkr-activity" and (same := next((f for f in files if not apart(number, f[3])), None)):
            raise UnreadableStatement(f"{name} and {same[1]} are both an Activity Statement" + (" of the same account. Keep only one" if number and same[3] else
                                      ", and one of them doesn't show its account number. Keep only one if they are for the same account. If they aren't, download one CSV for all accounts"))
    reports = [x for x in parts if x[0] == "ibkr-trades" and not all(apart(x[3], f[3]) for f in files)]
    files = [x for x in files if not all(apart(x[3], p[3]) for p in reports)]
    isins = {t.symbol: t.isin for x in (*files, *reports) for t in x[2].trades if t.isin}

    def shares(those):
        out = Counter()
        for t in (t for x in those for t in x[2].trades if not (t.delisted or t.repaid)):
            out[isins.get(t.symbol, t.symbol), t.traded, t.quantity > 0] += t.quantity
        return out

    def paid(those):
        out = Counter()
        for t in (t for x in those for t in x[2].trades if not (t.delisted or t.repaid)):
            out[isins.get(t.symbol, t.symbol), t.traded, t.quantity > 0, t.currency] += t.amount
        return out
    if shares(files) != shares(reports):
        raise UnreadableStatement(f"{', '.join(x[1] for x in reports)} and {', '.join(x[1] for x in files)} don't show the same trades. Download both for the same accounts and the same days, or keep only the CSV")
    if files:
        one, other, names = paid(reports), paid(files), {isin: symbol for symbol, isin in isins.items()}
        if wrong := [f"{names.get(k[0], k[0])} {'bought' if k[2] else 'sold'} on {k[1]}: {abs(one[k])} or {abs(other[k])} {k[3]}" for k in sorted({*one, *other}) if abs(one[k] - other[k]) > max(abs(one[k]) / 1000, CENTS)]:
            files[0][2].questions.append(Question("copy", f"{', '.join(x[1] for x in reports)} and {', '.join(x[1] for x in files)} show another amount for the same trades. {'. '.join(wrong)}. The draft uses the first one. Check which is right.", files[0][1]))
    # The CSV marks the options that were used, and the trades in their shares. Nobody has seen yet if the report does that too.
    row = lambda t: (isins.get(t.symbol, t.symbol), t.kind, t.traded, t.quantity > 0, round(abs(t.amount / t.quantity), 4))
    marks = {row(t): t for x in files for t in x[2].trades if t.used}
    one, other = (Counter(), Counter())
    for found, those in ((one, reports), (other, files)):
        for t in (t for x in those for t in x[2].trades if t.used or those is reports and row(t) in marks):
            found[row(t)] += t.quantity
    if differ := {k: f"{names.get(k[0], k[0])} on {k[2]}" for k in {*one, *other} if files and one[k] != other[k]}:
        files[0][2].questions.append(Question("copy", f"{', '.join(x[1] for x in reports)} and {', '.join(x[1] for x in files)} don't mark the same trades as an option that was used (exercised or assigned): "
                                              f"{', '.join(sorted(differ.values()))}. The draft uses the first one. Check these trades.", files[0][1]))
    for _, _, p, _ in reports:
        p.trades = [replace(t, used=x.used, role=t.role or x.role) if (x := marks.get(row(t))) and row(t) not in differ else t for t in p.trades]
    for _, _, p, _ in files:
        p.trades = [t for t in p.trades if t.delisted or t.repaid]
        p.notes = [q for q in p.notes if q.topic != "currency_conversion"]
        p.questions = [q for q in p.questions if q.topic not in ("settlement date", "market report")]


def pdf_first(parts):
    """The Excel file of Revolut's account statement has the same rows as its PDF, but says less about them. So what both show counts once, as the PDF shows it.
    The rest of the Excel file still counts. parts: [(type, name, Records)] of all years. Returns what to ask."""
    own_year, morning = lambda found: max(y for _, y in found.covered), lambda s: s.day + timedelta(1)

    def sums(found, years, paid):
        out = defaultdict(Decimal)
        for t in (t for t in [*found.trades, *found.earlier] if t.traded.year in years):
            for unit, n in (("shares", t.quantity), (t.currency, t.amount)):
                out[t.traded, t.symbol, "bought" if t.quantity > 0 else "sold", unit] += abs(n)
        for d in found.dividends if paid else ():
            out[d.paid, d.symbol, "paid", d.currency] += d.gross
        changed = [(morning(s), s.new[1], abs(s.after - s.before)) for s in found.splits]
        for q in found.questions:               # a split whose ratio isn't clear is only here
            if m := re.match(r"(\S+): a split on the morning of (\S+) (?:added|took away) ([\d.]+) shares", q.text):
                changed.append((date.fromisoformat(m[2]), m[1], Decimal(m[3])))
        return out | {(day, symbol, "split", "shares"): n for day, symbol, n in changed if day.year in years}

    questions = []
    for name, found in ((name, found) for kind, name, found in parts if kind == "revolut-excel"):
        ask = lambda topic, says: questions.append(Question(topic, says, name))
        done, others = set(), []
        for its_name, its in [(n, p) for kind, n, p in parts if kind == "revolut-securities"]:
            last = max(its.ends.values(), default=date.max)
            years, same_year = {y for _, y in its.covered if y <= own_year(found)}, own_year(its) == own_year(found)          # dividends are read only for the own year
            one, two = sums(its, years, same_year), sums(found, years, same_year)
            later, two = any(k[0] > last for k in two), {k: n for k, n in two.items() if k[0] <= last}
            both = {k: (one.get(k, Decimal(0)), two.get(k, Decimal(0))) for k in sorted({*one, *two})}
            differ = {k: (a, b) for k, (a, b) in both.items() if abs(a - b) > max(a / 1000, CENTS * (k[3] != "shares"))}
            rows = [k for k in two if k[3] == "shares" or k[2] == "paid"]               # the amounts of trades can differ by costs
            trades = [k for k in rows if k[2] in ("bought", "sold")]            # two accounts can have the same split and dividend, but hardly the same trades
            if not rows or any(2 * sum(k in differ for k in some) >= len(some) for some in (rows, trades) if some):
                others += [(its_name, years)] if one and two else []
                continue
            if later:
                raise UnreadableStatement(f"{its_name} ends before {name}, which shows more trades or dividends of the same account. Keep only {name}, or download the PDF for the whole year")
            done |= years
            found.trades, found.earlier = ([t for t in those if t.traded.year not in years] for those in (found.trades, found.earlier))
            found.splits, found.dividends = [s for s in found.splits if morning(s).year not in years], [] if same_year else found.dividends
            split = lambda q: (m := re.search(r"on the morning of (\d{4})", q.text)) and int(m[1])
            found.questions = [q for q in found.questions if split(q) not in years and not (same_year and q.topic in ("new file", "isin", "holding", "settlement date", "fees")) and (q.topic != "period" or found.trades or found.earlier)]
            shown = [f"{symbol} {what} on {day}, {a.normalize():f} or {b.normalize():f} {unit}" for (day, symbol, what, unit), (a, b) in differ.items()]
            ask("copy", f"{its_name} and {name} are of the same account, so what both show counts once, as the PDF shows it. " + ("They show the same trades, dividends and splits." if not shown else
                f"They don't show the same: {'; '.join(shown[:5])}{f'; and {len(shown) - 5} more' if len(shown) > 5 else ''}. The draft uses the first figure, which is that of the PDF. Check which one is right."))
        if others := [n for n, years in others if not years <= done]:
            ask("two accounts", f"{name} and {' and '.join(others)} show other trades, dividends or splits for the same time, so the draft counts all of them. That is right only if they are of different accounts. If they are of one account, keep only the PDF.")
    return questions


def report_first(parts):
    """The yearly tax report of Mintos and the CSV of its payments show the same income, so only the report counts, and both are compared. parts: [(type, name, Records)]"""
    reports, files = ([x for x in parts if x[0] == kind] for kind in ("mintos", "mintos-csv"))
    if not reports or not files:
        return
    names = lambda those: ", ".join(name for _, name, _ in those)
    incomes = lambda those: [i for *_, found in those for i in found.income]
    one, two = ([sum(i.amount for i in incomes(those) if i.code != "606"), sum(i.tax for i in incomes(those))] for those in (reports, files))
    other = sorted({i.currency for i in incomes(files)} - {"EUR"})
    wrong = [says for says, a, b in ((f"interest {one[0]} or {two[0]} EUR", one[0], two[0]), (f"tax withheld {one[1]} or {two[1]} EUR", one[1], two[1])) if abs(a - b) > CENTS]
    says = (f"The file also has payments in {', '.join(other)}, so the app didn't compare them." if other else "They show the same interest and the same tax withheld." if not wrong else
            f"They don't show the same: {', '.join(wrong)}. Check which one is right.")
    for _, _, found in files:
        found.income, found.gains, found.lent, found.questions = [], [], [], []
    files[0][2].questions.append(Question("copy", f"{names(reports)} and {names(files)} are both from Mintos, so the draft counts only what the tax report shows. {says}", files[0][1]))


def once(files, year):
    """The records of all statements together. files: [(type, name, text, Records)]."""
    kept, out = [], Records()
    for kind, name, text, found in sorted(files, key=lambda f: not f[3].accounts[f[1]]):          # one without a number can be a copy of any other
        mine, rows = found.accounts[name], _money(found)
        ask = lambda topic, says: out.questions.append(Question(topic, says, name))
        others = [x for x in kept if x[0] == kind and (kind != "amundi" or text and text == x[2])      # one Amundi file for each purchase
                  and [replace(s, source="") for s in x[3].salaries] == [replace(s, source="") for s in found.salaries]]
        for other in sorted(others, key=lambda x: _owned(x[3]) != _owned(found)):          # not every statement lists what was owned
            _, its_name, _, its, number = other
            if not apart(mine, number) and _same(found, its, year) and (_owned(found) == _owned(its) or not (found.holdings and its.holdings)):
                ask("copy", f"{name} and {its_name} show the same trades and income for {year}, so the draft counts them once.")
                other[3] = _merged(its, found)
                break
        else:
            for _, its_name, its_text, its, number in others:
                if apart(mine, number):
                    if rows and _same(found, its, year):
                        ask("two accounts", f"{name} and {its_name} show the same trades and income, but not the same account number. The draft counts both. If they are one account, keep only one.")
                    continue
                its_rows = _money(its)
                if kind == "revolut-profit-loss":           # it only says which tax belongs to a dividend, so the same row in both says nothing new
                    if both := [x for key, x in rows.items() if key in its_rows]:
                        found = replace(found, withheld=[x for x in found.withheld if _row(x) not in its_rows])
                        ask("copy", f"{name} and {its_name} have rows in common, and the draft counts them once. Both files show: {_list(both)}.")
                    continue
                other_currency = not {x.currency for x in rows.values()} & {x.currency for x in its_rows.values()}
                if (mine and number or kind in MARKS and MARKS[kind](text) & MARKS[kind](its_text)) and not (other_currency and not kind.startswith(DATED)):
                    raise UnreadableStatement(f"{name} and {its_name} " + ("are for the same account and year" if mine and number else "seem to be for the same account and year, because they have a row in common")
                                              + ", but they don't show the same. Keep only the one that covers the whole year, or the newer one")
                apart_days = {*found.ends.values()} != {*its.ends.values()}
                if apart_days and (not kind.startswith(DATED) or rows and its_rows and (rows.keys() <= its_rows.keys() or its_rows.keys() <= rows.keys())):
                    raise UnreadableStatement(f"{name} and {its_name} end on different days, and one can be a part of the other. Keep only the one that covers the whole year, or the newer one. If they are of two accounts, download both up to the same day")
                near = {*map(_by_day, its_rows.values())}
                both = [x for x in rows.values() if _by_day(x) in near]
                if both or apart_days or not other_currency and not kind.startswith(DATED):
                    ask("two accounts", f"{name} and {its_name} are both for {year} and don't show the same, so the draft counts both. That is right only if they are two accounts. "
                        "If they are one account, keep only the file that covers the whole year, or the newer one." + (f" Both files show: {_list(both)}." if both else ""))
            kept.append([kind, name, text, found, mine])
    markets([(kind, name, found, number) for kind, name, _, found, number in kept])
    report_first([(kind, name, found) for kind, name, _, found, _ in kept])
    for *_, found, number in kept:
        out.add(replace(found, accounts=dict.fromkeys(found.accounts, number)))
    return out


def split(found, key):
    """Each split once, with the shares of all accounts that show it, and what to ask. found: [(account, Split)]"""
    groups = defaultdict(lambda: ([], []))
    for mine, s in sorted(found, key=lambda x: (not x[0], -x[1].before)):         # one without a number can be a copy of any other
        kept, seen = groups[s.platforms, s.day, *key.ends(s), s.new_for / s.old_for]
        if not any(mine and mine == number or not apart(mine, number) and (not s.counted or not x.counted or (s.before, s.after) == (x.before, x.after)) for number, x in seen):
            kept.append(s)
        seen.append((mine, s))
    out = [(s := replace(_together(kept), printed=any(x.printed for _, x in seen)), {x.source for _, x in seen}, [s]) for kept, seen in groups.values()]            # (the split, the files that show it, its rows in different accounts)
    ratio = lambda s: s.new_for / s.old_for

    def at_one_broker(x, y):
        """Two accounts can show one split, and a file that lacks a purchase makes another ratio of it. But two rows of one file are two splits.
        A trade on the morning of the split makes that day the last one with old shares, so another account can show the day before."""
        (one, its, _), (two, others, _) = x, y
        return {*one.platforms} & {*two.platforms} and (two.day - one.day).days <= 1 and key.ends(one) == key.ends(two) and not its & others

    def at_two_brokers(x, y):
        one, two = x[0], y[0]
        return one.platforms and two.platforms and not {*one.platforms} & {*two.platforms} and (two.day - one.day).days <= BOOKED and {*key.ends(one)} & {*key.ends(two)}

    for same in (at_one_broker, at_two_brokers):
        rows, out = sorted(out, key=lambda x: (x[0].day, x[0].platforms)), []
        for y in rows:
            if not (near := [x for x in out if same(x, y)]):
                out.append(y)
                continue
            found = min(near, key=lambda x: (ratio(x[0]) != ratio(y[0]), y[0].day - x[0].day))
            parts = found[2] + y[2]
            out[out.index(found)] = _one_ratio(parts)[0], found[1] | y[1], parts
    return [s for s, *_ in out], [q for *_, parts in out for q in _one_ratio(parts)[1]]


def _one_ratio(parts):
    """The same split as different accounts show it, with one ratio for all shares, and what to ask if they show several.
    A ratio that a file prints is right. Others are worked out from numbers of shares: they look bigger if the file lacks a purchase, and smaller if a part of a share was paid in cash."""
    says, ratio = lambda s: f"{s.new_for.normalize():f} for {s.old_for.normalize():f}", lambda s: s.new_for / s.old_for
    in_cash = lambda s, exact: s.after % 1 == 0 and 0 < s.before * exact - s.after < 1
    able = [s for s in parts if s.printed] or parts
    right = min(able, key=lambda s: abs(ratio(s) - 1))
    size = lambda s: s.new_for + s.old_for
    if not right.printed:
        explains = lambda exact: all(in_cash(s, exact) for s in parts if abs(ratio(s) - 1) < abs(exact - 1))
        right = min((s for s in able if ratio(s) != ratio(right) and size(s) < size(right) and explains(ratio(s))), key=size, default=right)
    out, questions = [], []
    for s in parts:
        if ratio(s) == ratio(right):
            out.append(s)
            continue
        cash = in_cash(s, ratio(right))
        out.append(replace(s, new_for=right.new_for, old_for=right.old_for, after=s.after if cash else s.before * ratio(right)))
        like = min((x for x in parts if ratio(x) == ratio(right) and x.printed == right.printed), key=lambda x: (not {*x.platforms} & {*s.platforms}, abs(x.day - s.day)))
        one, two = sorted((like, s), key=parts.index)
        shows = lambda s: f"{s.source} show{'s' * (', ' not in s.source)}"
        why = ("the files print both, and this one is closer to 1" if s.printed else f"{like.source} print{'s' * (', ' not in like.source)} that ratio, and the other one is only worked out from the number of shares" if right.printed else
               f"it also fits {s.source} if a part of a share was paid in cash" if cash else "a split looks bigger than it was if the file lacks an older purchase")
        questions.append(Question("split", f"{shows(one)} a split of {one.new[1]}, {says(one)}, after the close of {one.day}, but {shows(two)} {says(two)} after the close of {two.day}. "
                                  f"The draft uses {says(right)} for all shares, because {why}. Check which one is right.", two.source))
    named = next((s for s in parts if s.new[0]), parts[0])         # not every broker prints the ISIN
    return replace(_together(out), old=named.old, new=named.new, platforms=tuple(dict.fromkeys(p for s in parts for p in s.platforms))), questions


def _together(kept):
    """The same split of several accounts."""
    return kept[0] if len(kept) == 1 else replace(kept[0], before=sum(s.before for s in kept), after=sum(s.after for s in kept), counted=all(s.counted for s in kept), printed=any(s.printed for s in kept), source=", ".join(dict.fromkeys(s.source for s in kept)))


def entered(typed, records, choices):
    """Income that you entered by hand and that is on file as well. Only you know if it's the same. What the draft leaves out by one of your choices can't be counted twice."""
    left_out = {"paid_out" if choices["accrued_interest"] == "include" else "accrued", "notes" if choices["note_interest"] == "exempt" else ""}
    for n, i in enumerate(typed):
        if not i.amount:
            continue
        if x := next((x for x in records.income if (x.amount, x.currency) == (i.amount, i.currency) and x.code not in left_out), None):
            yield Question("entered twice", f"You entered {i.amount} {i.currency} from {i.platform}, and {x.source} shows the same amount. The draft counts both. If it is the same income, delete yours.", x.source)
        elif replace(i, source="") in [replace(x, source="") for x in typed[:n]]:
            yield Question("entered twice", f"You entered {i.amount} {i.currency} from {i.platform} twice. The draft counts both. If it is the same income, delete one.")
