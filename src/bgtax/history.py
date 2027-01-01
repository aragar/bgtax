"""What was already owned when the year began, from statements and folders of earlier years.

Only purchases, sales and splits of shares come from an earlier year. Its income and its sales never enter this year's return.
"""
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import groupby, islice

from . import copies
from .model import COIN, TIMED, Lot, Question, Records, Split, Trade, cents
from .rates import MissingRate
from .securities import Securities

ZERO = Decimal(0)
CLOSE = Decimal("0.001")       # brokers round a part of a share
TOPIC = "earlier years"
TAG = "\0"                       # after the name of a document, where no file name can have it: the place in the list of `_left`
LIST = re.compile(r"Покупки за (\d{4})(?: до (\d{4}-\d\d-\d\d))?\.csv")       # the file that the app saves with every return: what the next year starts with. The day is there if a statement ended before the year did


def same(a, b):
    """The same number of shares. A split can leave a trace of rounding."""
    return abs(a - b) < Decimal("0.000001")


def _file(source):
    """The document of a purchase. Amundi adds its transaction number."""
    return re.sub(r", O-\S+$", "", source)


def _once(parts, row, day, questions, accounts=None):
    """Purchases and sales that two documents show count once. `parts` are the rows of one document each, `accounts` the number of its account, if it's known."""
    accounts = accounts or [""] * len(parts)
    order = sorted(range(len(parts)), key=lambda n: (not accounts[n], -len(parts[n])))          # one without a number can be a copy of any other. The longest one first, so that a day stays in one document
    parts, accounts, out = [parts[n] for n in order], [accounts[n] for n in order], []
    for n, rows in enumerate(parts):
        before = Counter()
        for m, other in enumerate(parts[:n]):
            if copies.apart(accounts[m], accounts[n]):
                continue
            before |= Counter(map(row, other))
            both = [[r for r in x if not getattr(r, "sold", None)] for x in (rows, other)]          # which older purchases a file shows depends on what was sold later
            if not Counter(map(row, both[0])) & Counter(map(row, both[1])):
                continue
            first, last = max(min(map(day, x)) for x in both), min(max(map(day, x)) for x in both)
            one, two = (Counter(row(r) for r in x if first <= day(r) <= last) for x in both)
            if one != two:
                questions.append(Question(TOPIC, f"{_file(other[0].source)} and {_file(rows[0].source)} show some of the same purchases and sales, but not all of them. "
                                          "The same ones count once. Check that both documents are complete."))
        for r in rows:
            if before[row(r)] > 0:
                before[row(r)] -= 1
            else:
                out.append(r)
    return out


