"""One-page yearly statements of Lendermarket, PeerBerry, Crowdestor and Debitum. All of them are in euro."""
import re
from datetime import date
from decimal import Decimal

from ..model import Gain, Income, Question, Records
from .pdf import MONEY, UnreadableStatement, covers, none_negative, number, one, one_statement

NUM = r"(-?\d[\d, ]*(?:\.[\d,]+)?)"       # a thousand can be printed as 1 000.00

CURRENCY = r"(?:EUR|USD|GBP|[€$£])"

def _words(text):
    """A pattern for a heading. The line can break at any space."""
    return text.replace(" ", r"\s+")


DAY = r"(\d{1,2}[./]\d\d[./]\d{4}|\d{4}-\d\d-\d\d)"
LENDERMARKET = _words(f"operations on Lendermarket from {DAY} - {DAY}")
PEERBERRY = _words(f"period (?:starting|from) {DAY} (?:ending|to) {DAY}")
CROWDESTOR = _words(f"received the following income in the period from {DAY} to {DAY}")
DEBITUM = _words(rf"Report date from \(inclusive\): {DAY} Report date to \(inclusive\): {DAY}")
HEADING = LENDERMARKET + r"[. ]*\n(?:.*? generated on Lendermarket is:)?"
LABELS = (r"Account balance as of [\d/]{10}|Invested funds|Available funds|Total|(?:Deposits|Withdrawals)(?: (?:to|from) the investor account)?|Interest received|Business Secondary Market"
          r"|(?:Profit|Loss)(?: from secondary market)?|(?:Unreceived c|C)apital (?:gains?|loss)|Business capital loss|Wallet|Cashback/referrals?|Total income|\d(?:\.\d)?(?: \+ \d(?:\.\d)?)+ \+"
          r"|(?:Invested funds|Available funds|Total) [-\d., ]+")


def _day(text):
    """31.12.2026, 31/12/2026, 12/31/2026 or 2026-12-31."""
    a, b, c = map(int, re.split(r"[./-]", text))
    year, month, day = (a, b, c) if a > 31 else (c, a, b) if b > 12 else (c, b, a)
    try:
        return date(year, month, day)
    except ValueError:
        return None


def period(kind, text):
    """The first and last day of a statement, or None if it shows no period, several, or a day that doesn't exist."""
    found = {tuple(map(_day, pair)) for pair in re.findall({"lendermarket": LENDERMARKET, "peerberry": PEERBERRY, "crowdestor": CROWDESTOR, "debitum": DEBITUM}[kind], text)}
    return None if len(found) != 1 or any(None in pair for pair in found) else found.pop()


def _whole_year(kind, text, year, source, partial=False):
    if not (days := period(kind, text)) or not covers(*days, year, partial):
        raise UnreadableStatement(f"{source} does not cover the whole of {year}")


def _known(text, source, after, *lines):
    """Refuses a line with a figure that the app has no name for. It could be tax withheld or another kind of income.
    after: the end of the heading. The address and the numbers of the investor stand above it, but no amounts."""
    above, *_, below = re.split(after, text, maxsplit=1, flags=re.S)
    for line in [x for x in above.splitlines() if MONEY.search(x)] + [x for x in below.splitlines() if re.search(r"\d", x)]:
        if not any(re.fullmatch(x, line.strip()) for x in lines):
            _unknown(line, source)


def _unknown(line, source):
    raise UnreadableStatement(f"{source}: there is a line the app doesn't know: {line.strip()[:60]}")


def lendermarket(text, year, source, partial=False):
    _whole_year("lendermarket", text, year, source, partial)
    r = Records(lent=[("Lendermarket", source)])
    if re.search(r"^Interest income EUR", text, re.M):                      # the older layout
        _known(text, source, HEADING, rf"(?:Interest income|Campaign rewards) EUR {NUM}")
        interest, late = one(rf"^Interest income EUR {NUM}$", text, "Interest income"), None
        rewards = one(rf"^Campaign rewards EUR {NUM}$", text, "Campaign rewards")
    else:
        _known(text, source, HEADING, rf"(?:Account value|Available funds) as of [\d.]{{10}} {NUM} €", rf"(?:Deposits|Withdrawals|Invested funds|Payments Received) {NUM} €",
               rf"- (?:Principal Amount|Interest|Late Payment Fees|Campaign rewards and bonuses) {NUM} €")
        principal, interest, late, rewards = (one(rf"^- {label} {NUM} €$", text, label) for label in
                                              ("Principal Amount", "Interest", "Late Payment Fees", "Campaign rewards and bonuses"))
        total = one(rf"^Payments Received {NUM} €$", text, "Payments Received")
        if abs(principal + interest + late + rewards - total) > Decimal("0.02"):       # each part is rounded by itself
            raise UnreadableStatement(f"{source}: the parts do not add up to the printed total")
    none_negative((interest, late, rewards), source)
    r.income += [Income("Lendermarket", code, amount, "EUR", source) for code, amount in (("603", interest), ("late_fee", late), ("606", rewards)) if amount is not None]
    return r


