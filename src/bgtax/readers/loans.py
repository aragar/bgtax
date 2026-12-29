"""One-page yearly statements of Lendermarket, PeerBerry and Crowdestor. All of them are in euro."""
import re
from decimal import Decimal

from ..model import Gain, Income, Question, Records
from .pdf import UnreadableStatement, number, one

NUM = r"(-?\d[\d, ]*(?:\.[\d,]+)?)"       # a thousand can be printed as 1 000.00


def _whole_year(found, year, source):
    if not found or set(found.groups()) != {str(year)}:
        raise UnreadableStatement(f"{source} does not cover the whole of {year}")


def lendermarket(text, year, source):
    _whole_year(re.search(r"operations on Lendermarket from 0?1\.01\.(\d{4}) - 31\.12\.(\d{4})", text), year, source)
    r = Records()
    if re.search(r"^Interest income EUR", text, re.M):                      # the older layout
        if len(re.findall(r"^.*(?:EUR|€) ?-?\d.*$|^.*\d ?(?:EUR|€).*$", text, re.M)) != 2:                 # no total is printed, so nothing else may be there
            raise UnreadableStatement(f"{source}: there is a line the app doesn't know")
        interest, late = one(rf"^Interest income EUR {NUM}$", text, "Interest income"), None
        rewards = one(rf"^Campaign rewards EUR {NUM}$", text, "Campaign rewards")
    else:
        principal, interest, late, rewards = (one(rf"^- {label} {NUM} €", text, label) for label in
                                              ("Principal Amount", "Interest", "Late Payment Fees", "Campaign rewards and bonuses"))
        total = one(rf"^Payments Received {NUM} €", text, "Payments Received")
        if abs(principal + interest + late + rewards - total) > Decimal("0.02"):       # each part is rounded by itself
            raise UnreadableStatement(f"{source}: the parts do not add up to the printed total")
    r.income += [Income("Lendermarket", code, amount, "EUR", source) for code, amount in (("603", interest), ("late_fee", late), ("606", rewards)) if amount is not None]
    return r


def peerberry(text, year, source):
    _whole_year(re.search(r"period (?:starting|from) (\d{4})-01-01\s+(?:ending|to) (\d{4})-12-31", text), year, source)
    r = Records()
    r.income.append(Income("PeerBerry", "603", one(rf"^Income ?[–:-] {NUM} EUR", text, "Income"), "EUR", source))
    return r


def crowdestor(text, year, source):
    _whole_year(re.search(r"in the period from 01/01/(\d{4}) to 31/12/(\d{4})", text), year, source)
    parts = re.split(r"^(?:6\. )?Total income\b", text, maxsplit=1, flags=re.M)
    if len(parts) != 2:
        raise UnreadableStatement(f"{source}: Total income not found")
    # A figure stands next to its name or on the line below it. Newer reports number the lines.
    get = lambda name, part=parts[0]: one(rf"^(?:[\d.]+\. )?(?:{name})\s+{NUM} ?€?$", part, name)
    interest, back = get("Interest received"), get("Cashback/referrals?")
    gains = get("Profit(?: from secondary market)?") + get("Capital gains?")
    losses = abs(get("Loss(?: from secondary market)?")) + abs(get("Capital loss"))
    total = re.match(rf"\s+{NUM} ?€?$", parts[1], re.M)
    if not total or interest + back + gains - losses != number(total[1]):
        raise UnreadableStatement(f"{source}: the parts do not add up to the printed total")
    lost = get("Business capital loss") if "Business capital loss" in parts[0] else get("Capital loss", parts[1])
    r = Records()
    r.income += [Income("Crowdestor", "603", interest, "EUR", source), Income("Crowdestor", "606", back, "EUR", source)]
    if gains or losses:
        r.gains.append(Gain("Crowdestor", gains, losses, "EUR", source))
    if lost:
        r.questions.append(Question("write-offs", f"Crowdestor shows {abs(lost)} EUR of lost principal. It is not deducted, because the app has no rule that allows it.", source))
    return r
