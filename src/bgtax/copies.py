"""Income and trades that are in two statements count once.

Almost every reader refuses a statement that doesn't cover the whole year. So two of one account show the same, and two that
differ are from two accounts, or one of them is out of date. Which of these it is stays a question if the files don't say it.
"""
import re
from collections import Counter, defaultdict
from dataclasses import replace

from .model import Gain, Question, Records, Trade
from .readers.pdf import UnreadableStatement

NUMBER = {"ibkr": r"^Account (U\S*\d)$", "iuvo": r"Investor ID:? ([^\s)]*\d[^\s)]*)", "mintos": r"^Investor ID: (\S*\d\S*)", "robocash": r"^Account ID: (\S*\d\S*)",
          "revolut-flexible-cash": r"Account Number (\S*\d\S*)"}
DATED = ("ibkr", "revolut-securities")            # they list each trade and payment. The others print only totals


def account(kind, text):
    """The number of the account, or nothing if the statement doesn't print it."""
    pattern = next((p for k, p in NUMBER.items() if kind.startswith(k)), None)
    found = pattern and re.search(pattern, text, re.M)
    return found[1] if found else ""


def apart(one, two):
    """If two account numbers show that it isn't the same account."""
    return bool(one and two) and one != two


def _row(x):
    """What makes two rows the same. The ISIN isn't in every statement, and the line number says nothing."""
    return type(x), *(v for k, v in vars(x).items() if k not in ("source", "seq", "isin", "name", "payer", "sec_type", "fund"))


def _money(found):
    """The rows that change the tax."""
    amounts = lambda x: (x.gains, x.losses) if isinstance(x, Gain) else (getattr(x, "amount", 0), getattr(x, "gross", 0), getattr(x, "quantity", 0))
    return {_row(x): x for x in [*found.trades, *found.dividends, *found.income, *found.gains] if any(amounts(x))}


def _says(x):
    if isinstance(x, Trade):
        return f"{abs(x.quantity).normalize():f} {x.symbol} {'bought' if x.quantity > 0 else 'sold'} on {x.traded} for {abs(x.amount)} {x.currency}"
    if isinstance(x, Gain):
        return f"loans sold with gains of {x.gains} and losses of {x.losses} {x.currency}"
    return f"a dividend of {x.gross} {x.currency} from {x.symbol} on {x.paid}" if hasattr(x, "gross") else f"income of {x.amount} {x.currency}"


def _same(one, two):
    count = lambda found, name: Counter(map(_row, getattr(found, name)))
    return all(count(one, name) == count(two, name) for name in ("trades", "dividends", "income", "gains", "splits"))


def _owned(found):
    return Counter(map(_row, found.holdings))


def _merged(one, two):
    """Two copies as one. Each can show something that the other leaves out: ISINs, what you owned, earlier years, or a line that became a question."""
    best, rest = sorted((one, two), key=lambda r: (bool(r.lists_owned), len(r.holdings), sum(bool(x.isin) for x in [*r.trades, *r.dividends])), reverse=True)
    isins = {x.symbol: x.isin for x in [*rest.trades, *rest.dividends, *rest.holdings] if x.isin}
    named = lambda rows: [replace(x, isin=x.isin or isins.get(x.symbol, "")) for x in rows]
    more = lambda name: [q for q in getattr(rest, name) if (q.topic, q.text) not in {(x.topic, x.text) for x in getattr(best, name)} and not (q.topic == "holding" and best.lists_owned)]
    return replace(best, trades=named(best.trades), dividends=named(best.dividends), earlier=[*best.earlier, *rest.earlier], covered=[*best.covered, *rest.covered], names=rest.names | best.names,
                   accounts=best.accounts | rest.accounts, questions=[*best.questions, *more("questions")], notes=[*best.notes, *more("notes")])


def once(files, year):
    """The records of all statements together. files: [(type, name, text, Records)]."""
    kept, out = [], Records()
    for kind, name, text, found in sorted(files, key=lambda f: not f[3].accounts[f[1]]):          # one without a number can be a copy of any other
        mine, rows = found.accounts[name], _money(found)
        ask = lambda topic, says: out.questions.append(Question(topic, says, name))
        others = [x for x in kept if x[0] == kind and (kind != "amundi" or text and text == x[2])]      # one Amundi file for each purchase
        for other in sorted(others, key=lambda x: _owned(x[3]) != _owned(found)):          # not every statement lists what was owned
            _, its_name, _, its, number = other
            if not apart(mine, number) and _same(found, its) and (_owned(found) == _owned(its) or not (found.holdings and its.holdings)):
                ask("copy", f"{name} and {its_name} show the same trades and income for {year}, so the draft counts them once.")
                other[3] = _merged(its, found)
                break
        else:
            for _, its_name, _, its, number in others:
                if apart(mine, number):
                    if rows and _same(found, its):
                        ask("two accounts", f"{name} and {its_name} show the same trades and income, but not the same account number. The draft counts both. If they are one account, keep only one.")
                    continue
                its_rows = _money(its)
                other_currency = not {x.currency for x in rows.values()} & {x.currency for x in its_rows.values()}
                if mine and mine == number and not (other_currency and not kind.startswith(DATED)):
                    raise UnreadableStatement(f"{name} and {its_name} are for the same account and year, but they don't show the same. Keep only the one that covers the whole year, or the newer one")
                both = [x for row, x in rows.items() if row in its_rows]
                if both or not other_currency and not kind.startswith(DATED):
                    shown = "; ".join(map(_says, both[:3])) + (f"; and {len(both) - 3} more" if len(both) > 3 else "")
                    ask("two accounts", f"{name} and {its_name} are both for {year} and don't show the same, so the draft counts both. That is right only if they are two accounts. "
                        "If they are one account, keep only the file that covers the whole year, or the newer one." + (f" Both files show: {shown}." if shown else ""))
            kept.append([kind, name, text, found, mine])
    for *_, found, number in kept:
        out.add(replace(found, accounts=dict.fromkeys(found.accounts, number)))
    return out


def split(found):
    """One split for shares that were in two accounts. found: [(account, Split)]"""
    groups = defaultdict(lambda: ([], []))
    for mine, s in sorted(found, key=lambda x: (not x[0], -x[1].before)):         # one without a number can be a copy of any other
        kept, seen = groups[s.day, s.old, s.new, s.new_for / s.old_for]
        if not any(mine and mine == number or not apart(mine, number) and (s.before, s.after) == (x.before, x.after) for number, x in seen):
            kept.append(s)
        seen.append((mine, s))
    return [kept[0] if len(kept) == 1 else replace(kept[0], before=sum(s.before for s in kept), after=sum(s.after for s in kept), source=", ".join(dict.fromkeys(s.source for s in kept)))
            for kept, _ in groups.values()]


def entered(typed, records):
    """Income that you entered by hand and that is on file as well. Only you know if it's the same."""
    for n, i in enumerate(typed):
        if not i.amount:
            continue
        if x := next((x for x in records.income if (x.amount, x.currency) == (i.amount, i.currency)), None):
            yield Question("entered twice", f"You entered {i.amount} {i.currency} from {i.platform}, and {x.source} shows the same amount. The draft counts both. If it is the same income, delete yours.", x.source)
        elif replace(i, source="") in [replace(x, source="") for x in typed[:n]]:
            yield Question("entered twice", f"You entered {i.amount} {i.currency} from {i.platform} twice. The draft counts both. If it is the same income, delete one.")