def peerberry(text, year, source, partial=False):
    _whole_year("peerberry", text, year, source, partial)
    _known(text, source, PEERBERRY, rf"(?:Interest i|I)ncome ?[–:-] {NUM} EUR\.?", rf"Total balance on [\d-]{{10}} ?[–:-] {NUM} EUR\.?")
    interest = one(rf"^(?:Interest i|I)ncome ?[–:-] {NUM} EUR\.?$", text, "Income")
    if len(set(re.findall(r"^(?:Interest i|I)ncome\b", text, re.M))) > 1:
        raise UnreadableStatement(f"{source}: it shows both Income and Interest income")
    none_negative((interest,), source)
    r = Records(lent=[("PeerBerry", source)])
    r.income.append(Income("PeerBerry", "603", interest, "EUR", source))
    return r


def crowdestor(text, year, source, partial=False):
    _whole_year("crowdestor", text, year, source, partial)
    above, explained, money = "", False, rf"{CURRENCY}? ?{NUM} ?{CURRENCY}?\.?"
    before, *_, below = re.split(CROWDESTOR, text, maxsplit=1)
    for line in filter(MONEY.search, before.splitlines()):
        _unknown(line, source)
    for line in map(str.strip, below.splitlines()):
        if re.fullmatch(money, line):               # its name stands on the line above
            line = f"{above} {line}"
        label = re.fullmatch(rf"(?:\d[\d.]*\. )(.+?)(?: {money})?|(.*?) {money}", line)
        if re.fullmatch(r"[\d/]{10} \(€\) [\d/]{10} \(€\) Change \(€\)", line):      # the column names of the balances
            continue
        known = label and re.fullmatch(LABELS, label[1] or label[3])
        # The explanation of an item uses sums as examples. It runs over a few long lines and ends with a full stop. Without one, a long line with tax could hide in it.
        explained = bool(re.match(r"Applies to the secondary market transactions\. For example,", line, re.I) or explained and not above.endswith("."))
        if explained and known:
            raise UnreadableStatement(f"{source}: the app can't tell where the explanation of secondary market transactions ends")
        if not known and not (explained and len(line.split()) >= 6) and (label or re.search(r"\d", line)):
            _unknown(line, source)
        above = line
    parts = re.split(r"^(?:6\. )?Total income\b", text, maxsplit=1, flags=re.M)
    if len(parts) != 2:
        raise UnreadableStatement(f"{source}: Total income not found")
    # A figure stands next to its name or on the line below it. Newer reports number the lines.
    get = lambda name, part=parts[0]: one(rf"^(?:[\d.]+\. )?(?:{name})\s+{NUM} ?€?$", part, name)
    interest, back = get("Interest received"), get("Cashback/referrals?")
    profit, gain, capital = get("Profit(?: from secondary market)?"), get("Capital gains?"), abs(get("Capital loss"))
    none_negative((interest, back, profit, gain), source)
    gains, losses = profit + gain, abs(get("Loss(?: from secondary market)?"))
    total = re.match(rf"\s+{NUM} ?€?$", parts[1], re.M)
    if not total or interest + back + gains - losses - capital != number(total[1]):
        raise UnreadableStatement(f"{source}: the parts do not add up to the printed total")
    lost = get("Business capital loss") if "Business capital loss" in parts[0] else get("Capital loss", parts[1])
    r = Records(lent=[("Crowdestor", source)])
    r.income += [Income("Crowdestor", "603", interest, "EUR", source), Income("Crowdestor", "606", back, "EUR", source)]
    if gains or losses:
        r.gains.append(Gain("Crowdestor", gains, losses, "EUR", source))
    if capital:
        r.questions.append(Question("write-offs", f"Crowdestor shows {capital} EUR of capital loss. The app doesn't deduct it, because the statement doesn't say whether it comes "
                                    "from sold loans or is lost principal, which can't be deducted. If it comes from sold loans and you declare those under code 508, add it to the losses there.", source))
    if lost:
        r.questions.append(Question("write-offs", f"Crowdestor shows {abs(lost)} EUR of lost principal. It is not deducted, because the app has no rule that allows it.", source))
    return r