def _seen_whole(files, splits, key, questions):
    """The rows of each file, without the parts of older purchases that a file shows only because they were sold, if another file shows the whole purchase."""
    when, whole = lambda t: (key(t), t.traded, t.seq // 10**6), defaultdict(list)          # to the second
    for t in (t for rows in files for t in rows if t.quantity > 0 and not t.sold):
        whole[when(t)].append(t)
    for t in (t for rows in files for t in rows if t.sold):
        part, there = _as_bought(t, splits, key), whole.get(when(t), [])
        if there and not any(part.quantity < x.quantity + CLOSE and _one_price(part, x) for x in there):
            questions.append(_misfit(part, there, _file(there[0].source)))
    return [[t for t in rows if not t.sold or when(t) not in whole] for rows in files]


def _one_price(part, x):
    return abs(_paid(x) / x.quantity * part.quantity - _paid(part)) <= Decimal("0.01") + _paid(part) / 100


def _says(*rows):
    return f"{round(sum(x.quantity for x in rows), 6).normalize():f} for {sum(map(_paid, rows)).normalize():f} {rows[0].currency}"


def _misfit(part, there, name):
    return Question(TOPIC, f"{part.symbol} bought on {part.traded}: {name} shows {_says(*there)}, but by {_file(part.source)} you sold a part of that, {_says(part)}. "
                           "That doesn't fit, and no file shows why. It can be a split. Add a file for the time between them. Until then the number of shares and the tax can be wrong.", part.source)


def _as_bought(t, splits, key):
    """Such a part is in the shares of the day when it was sold. All splits since the purchase still count for it, so it gets the number from before them."""
    security = key(t)
    for s in sorted(splits, key=lambda s: s.day, reverse=True) if t.sold else ():
        old, new = key.ends(s)
        if new == security and t.traded <= s.day < t.sold:
            t, security = replace(t, quantity=t.quantity * s.old_for / s.new_for, **{} if old == new else dict(isin=s.old[0], symbol=s.old[1])), old
    return t


def _entered_whole(trades, entered, listed, splits, key, questions):
    """The trades, without such parts if you entered the purchase, or if the list from an earlier return has it."""
    parts, begin = defaultdict(list), date(listed[0], 1, 1) if listed else date.min
    past = [s for s in splits if s.day < begin]         # the list has the shares of the day when that year began
    for t in trades:
        if t.sold:
            parts[key(t), t.traded].append(t)
    for (security, day), its in parts.items():
        of = lambda rows: [x for x in rows if key(x) == security and x.acquired == day]
        mine = of(listed[2]) if day < begin else [x for _, rows, _ in entered for x in of(rows)]
        if not mine or day >= begin and sum(x.quantity for x in mine) < sum(t.quantity for t in its):
            continue
        trades = [t for t in trades if not any(t is x for x in its)]
        if day < begin:         # it can have fewer shares than were sold later, because it counts the oldest ones as sold first
            questions += [_misfit(t, mine, listed[1]) for t in (_after(t, past, key) for t in its) if not any(_one_price(t, x) for x in mine)]
        else:
            questions.append(Question(TOPIC, f"{its[0].symbol} bought on {day}: you entered {_says(*mine)}, and {_file(its[0].source)} shows only what you sold of it, "
                                      f"{_says(*its)}. The draft takes yours as the whole purchase. If yours is only the rest, add a column named separate with yes in that line.", mine[0].source))
    return trades


def _orders(left, low, high, steps, done=(), there=ZERO):
    """Every order of these trades of one account and one day that fits their codes. `low` and `high` say how many shares were owned before, `there` how many the trades in `done` added.

    With O a trade starts at zero or goes away from it, with C it ends at zero or before that, and with C;O it goes past zero. So trades on one side can follow each other in one way only: C, C;O, O.
    """
    if not left or steps[0] < 1:
        yield done if not left else None
        return
    steps[0] -= 1
    turn = lambda t: (("close", "both", "open").index(t.role), t.seq)
    now = [t for t in left if t.seq // TIMED == left[0].seq // TIMED]
    for t in now:
        if done and done[-1].quantity * t.quantity > 0 and turn(done[-1]) > turn(t):
            continue
        if all(x.quantity * t.quantity > 0 for x in now) and any(turn(x) < turn(t) for x in now):           # nothing on the other side is left that could come between these two
            continue
        starts, ends = -there, -there - t.quantity                  # what was owned before the day, if this trade starts at zero or ends there
        if t.role == "both":
            limits = max(low, (min(starts, ends), 1)), min(high, (max(starts, ends), -1))           # more than one and less than the other
        elif (t.role == "open") == (t.quantity > 0):
            limits = max(low, (starts if t.role == "open" else ends, 0)), high
        else:
            limits = low, min(high, (starts if t.role == "open" else ends, 0))
        if limits[0] <= limits[1]:
            yield from _orders([x for x in left if x is not t], *limits, steps, (*done, t), there + t.quantity)


def by_codes(trades, lots, splits, key):
    """{id of a trade: its place on the day}, where several have the same second, or no time, and only one order fits their codes and, if that is known, what was owned before."""
    found, out, file = defaultdict(list), {}, lambda t: (t.source.split(TAG)[0], t.account)
    second = lambda t: (t.traded, t.seq // TIMED)
    for t in trades:
        found[t.platform, key(t)].append(t)
    for (platform, security), its in found.items():
        its.sort(key=lambda t: (t.traded, t.seq))
        if all(len({(t.quantity > 0, t.role) for t in same}) == 1 for _, same in groupby(its, second)):
            continue
        before, owned, files = [x for x in lots if key(x) == security], None, set()
        # Not if some can be at another broker, came later, or are counted in the shares of another day.
        if all(x.since < its[0].traded and {x.broker, *(name for name, _ in x.now_at)} <= {"", platform} for x in before) and not any(security in key.ends(s) for s in splits):
            owned = sum((x.quantity for x in before), ZERO)
        for _, day in groupby(its, lambda t: t.traded):
            day = [*day]
            files |= {*map(file, day)}
            if len(files) > 1:                      # two files can be of two accounts
                owned = None
            if not all(t.role for t in day) or len({(file(t), t.seq < TIMED) for t in day}) > 1 or len(day) > 100:
                owned = None
                continue
            low, high = (Decimal("-Infinity"), Decimal("Infinity")) if owned is None else (owned, owned)
            fits = [*islice(_orders(day, (low, 0), (high, 0), [5000]), 2)]
            owned = owned + sum(t.quantity for t in day) if owned is not None and fits and fits[0] else None
            if len(fits) == 1 and fits[0]:
                out |= {id(t): t.seq // TIMED * TIMED + n for n, t in enumerate(fits[0])}
    return out


def in_order(trades, key, placed=()):
    """The (security, day) whose trades are all in one document that shows when they were made, or whose codes give their order. The times of two brokers can be those of two time zones."""
    days = defaultdict(list)
    for t in trades:
        days[key(t), t.traded].append(t)
    seconds = lambda its, sign: {t.seq // TIMED for t in its if t.quantity * sign > 0}
    return {day for day, its in days.items() if len({t.source.split(TAG)[0] for t in its}) == 1
            and (all(id(t) in placed for t in its) or all(t.seq >= TIMED for t in its) and not seconds(its, 1) & seconds(its, -1))}


def on_one_day(trades, key, placed):
    """How to sort the trades of one day: in their order, if it's known. `placed` is what by_codes found. If not, ordinary purchases first, then sales and purchases that close a short position, as they are listed.

    What was owned at a broker had all been sold when a sale there went short. So an ordinary purchase after that counts right after it, and not before.
    """
    place, turned, known = lambda t: (t.platform, key(t), t.traded), defaultdict(list), in_order(trades, key, placed)
    at = lambda t: placed.get(id(t), t.seq)
    for t in sorted(trades, key=at):
        if t.role == "both" or t.role == "open" and t.quantity < 0:
            turned[place(t)].append(at(t))

    def order(t):
        if t.quantity < 0 or t.role in ("close", "both") or (key(t), t.traded) in known:
            return 1, at(t), 0, 0
        places = turned.get(place(t), []) if t.role else []
        before = bisect_left(places, at(t))
        return (1, places[before - 1], 1, at(t)) if before else (0, at(t), 0, 0)
    return order


def last_purchases(trades, key, order):
    """(security, day) -> the place of its last purchase that doesn't only close a short position"""
    last = {}
    for t in trades:
        if t.quantity > 0 and t.role != "close":
            last[key(t), t.traded] = max(last.get((key(t), t.traded), ()), order(t))
    return last


def _take(places, quantity, broker):
    """Takes shares away from [[broker, shares, day of the purchase]], the oldest purchase first: those of this broker and the unknown ones, then the others, which had been moved to it. Returns how many were unknown."""
    unknown = ZERO
    for x in [*(x for x in places if x[0] in ("", broker)), *(x for x in places if x[0] not in ("", broker))]:
        used = ZERO if same(quantity, ZERO) else min(x[1], quantity)
        x[1] -= used
        quantity -= used
        unknown += ZERO if x[0] else used
    places[:] = [x for x in places if not same(x[1], ZERO)]
    return unknown


def paid_out(split, by, lost):
    """{broker: the part of `lost` that it paid in cash}. It's the broker whose new shares wouldn't be whole. by: broker -> shares after the split."""
    parts = {p: by.get(p, ZERO) % 1 for p in split.platforms}
    if len(parts) > 1 and abs(sum(parts.values()) - lost) < CLOSE:
        return parts
    return {min(parts, key=lambda p: abs(parts[p] - lost), default=""): lost}


def open_at(trades, lots, splits, key, end, over=None, size=None, at=None, turned=None, whole_day=False):
    """For each security: how many shares these documents leave at `end`, the trades, lots and splits since it was last sold out, and
    where they are: [[broker, shares, day of the purchase]].

    `over` gets each sale of more than was bought: security -> [the sale, with only the missing part as its quantity]. An older purchase is missing there.
    `size` is what in_own_shares found, and `at` gets each split with the shares held before it: [split, all, platform -> how many, "" for purchases without a known broker].
    `turned` gets each sale that closed what was owned at its broker and opened a short position: id -> [shares sold short, shares sold whose broker isn't known, shares then at other brokers], and each purchase that did the opposite: id -> [shares left of it, zero, zero].
    `whole_day` keeps what was sold out before a purchase later that day, because the choice same_day can still count it.
    """
    size = in_own_shares(trades, lots, splits, key)[0] if size is None else size
    order, placed = on_one_day(trades, key, by_codes(trades, lots, splits, key)), set()
    last_bought = last_purchases(trades, key, order) if whole_day else {}
    events = [((x.since, 0, 0), key(x), x) for x in lots if x.since < end]
    events += [((t.traded, 1, *order(t)), key(t), t) for t in trades if t.traded < end]
    events += [((s.day, 2), key.ends(s)[1], s) for s in splits if s.day < end]
    state = defaultdict(lambda: dict(held=ZERO, by=Counter(), places=[], short=defaultdict(lambda: ZERO), rows=[]))
    for _, security, x in sorted(events, key=lambda e: e[0]):
        s = state[security]
        if isinstance(x, Split):
            old, _ = key.ends(x)
            if old != security and (was := state.pop(old, None)):
                s["held"], s["by"], s["rows"] = s["held"] + was["held"], _sum(s["by"], was["by"]), was["rows"] + s["rows"]
                s["places"] = sorted(was["places"] + s["places"], key=lambda x: x[2])
                for platform, q in was["short"].items():
                    s["short"][platform] += q
            if at is not None:
                at.append((x, s["held"], s["by"].copy()))
            lost = in_cash(x, s["held"])
            for found in (s["by"], s["short"]):
                for platform in found:
                    found[platform] = found[platform] * x.new_for / x.old_for
            for place in s["places"]:
                place[1] = place[1] * x.new_for / x.old_for
            s["held"] = round(s["held"] * x.new_for / x.old_for - lost, 8)
            s["by"][x.platforms[0] if x.platforms else ""] -= lost
            for platform, part in paid_out(x, _by(s["places"]), lost).items():
                _take(s["places"], part, platform)
        elif isinstance(x, Lot):
            s["held"] += size[id(x)]
            s["by"][""] += size[id(x)]
            if not x.now_at:
                s["places"].append([x.broker, size[id(x)], x.since])
            elif security not in placed:                # each line of a security says where all of its shares are
                s["places"] += [[broker, quantity, x.since] for broker, quantity in x.now_at]
                placed.add(security)
        elif x.quantity > 0:
            closed = min(x.quantity, s["short"][x.platform]) if x.role in ("close", "both") else ZERO
            s["short"][x.platform] -= closed
            bought = x.quantity - closed if x.role != "close" else ZERO
            if x.role == "both" and turned is not None:
                turned[id(x)] = bought, ZERO, ZERO
            s["held"] += bought
            s["by"][x.platform] += bought
            s["places"].append([x.platform, bought, x.traded])
        elif x.role == "open":
            s["short"][x.platform] -= x.quantity
        else:
            sold, there = -x.quantity, _by(s["places"])
            opened = max(sold - there[x.platform] - there[""], ZERO) if x.role == "both" else ZERO
            s["by"][x.platform] -= sold - opened
            unknown = _take(s["places"], sold - opened, x.platform)
            s["short"][x.platform] += opened
            if x.role == "both" and turned is not None:
                turned[id(x)] = opened, unknown, sum(there.values(), ZERO) - there[x.platform] - there[""]
            left = sold - opened - s["held"]
            s["held"] = max(-left, ZERO)
            if left > 0 and over is not None:
                over[security].append(replace(x, quantity=-left))
        s["rows"].append(x)
        if same(s["held"], ZERO) and all(same(q, ZERO) for q in s["short"].values()):
            del state[security]         # sold out: what came before no longer matters
            if isinstance(x, Trade) and order(x) < last_bought.get((security, x.traded), ()):
                state[security]["rows"] = s["rows"]
    return {security: (s["held"], s["rows"], s["places"]) for security, s in state.items()}


def _sum(one, two):
    """Counter + Counter would drop what is below zero: shares sold at another broker than the one where they were bought."""
    return Counter({k: one[k] + two[k] for k in {*one, *two}})


def no_trace(quantity):
    """Thirds of a share leave 2.99999999 where the broker counts 3."""
    return Decimal(round(quantity)) if same(quantity, round(quantity)) else quantity


def rounded(quantity):
    return no_trace(round(quantity, 8))


def _by(places):
    """Broker -> its shares."""
    found = Counter()
    for broker, quantity, _ in places:
        found[broker] += quantity
    return Counter({broker: rounded(quantity) for broker, quantity in found.items()})


def in_cash(split, held):
    """The fraction of a new share that a split leaves over. The broker pays it in cash. If fewer shares are on file than the broker counts, a purchase is missing, and this says nothing."""
    return split.before * split.new_for / split.old_for - split.after if held > split.before - CLOSE else ZERO


def in_own_shares(trades, lots, splits, key):
    """({id of a lot: its number of shares on the day of the purchase}, what to ask about the splits)

    You can have typed in a purchase as the shares that it is today, after a split. The broker prints how many shares it split, and that tells which it is.
    """
    size, questions = {id(x): x.quantity for x in lots}, []
    families = []                       # (securities that became one another, their splits)
    for s in sorted(splits, key=lambda s: s.day):
        its = {*key.ends(s)}
        joined = [f for f in families if f[0] & its]
        families = [f for f in families if f not in joined] + [({*its, *(k for f in joined for k in f[0])}, [*(x for f in joined for x in f[1]), s])]
    for its, own in families:
        mine, sales = [x for x in lots if key(x) in its], [t for t in trades if key(t) in its]
        typed = [x for x in mine if x.deductible is None]         # the app saves its own list in the shares of that day

        def held(done):
            """The shares held before each split, if the numbers you typed in are those after the first `done` splits."""
            for x in typed:
                size[id(x)] = x.quantity
                for s in own[:done]:
                    if x.since <= s.day:
                        size[id(x)] = size[id(x)] * s.old_for / s.new_for
            open_at(sales, mine, own, key, date.max, over := defaultdict(list), size, at := [])
            return at, over

        def fits(at, over):
            """If the brokers count as many, and no sale had more. All shares can also have been moved to these brokers."""
            there = lambda s, by: sum(n for p, n in by.items() if p in ("", *s.platforms))
            return not over and all(owned > s.before - CLOSE and min(abs(n - s.before) for n in (owned, there(s, by))) < CLOSE for s, owned, by in at)

        done = next((n for n in range(len(own) + 1) if fits(*held(n))), None)
        for n, (s, owned, by) in enumerate(held(done or 0)[0]):
            say, more, yours = lambda q: f"{round(q, 6).normalize():f}", owned - s.before, any(x.since <= s.day for x in typed)
            several = ", " in s.source          # a split that several files show has all of their names
            unclear = done is None and yours
            text = f"{s.new[1]}, split {say(s.new_for)} for {say(s.old_for)} on {s.day}: "
            if n < (done or 0) and yours:
                text += "the purchases that you typed in add up to the number of shares after the split, so the draft doesn't split them again. If you typed in the number from before it, " \
                        "some of them are at another broker. Then add the statements that show these purchases instead."
            elif more >= CLOSE and s.platforms and s.counted:
                there = [f"{say(q)} of them at {p}" for p, q in sorted(by.items()) if p and p not in s.platforms and q >= CLOSE]
                text += f"{s.source} {'show' if several else 'shows'} it for {say(s.before)} shares, but {say(owned)} are on file{', ' + ' and '.join(there) if there else ''}. A split covers every share, so the draft splits all of them." \
                        + (" It takes the purchases that you typed in as the number from before the split." if unclear else "") + " Check that no sale is missing and that nothing is on file twice."
            elif unclear:
                text += (f"{s.source} {'show' if several else 'shows'} it for {say(s.before)} shares, but {say(owned)} are on file." if s.counted else f"{s.source} {'start' if several else 'starts'} too late to show for how many shares.") \
                        + " The draft takes the purchases that you typed in as the number from before the split. Check them, and if a purchase or a sale is missing."
            else:
                continue
            questions.append(Question("split", text, s.source))
    return size, questions


def in_new_shares(trades, splits, key):
    """(trades, splits, what to ask). A split that several accounts show counts on the first of their days. A trade in old shares after that day has to be in new ones."""
    trades, splits, questions = [*trades], [*splits], []
    for n, t in enumerate(trades):
        found = max((i for i, s in enumerate(splits) if t.old_shares and s.day <= t.traded and key.ends(s)[0] == key(t)), key=lambda i: splits[i].day, default=None)
        if found is None or (s := splits[found]).day == t.traded:
            continue
        old, new = key.ends(s)
        isin, symbol = (t.isin, t.symbol) if new == old else s.new
        trades[n] = replace(t, quantity=Decimal(f"{round(t.quantity * s.new_for / s.old_for, 8).normalize():f}"), isin=isin, symbol=symbol)
        splits[found] = replace(s, before=s.before - t.quantity, after=s.after - trades[n].quantity)
        questions.append(Question("split", f"{t.source} shows {abs(t.quantity).normalize():f} {t.symbol} {'bought' if t.quantity > 0 else 'sold'} on {t.traded}, before the split of that day. Another file has the split "
                                  f"after the close of {s.day}, so the draft counts that as {abs(trades[n].quantity)} new shares. The price stays the same. Check the number of shares.", t.source))
    return trades, splits, questions


def on_the_day(trades, splits, key, shown, numbers, counts):
    """What to ask about trades on the day of a split that their own file doesn't show. Nothing says if they were made before it or after it.

    shown: the splits as each file has them. numbers: file -> number of its account, because one file of an account can have the trades and another one the split. counts: the ids of the trades that matter.
    """
    found = defaultdict(list)
    for n, s in enumerate(splits):
        early = any(t.old_shares and t.traded == s.day and key(t) == key.ends(s)[0] for t in trades)            # then the split came on that day, after these trades
        day = s.day if early else s.day + timedelta({4: 3, 5: 2}.get(s.day.weekday(), 1))
        files = {x.source for x in shown if {*key.ends(x)} & {*key.ends(s)} and abs((x.day - s.day).days) <= copies.BOOKED}
        for t in trades:
            mine = numbers.get(file := _file(t.source))
            if id(t) in counts and t.traded == day and key(t) in key.ends(s) and not t.old_shares and file not in files \
                    and not any(mine and numbers.get(x) and not copies.apart(mine, numbers[x]) for x in files):
                found[n, file, "old" if early else "new"].append(t)
    say = lambda x: f"{round(x, 4).normalize():f}"
    for (n, file, kind), own in found.items():
        s, rows = splits[n], ", ".join(f"{say(abs(t.quantity))} {t.symbol} {'bought' if t.quantity > 0 else 'sold'} for {say(abs(t.amount / t.quantity))} {t.currency} each" for t in own)
        yield Question("split", f"{file} shows {rows} on {own[0].traded}. That is the day of a split, {say(s.new_for)} for {say(s.old_for)}, which only {s.source} {'show' if ', ' in s.source else 'shows'}. The draft takes them as {kind} shares. "
                                f"That is right if the price is the one from {'before' if kind == 'old' else 'after'} the split. If it isn't, the number of shares is wrong, and the tax can be too. Then work them out by hand.", file)


def owned_sooner(trades, lots, splits, key):
    """A purchase that you typed in with the day when it was settled can have been bought before an earlier sale. It was, if that sale was settled no earlier and nothing else covers it.

    Returns the purchases, the ones that count sooner with their sales, the sales that still lack a purchase, and what in_own_shares finds.
    """
    lots, moved = list(lots), []
    while True:
        found = in_own_shares(trades, lots, splits, key)
        open_at(trades, lots, splits, key, date.max, over := defaultdict(list), found[0])
        n, sale = next(((n, t) for n in sorted(range(len(lots)), key=lambda n: lots[n].since) for t in over.get(key(lots[n]), ())
                        if t.traded < lots[n].since and lots[n].acquired <= t.settled), (None, None))
        if not sale:
            return lots, moved, over, found
        moved.append((lots[n], sale))
        lots[n] = replace(lots[n], owned=sale.traded)


def _days(x):
    """The days that a purchase can be listed under. The person decides if a trade counts on its own day, on the one in Bulgaria or when it is settled."""
    return {x.acquired} if isinstance(x, Lot) else {x.traded, x.settled, x.local or x.traded}


def _bought(rows):
    return [x for x in rows if isinstance(x, Lot) or isinstance(x, Trade) and x.quantity > 0 and x.role != "close"]


def _more_than_bought(coins, typed):
    """Sales of coins that their purchases don't cover, with only the missing part as the quantity. On one day, the purchases count first."""
    held, out = defaultdict(lambda: ZERO), []
    for _, _, x in sorted([(x.acquired, 0, x) for x in typed] + [(t.traded, t.quantity < 0, t) for t in coins], key=lambda x: x[:2]):
        held[x.symbol] += x.quantity
        if held[x.symbol] < 0:
            out += [replace(x, quantity=held[x.symbol])] * (not same(held[x.symbol], ZERO))
            held[x.symbol] = ZERO
    return out


def _paid(x):
    return x.cost if isinstance(x, Lot) else -x.amount


def _left(engine, key, lots, trades, splits, dividends):
    """What the app would have saved after these documents: security -> [purchase, its day in the list, shares left, their price, what they can still deduct or None without an
    exchange rate]. And the short positions that are still open: security -> sales, each with the shares still to buy back."""
    of, found, short = [*lots, *trades], defaultdict(list), defaultdict(list)
    ids = lambda security: dict(symbol=security, isin=security)
    tagged = [replace(x, source=f"{x.source}{TAG}{n}", **ids(key(x))) for n, x in enumerate(of)]
    place = lambda source: int(source.split(TAG)[1])
    pairs = lambda s: ((k, k) for k in key.ends(s))
    rows, sold = engine.left(Records(lots=tagged[:len(lots)], earlier=tagged[len(lots):], splits=[replace(s, **dict(zip(("old", "new"), pairs(s), strict=True))) for s in splits],
                                     dividends=[replace(d, **ids(key(d))) for d in dividends]))
    for r in rows:
        found[r["isin"] or r["symbol"]].append((of[place(r["source"])], r["acquired"], r["quantity"], r["cost"], r["deductible"]))
    for t, quantity, security in sold:
        t = _after(of[place(t.source)], splits, key)      # under the ticker and ISIN that it had when these documents end. A newer one would look like another security.
        short[security].append(replace(t, quantity=-quantity, amount=t.amount * quantity / -t.quantity, interest=t.interest * quantity / -t.quantity, role="open"))
    return found, short


# The file can come from a return with another choice of the day: the day in the engine's own list, the trade day, or the day when it was settled.
LISTED_ON = lambda x, day: day, lambda x, _: min(_days(x)), lambda x, _: max(_days(x))


def _dearer(own, left, listed_on):
    """The days whose price in the file doesn't fit the documents, if `listed_on` says under which day the file lists a purchase: [(day, number, paid, currency, the price by the documents, its currency)]."""
    out = []
    for day in sorted({x.acquired for x in own}):
        here, there = [x for x in own if x.acquired == day], [x for x in left if day == listed_on(*x[:2])]
        q, paid, held, cost = sum(x.quantity for x in here), sum(x.cost for x in here), sum(x[2] for x in there), sum(x[3] for x in there)
        near = held and any(abs(x - paid) <= max(paid / 100, Decimal("0.05")) for x in (cost / held * q, cost))     # a split that no document shows leaves the whole price as it was
        if held and not (near and {x.currency for x in here} == {x[0].currency for x in there}):
            out.append((day, q, paid, here[0].currency, cost / held * q, there[0][0].currency))
    return out


def _same_list(left, own):
    """If the documents lead to exactly the purchases that the saved file lists of one security: the entry of LISTED_ON that shows it. Otherwise nothing."""
    def by_day(rows):
        found = defaultdict(lambda: [ZERO, ZERO])
        for day, quantity, cost in rows:
            found[day] = [found[day][0] + quantity, found[day][1] + cost]
        return found
    listed = by_day(((x.acquired, x.currency), x.quantity, x.cost) for x in own)
    for day in LISTED_ON:
        found = by_day(((day(x, listed_on), x.currency), quantity, cost) for x, listed_on, quantity, cost, _ in left)
        if found.keys() == listed.keys() and all(abs(q - listed[d][0]) <= Decimal("0.001") and abs(cost - listed[d][1]) <= Decimal("0.05") for d, (q, cost) in found.items()):
            return day
    return None


def _by_day(own):
    """The lines of one day and currency as one."""
    days = {}
    for x in own:
        it = days.get((x.acquired, x.currency))
        days[x.acquired, x.currency] = replace(it, quantity=it.quantity + x.quantity, cost=it.cost + x.cost) if it else x
    return [*days.values()]


def _no_parts(own, bought):
    """The lines of the file that can't be purchases in the documents or parts of them, for the same price: [(line, what _no_part says)]. The lines of one day count together first, because
    each can look right while they are more than was bought that day."""
    days = _by_day(own)
    whole = [(x, found) for x in days if (found := _no_part(x, bought))]
    return whole + [(x, found) for x in own if x not in days and x.acquired not in {y.acquired for y, _ in whole} and (found := _no_part(x, bought))]


def _no_part(x, bought):
    """Why such a line isn't a part of what was bought that day: (the number of shares, or nothing, and the price for the shares of the line), as the documents show them. Nothing if it can be one."""
    there, near = [y for y in bought if x.acquired in _days(y) and x.currency == y.currency], max(x.cost / 100, Decimal("0.05"))
    prices, number = [_paid(y) / y.quantity * x.quantity for y in there], sum((y.quantity for y in there), ZERO)
    if not prices or x.quantity > number + Decimal("0.001"):
        return number, None
    if x.quantity >= number - Decimal("0.001"):         # all of that day
        prices = [sum(map(_paid, there), ZERO)]
    nearest = min(max(x.cost, min(prices)), max(prices))
    return None if abs(nearest - x.cost) <= near else (None, nearest)


def _explains(left, own, engine, bought):
    """If the documents lead to what the file says. With the average price only the number of shares and what they can still deduct count for the tax. Which purchases
    are left can differ, because an earlier return can have made the other choice about that."""
    if not _same_list(left, own) and (engine.choices["lots"] == "fifo" or not (own and _same_number(left, own) and not _no_parts(own, bought))):
        return False
    other = _other_sums(left, own, engine)
    return not engine.hides_purchases if other is None else not other


def _gone(own, bought):
    """How many shares the lines of the file lack themselves, compared with what was bought on their days. A purchase that the file doesn't have at all isn't counted, because it can be one that the return didn't know."""
    gone = ZERO
    for x in _by_day(own):
        there = [y.quantity for y in bought if x.acquired in _days(y)]
        if not any(abs(x.quantity - q) <= Decimal("0.001") for q in [*there, *(sum(there) - q for q in there)]):          # then a whole purchase of that day is missing
            gone += max(sum(there) - x.quantity, ZERO)
    return gone


def _same_number(left, own):
    return abs(sum((x[2] for x in left), ZERO) - sum((x.quantity for x in own), ZERO)) <= Decimal("0.001")


def _other_sums(left, own, engine):
    """Where the file and the documents differ in what later sales can still deduct: [(day of the purchases, by the file, by the documents)]. With the average price the day is
    None, because only the sum counts. With the oldest first each purchase has its own price, so the two need the same list. None if a rate is missing."""
    day, found = _same_list(left, own) if engine.choices["lots"] == "fifo" else None, defaultdict(lambda: [ZERO, ZERO])
    try:
        for x in own:
            found[x.acquired if day else None][0] += engine.money(x.cost if x.deductible is None else x.deductible, x.deductible_currency or x.currency, x.acquired)
    except MissingRate:
        return None
    for x, listed_on, _, _, deducts in left:
        if deducts is None:
            return None
        found[day(x, listed_on) if day else None][1] += deducts
    return [(on, saved, shown) for on, (saved, shown) in found.items() if abs(shown - saved) > max(saved / 1000, Decimal("0.05"))]


def _after(x, splits, key):
    """A purchase in the shares that it became in these splits."""
    for s in sorted(splits, key=lambda s: s.day):
        if (x.acquired if isinstance(x, Lot) else x.traded) <= s.day and key(x) == key.ends(s)[0]:
            x = replace(x, symbol=s.new[1], isin=s.new[0] or key.isin(key.ends(s)[1]), quantity=x.quantity * s.new_for / s.old_for)
    return x


def _not_saved(typed, saved, key):
    """The purchases that you typed in which the saved file doesn't show. It can have less of a purchase, because sales took a part."""
    groups, there, out = defaultdict(list), defaultdict(list), []
    for rows, found in ((typed, groups), (saved, there)):
        for x in rows:
            found[key(x), x.acquired].append(x)
    amounts = lambda rows: (sum((x.quantity for x in rows), ZERO), sum((x.cost for x in rows), ZERO), {x.currency for x in rows})
    whole = lambda x, y: amounts([x]) == amounts([y])
    part = lambda x, y: (x.source == y.source and x.currency == y.currency and y.quantity <= x.quantity
                         and abs(x.cost / x.quantity * y.quantity - y.cost) <= max(y.cost / 100, Decimal("0.01")))
    split = lambda x, y: x.source == y.source and (x.cost, x.currency) == (y.cost, y.currency)
    for k, own in groups.items():
        if amounts(own) == amounts(there[k]):
            continue
        for fits in (whole, part, split):
            for x in list(own):
                if (y := next((y for y in there[k] if fits(x, y)), None)) is not None:
                    own.remove(x)
                    there[k].remove(y)
        out += own
    return out


def gaps(covered, listed, year):
    """Years without statements between the first one on file and this year."""
    for name in sorted({p for p, _ in covered}):
        years = {y for p, y in covered if p == name}
        if gap := [str(y) for y in range(min(years), year) if y not in years]:
            yield f"No {name} statement of {', '.join(gap)} is on file, but there are older ones. Add {'it' if len(gap) == 1 else 'them'}, or purchases and sales of {'that year' if len(gap) == 1 else 'those years'} are missing."
    if listed and (until := (LIST.fullmatch(listed[1]) or [None] * 3)[2]):
        yield f"{listed[1]} was made from a statement that ends on {until}. If you bought or sold shares between that day and the end of {listed[0] - 1}, it is wrong. Make the return for {listed[0] - 1} again with a statement of the whole year, and use the new file."
    if listed and (gap := [str(y) for y in range(listed[0], year) if y not in {y for _, y in covered}]):
        yield f"{listed[1]} says what you owned when {listed[0]} began. Add the statements of {', '.join(gap)}, or purchases and sales since then are missing."


def merge(records, parts, entered, listed, year, engine, answers=None):
    """Adds to `records` what the year starts with, each purchase once.

    parts: what each document of an earlier year shows. entered: (name, rows, rows to count in any case) of each file with purchases that you typed in, the oldest first.
    listed: (year, file name, purchases) of the file that the app saved with an earlier return, or None. It holds what was left when
    `year` began, so documents from before that year add nothing to its securities.
    engine: works out what the app would have saved from the documents, with your choices.
    answers: which securities you said are the same share, see Securities.
    """
    questions, new_year = [], date(year, 1, 1)
    if listed:              # a purchase in it can have a later day, if trades count when they are settled
        last = date(listed[0], 1, 15) if engine.choices["rate_date"] == "settled" else date(listed[0] - 1, 12, 31)
        listed = *listed[:2], [replace(x, owned=date(listed[0], 1, 1) - timedelta(1)) for x in listed[2]]
        if late := [f"{x.symbol} of {x.acquired}" for x in listed[2] if x.acquired > last]:
            questions.append(Question(TOPIC, f"{listed[1]} says what you owned when {listed[0]} began, but it has {', '.join(late)}. The draft counts that as owned from the start. "
                                      f"If you bought it later, the prices in that file can be wrong. Add it to your own list of purchases, make the return for {listed[0] - 1} again, and use the new file.", listed[1]))
    typed = [x for _, rows, separate in entered for x in [*rows, *separate]]
    saved = [replace(x, acquired=x.owned) for x in listed[2]] if listed else []        # its ISINs are those of that day
    key = Securities(Records(earlier=[*records.earlier, *(t for p in parts for t in [*p.earlier, *p.trades])], trades=records.trades,
                             holdings=[*records.holdings], bonds=[*records.bonds], dividends=[d for p in [records, *parts] for d in p.dividends],
                             lots=[*records.lots, *(x for p in parts for x in p.lots), *typed, *saved],
                             splits=[s for p in [records, *parts] for s in p.splits], names={k: v for p in [*parts, records] for k, v in p.names.items()}), answers)

    trades, lots = defaultdict(lambda: defaultdict(list)), defaultdict(list)       # platform -> document -> trades, and document -> purchases
    for n, p in enumerate([records, *parts]):
        for t in [*p.earlier, *(p.trades if n else [])]:
            if t.traded < new_year and t.kind != "crypto":
                trades[t.platform][n, t.source].append(t)
        for x in p.lots:
            lots[n, _file(x.source)].append(x)
    row = lambda t: (key(t), t.kind, t.traded, t.quantity, t.amount, t.currency, t.sold)
    account = lambda n, source: [records, *parts][n].accounts.get(source, "")
    printed = [(account(n, s.source), s) for n, p in enumerate([records, *parts]) for s in p.splits if not n or s.day < new_year]
    splits, unsure = copies.split(printed, key)
    old = [t for found in trades.values() for t in _once(_seen_whole([*found.values()], splits, key, questions), row, lambda t: t.traded, questions, [account(*k) for k in found])]
    row = lambda x: (key(x), x.acquired, x.quantity, x.cost, x.currency, x.source[len(_file(x.source)):])
    lots = _once(list(lots.values()), row, lambda x: x.acquired, questions)
    trades, splits, moved = in_new_shares([*old, *records.trades], splits, key)
    trades = [_as_bought(t, splits, key) for t in trades]
    old, records.trades = _entered_whole(trades[:len(old)], entered, listed, splits, key, questions), trades[len(old):]
    questions += unsure + moved

    for t in old:
        if t.used and t.kind != "option":
            records.handed[t.link] = records.handed.get(t.link, ZERO) + abs(t.amount)
    traded, options_for = old, lambda shares, rows: {key(t) for t in rows if t.kind == "option" and t.link in {x.link for x in shares if x.used and x.kind != "option"}}

    on_file, shows, explained = [*lots, *old, *records.trades], defaultdict(list), set()
    for x in _bought(on_file):
        shows[key(x)].append(x)
    on = lambda rows, day: [x for x in rows if day == (x.acquired if isinstance(x, Lot) else x.traded)] or [x for x in rows if day in _days(x)]
    if listed:
        start, name, rows = listed
        begin, listed_lots = date(start, 1, 1), defaultdict(list)
        for x in rows:
            listed_lots[key(x)].append(x)
        over = defaultdict(list)
        shown = open_at(old, lots, splits, key, begin, over, whole_day=True)
        # Purchases that you typed in, or that only the file shows, help to see how many shares there were at each sale.
        extra = _once([separate + [x for x in found if not on(shows[key(x)], x.acquired)] for _, found, separate in entered], lambda x: (key(x), x.acquired, x.quantity, x.cost, x.currency), lambda x: x.acquired, [])
        past, became = [s for s in splits if s.day < begin], defaultdict(list)      # security when the year of the file began -> its purchases in the documents
        for x in _bought([*lots, *old]):
            became[key(_after(x, past, key))].append(x)
        typed_days = {(key(_after(x, past, key)), x.acquired) for x in extra}
        only_there = [replace(x, deductible=None) for x in rows if (key(x), x.acquired) not in typed_days and not on(became[key(x)], x.acquired)]
        everything = open_at(old, [*lots, *extra, *only_there], splits, key, begin, whole_day=engine.choices["same_day"] == "date")
        over = {key(_after(t, past, key)) for found in over.values() for t in found}
        payments = [d for p in parts for d in p.dividends if d.paid < begin]
        leaves = lambda more, payments, sold=old: _left(engine, key, [x for x in [*lots, *more] if x.acquired < begin], [t for t in sold if t.traded < begin], past, payments)
        (alone, _), (together, short) = (leaves(more, payments) for more in ([], [*extra, *only_there]))
        bought = lambda security, *more: [_after(x, past, key) for x in [*became[security], *(x for x in more if key(_after(x, past, key)) == security)]]
        explained = {security for security in {*listed_lots, *shown, *together, *(key(_after(x, past, key)) for x in extra)} if _explains(together[security], listed_lots.get(security, []), engine, bought(security, *extra, *only_there))}
        unsaved = {key(x) for x in _not_saved([_after(x, past, key) for _, found, separate in entered for x in [*found, *separate] if x.acquired < begin], rows, key)}      # their lines are named below
        same_lists = {security for security, own in listed_lots.items() if _same_list(together[security], own)}
        # A liquidating payment has a question of its own, because the return that the list comes from can have counted it or not.
        paid_back = {key(d) for d in payments if d.liquidating} if engine.choices["liquidating_payment"] == "liquidation" else set()
        unpaid = leaves([*extra, *only_there], [])[0] if paid_back else {}
        by_itself = lambda security: security in same_lists and not engine.hides_purchases         # typed lines and all, the list is what the files lead to
        for security, own in listed_lots.items():
            if security in explained or _explains(alone[security], own, engine, bought(security)):
                continue
            days, symbol, total = {x.acquired for x in own}, own[-1].symbol, sum((x.quantity for x in own), ZERO)
            in_documents = lambda rows: [x for x in rows if not any(x is y for y in [*extra, *only_there])]
            unknown = [x for x in in_documents([x for x, *_ in together[security]]) if not _days(x) & days]
            used_up = [x for x in in_documents(_bought(everything.get(security, (ZERO, []))[1])) if not _days(x) & days] if engine.hides_purchases else []
            payouts = [t for t in old if t.bought_back and t.traded < begin and key(t) == security]
            paid_on = ", ".join(sorted({f"{t.traded}{' or before' * t.unseen}" for t in payouts}))
            taxed = {t.in_payslip for t in payouts}
            asked, other = len(questions), None
            # With the same number of shares, nothing was left when an older sale had no purchase on file. So what the purchases since then can deduct doesn't depend on that sale.
            if (by_itself(security) or security not in unsaved) and not any(key(x) == security for x in only_there) \
                    and (security in same_lists and not engine.asks_about_average(own, key) if engine.choices["lots"] == "fifo" else _same_number(together[security], own)):
                other = _other_sums(together[security], own, engine)
                if other and security in paid_back:
                    without = {on: shown for on, _, shown in _other_sums(unpaid[security], own, engine) or ()}
                    other = [x for x in other if x[0] in without and not x[2] <= x[1] <= without[x[0]]]
            if unknown and not other:
                x = min(unknown, key=lambda x: (bool(getattr(x, "sold", None)), min(_days(x))))
                questions.append(Question(TOPIC, f"{_file(x.source)} shows a purchase of {symbol} on {min(_days(x))} that is not in {name}. The draft uses {name} and leaves that purchase out. "
                                          + (f"That is right if the {total.normalize():f} {symbol} in {name} are all that you had when {start} began, because the oldest shares can count as sold first. If you had more, add the others to {name}."
                                             if getattr(x, "sold", None) else f"If you still had some of these shares when {start} began, add them to {name}."), name))
            elif not unknown and security not in over and not _same_list(together[security], own) and days <= {d for x in became[security] for d in _days(x)}:
                held = sum((x[2] for x in alone[security]), ZERO)
                without_payouts = payouts and _same_list(leaves([], payments, [t for t in old if not t.bought_back])[0][security], own)        # then the prices fit too
                # If a line is missing, the days that are left can fit the trades and the settlements. The one with fewer wrong prices counts.
                read = [f for f in LISTED_ON if days <= {f(*x[:2]) for x in alone[security]}] or [lambda x, day: day if day in days else min(_days(x) & days, default=None)]
                dearer = min((_dearer(own, alone[security], f) for f in read), key=len) if not without_payouts else []
                for day, q, paid, currency, was, other in dearer:
                    questions.append(Question(TOPIC, f"{name} says that you paid {paid.normalize():f} {currency} for {q.normalize():f} {symbol} bought on {day}, but by the older documents it was "
                                              f"{cents(was).normalize():f} {other}. The draft uses {name}. Check which one is right.", name))
                if abs(held - total) > Decimal("0.0001"):
                    sold = -sum((t.quantity for t in old if t.quantity < 0 and t.traded < begin and key(t) == security), ZERO)
                    questions.append(Question(TOPIC, f"{name} has {total.normalize():f} {symbol}, but the older documents leave {held.normalize():f}. The draft uses {name}. "
                                              + (f"If the return it comes from was made without the units paid out on {paid_on}, make that return again with them, or this one lists too many units."
                                                 + " The gain belongs in the return of the year in which they were paid out." * (taxed == {False}) + " The gain belongs in the return of the year in which they were paid out, unless your employer taxed it with your salary." * (taxed not in ({True}, {False}))
                                                 + " If that isn't it, check if a purchase, a sale or an older statement is missing."
                                                 if payouts and total > held else "Check if a purchase, a sale or an older statement is missing.")
                                              + (" If you deleted lines with older purchases from your own file, that can explain it." if engine.oldest_first and 0 < total - held <= sold and not dearer and not payouts else ""), name))
            documented = bought(security, *extra)
            fits = _same_number(together[security], own)
            if payouts and asked == len(questions) and not (fits and _gone(own, documented) >= -sum(t.quantity for t in payouts) - Decimal("0.001")):          # a list without a payout can fit too, if its purchase was left out as well
                seen, older = any(t.unseen for t in payouts), any(min(_days(x)) <= t.traded for x in documented for t in payouts)
                questions.append(Question(TOPIC, f"{name} says what was left when {start} began, so the draft doesn't take off the units paid out on {paid_on} again. "
                                          "If the return it comes from was made without that payout, make that return again with it, or this one lists too many units."
                                          + " The gain belongs in the return of the year in which they were paid out." * (taxed == {False}) + " The gain belongs in the return of the year in which they were paid out, unless your employer taxed it with your salary." * (taxed not in ({True}, {False}))
                                          + " If it was made with it, you can delete that payout here." * (not older)
                                          + " If it was made with it, you can leave out that payout here, together with the older reports and purchases of these units." * (not seen and older and fits), name))
            if unknown or asked == len(questions):
                for x, (number, price) in ((x, found) for x, found in _no_parts(own, bought(security)) if found[0] != 0 and _no_part(x, bought(security, *extra))):
                    questions.append(Question(TOPIC, (f"{name} has {x.quantity.normalize():f} {symbol} bought on {x.acquired}, but the older documents show only {number.normalize():f}. " if price is None else
                                                      f"{name} says that you paid {x.cost.normalize():f} {x.currency} for {x.quantity.normalize():f} {symbol} bought on {x.acquired}, but by the older documents it was {cents(price).normalize():f} {x.currency}. ")
                                              + f"The draft uses {name}. Check which one is right.", name))
            if (used_up or other) and asked == len(questions):
                x = min(unknown or used_up, key=lambda x: min(_days(x)), default=None)
                hidden = "" if x is None else f"{_file(x.source)} shows a purchase of {symbol} on {min(_days(x))} that " + (f"is not in {name}. " if unknown else f"{name} doesn't list, because later sales used it up. It still counts for the average price. ")
                if other:
                    on, saved, left = max(other, key=lambda x: abs(x[1] - x[2]))
                    questions.append(Question(TOPIC, hidden + f"By {name}, {f'sales of the {symbol} bought on {on}' if on else f'later sales of {symbol}'} can still deduct {cents(saved)} {engine.rules['currency']}, but by the other files it's {cents(left)}. "
                                              f"The draft uses {name}. That is right if the return it comes from had other choices or more documents. If not, make that return again with all of these files, or the tax can be wrong.", name))
                else:
                    questions.append(Question(TOPIC, hidden + f"{name} already has that if the return it comes from was made with this document. If not, make that return again with it, or the tax can be wrong.", name))
        for security, (held, _, _) in shown.items():
            one = f"{key.symbol[security]} ({security})" if key.isin(security) else security
            if security not in listed_lots and security not in explained and held > 0 and not same(held, ZERO):
                questions.append(Question(TOPIC, f"{name} doesn't have {one}, but the older documents leave {round(held, 6).normalize():f} of them. "
                                          + (f"They also show more sold than bought, so the draft uses {name} and leaves them out. If you still owned them when {start} began, add them to {name}."
                                             if security in over else f"The draft counts them. If you had sold them all before {start}, a sale or an older statement is missing."), name))
        others = {id(x) for security, (_, events, _) in shown.items() if not (security in listed_lots or security in over or security in explained) for x in events}      # what became a listed security in a split is not among them
        # The file says nothing about shares that you sold short and still have to buy back.
        old = [*(t for security, sales in short.items() if security in listed_lots or security in over or security in explained for t in sales), *(t for t in old if t.traded >= begin or id(t) in others)]
        lots = [x for x in lots if x.acquired >= begin or id(x) in others]
        splits = [s for s in splits if s.day >= begin or id(s) in others]
        used = options_for([t for t in old if t.traded < begin], traded)           # nor what an option cost that was used for them
        old, lots = [t for t in old if key(t) not in used] + [t for t in traded if key(t) in used], lots + [x for x in rows if key(x) not in used]

    # A purchase that you entered and a document shows as well counts once. The document decides.
    coins = defaultdict(list)           # their file has every row since the first one, so no other document and no saved list says what the year starts with
    for t in records.earlier:
        if t.kind == "crypto":
            coins[t.source].append(t)
    coins = _once([*coins.values()], lambda t: (t.symbol, t.traded, t.quantity, t.amount, t.currency, t.reward), lambda t: t.traded, questions)
    known = defaultdict(list)
    for x in _bought([*lots, *old, *records.trades, *coins]):
        known[key(x)].append(x)
    apart, row = Counter(), lambda x: (key(x), x.acquired, x.quantity, x.cost, x.currency)
    for file, rows, separate in entered:
        if listed:                          # the saved file is complete for the time before
            lines = [(_after(x, past, key), x) for x in [*rows, *separate] if x.acquired < begin and not x.symbol.endswith(COIN)]
            lacks = _not_saved([now for now, _ in lines if key(now) not in explained and not by_itself(key(now))], listed[2], key)
            there, says = {(key(x), x.acquired) for x in listed[2]}, lambda rows: ", ".join(f"{x.symbol} of {x.acquired}" for x in rows)
            other = [x for now, x in lines if any(now is y for y in lacks) and (key(now), now.acquired) in there]
            if lacks := [x for now, x in lines if any(now is y for y in lacks)]:
                questions.append(Question(TOPIC, f"{listed[1]} says what was left of all your purchases when {listed[0]} began, so the draft doesn't count these lines of {file}: "
                                          f"{says(lacks)}. " + f"{listed[1]} has {says(other)} too, but with another number or another price. Check which one is right. " * bool(other) + "If they are in an earlier return, delete them from your file. "
                                          f"If one is new, add what was left of it to {listed[1]}.", file))
            rows, separate = ([x for x in found if x.acquired >= begin or x.symbol.endswith(COIN)] for found in (rows, separate))
        groups, new, seen = defaultdict(list), [], apart.copy()
        for x in separate:                  # a copy of the file can be in another folder as well
            if seen[row(x)] > 0:
                seen[row(x)] -= 1
            else:
                new.append(x)
        apart |= Counter(map(row, separate))
        for x in rows:
            groups[key(x), x.acquired].append(x)
        for (security, day), own in groups.items():
            there = on(known[security], day) or on(shows[security], day)
            if not there:
                new += own
                continue
            quantity, cost, shown, paid = (sum(map(f, x), ZERO) for x in (own, there) for f in (lambda x: x.quantity, _paid))
            fits = {x.currency for x in own} == {x.currency for x in there} and abs(cost / quantity - paid / shown) <= paid / shown / 100
            if not fits or quantity != shown:
                say = lambda q, c, x: f"{q.normalize():f} for {c.normalize():f} {x[0].currency}"
                questions.append(Question(TOPIC, f"{own[0].symbol} bought on {day}: you entered {say(quantity, cost, own)}, but {_file(there[0].source)} shows {say(shown, paid, there)}. "
                                          "The draft uses the document and leaves out your line. If yours is another purchase, add a column named separate with yes in that line.", own[0].source))
        for x in new:
            if not any(x is y for y in separate):       # those count next to everything else
                known[key(x)].append(x)
        lots += new

    over = defaultdict(list)
    needed = open_at(old, lots, splits, key, new_year, over, in_own_shares([*old, *records.trades], lots, splits, key)[0], whole_day=True)
    records.oversold += [t for found in over.values() for t in found if not listed or t.traded >= begin] + _more_than_bought(coins, [x for x in lots if x.symbol.endswith(COIN)])
    keep = {id(x) for _, rows, _ in needed.values() for x in rows}
    # A purchase that counts for an earlier sale only with the day of settlement: the engine needs all of that security, because the choice can change.
    sooner = {key(x) for x, _ in owned_sooner([*old, *records.trades], lots, splits, key)[1]}
    for _ in splits if sooner else ():
        sooner |= {k for s in splits if sooner & {*key.ends(s)} for k in key.ends(s)}
    keep |= {id(x) for x in [*old, *lots] if key(x) in sooner} | {id(s) for s in splits if key.ends(s)[0] in sooner}
    # What an option cost can count in the price of the shares that it was used for.
    used = options_for([t for t in old if id(t) in keep], old)
    keep |= {id(x) for x in [*old, *lots] if key(x) in used}
    records.earlier = coins + [t for t in old if id(t) in keep]
    records.lots = [x for x in lots if x.acquired >= new_year or id(x) in keep]
    records.splits = [s for s in splits if s.day >= new_year or id(s) in keep]
    questions += on_the_day(trades, records.splits, key, [s for _, s in printed], {k: v for p in [records, *parts] for k, v in p.accounts.items()}, {id(t) for t in [*records.earlier, *records.trades]})
    owned = {isin for isin in key.isins if needed.get(key.of("", isin), (0, []))[1]}
    for p in parts:
        for q in p.questions:
            isins = set(re.findall(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b", q.text))
            if q.topic in ("picture", "period") or q.topic == "corporate action" and (not isins or isins & owned):
                questions.append(q)
        for d in p.dividends:
            if d.liquidating and needed.get(key(d), (0, []))[1]:
                questions.append(Question(TOPIC, f"{d.payer} paid {d.gross} {d.currency} on {d.paid}, and that can be a liquidation share. If you set the purchase price against it in that "
                                          "year's return, sales can't deduct that part again. The draft doesn't know about it.", d.source))
        records.covered += p.covered
    for rows in (records.trades, records.earlier, records.dividends):           # an ISIN that only another document shows
        rows[:] = [x if x.isin else replace(x, isin=key.isin(key(x))) for x in rows]
    records.key = key
    records.questions += [*key.questions(), *questions] + [Question(TOPIC, text) for text in gaps(records.covered, listed, year)]
    return records