DEBITUM_LINES = {   # what its statement adds up, and if that comes in (1) or goes out (-1). New investments and the tax already have a minus
    "DEPOSITS during reporting period:": 1, "Other balance increases during reporting period:": 1, "New investments": 1, "Repaid principal": 1, "Paid interest": 1, "Paid penalty": 1,
    "Income tax withheld": 1, "Other balance decreases during reporting period:": -1, "WITHDRAWALS during reporting period:": -1}


def whole_lines(text):
    """Debitum's text with the one name in a line of its own that runs over two."""
    return re.sub(r"(?<=during reporting)\s+(?=period:)", " ", text)


def debitum(text, year, source, partial=False):
    """The layout is known only from public descriptions. It prints no currency, but Debitum has only euro: debitum.investments/faq/en/articles/9766709"""
    _whole_year("debitum", text, year, source, partial)
    one_statement("^ACCOUNT STATEMENT$", text, source)
    text, first, last = whole_lines(text), *period("debitum", text)
    label = lambda name: re.escape(name) + r"\*{0,2}"            # stars lead to the notes below
    _known(text, source, DEBITUM, *(rf"{label(name)} {NUM}" for name in DEBITUM_LINES), rf"Calculated \(accrued\) (?:interest|penalty)\*{{0,2}} {NUM}", rf"(?:Balance on|(?:Opening|Closing) Investments as at) {DAY} {NUM}",
           r"\D*Directive 2014/65/EU\D*")
    n = {name: one(rf"^{label(name)} {NUM}$", text, name) for name in DEBITUM_LINES}
    opened, closed, before, after = (one(rf"^{name} {day} {NUM}$", text, name) for name, day in (("Balance on", first), ("Balance on", last), ("Opening Investments as at", first), ("Closing Investments as at", last)))
    if abs(opened + sum(n[name] * sign for name, sign in DEBITUM_LINES.items()) - closed) > Decimal("0.05"):          # each figure is rounded by itself
        raise UnreadableStatement(f"{source}: the parts do not add up to the printed total")
    interest, penalty, tax, more, less = n["Paid interest"], n["Paid penalty"], -n["Income tax withheld"], n["Other balance increases during reporting period:"], n["Other balance decreases during reporting period:"]
    none_negative((interest, penalty, tax, more, less), source)
    r = Records(lent=[("Debitum", source)])
    ask = lambda topic, message: r.questions.append(Question(topic, message, source))
    ask("new file", "The app knows this file only from public descriptions, and nobody has compared a real one with it yet. Compare the interest and the tax in the draft with Debitum.")
    if tax and not interest + penalty:
        raise UnreadableStatement(f"{source}: it shows tax, but no interest")
    of_interest = (tax * interest / (interest + penalty)).quantize(Decimal("0.01")) if tax else tax
    if tax and penalty:
        ask("foreign tax", f"Debitum withheld {tax:.2f} EUR from {interest:.2f} EUR of interest and {penalty:.2f} EUR of penalties, and doesn't say how much from each. The draft divides it by their size.")
    # By its agreement it sells asset-backed securities and bonds, and it withholds under Latvian law.
    r.income += [Income("Debitum", code, amount, "EUR", source, **taxed) for code, amount, taxed in (
        ("notes", interest, dict(tax=of_interest, taxed=interest if tax else Decimal(0), country="LV")), ("late_fee", penalty, dict(tax=tax - of_interest, country="LV") if tax else {}), ("606", more, {})) if amount]
    if more:
        ask("other income", f"Debitum shows {more:.2f} EUR of other increases, and the draft enters them under code 606. Confirm what they are. A bonus is income, but a correction isn't.")
    if less:
        ask("write-offs", f"Debitum shows {less:.2f} EUR of other decreases. They are not deducted. Check at Debitum what they are.")
    if abs(gap := after - (before - n["New investments"] - n["Repaid principal"])) > Decimal("0.02"):
        ask("write-offs", f"Your investments at Debitum are {abs(gap):.2f} EUR {'higher' if gap > 0 else 'lower'} than your purchases and repayments explain. The draft leaves this out. Check at Debitum if you lost money or sold something.")
    return r
