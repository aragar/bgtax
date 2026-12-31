"""The salary and the tax reliefs of a return: from the certificates of employers, or as you enter them. And the health contributions that you paid yourself."""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .model import Question

ZERO = Decimal(0)
USE = "Reliefs lower the tax (чл. 17), for example for children, a disability, voluntary insurance or donations."


def typed_reliefs(given):
    """The reliefs of the profile. A wrong name or value is refused, because a relief that is left out makes the tax too high."""
    try:
        if isinstance(given, dict) and set(given) <= {"amount", "paid_without_cash"} and type(given.get("paid_without_cash", False)) is bool and 0 <= Decimal(str(given.get("amount", 0))) < Decimal("Infinity"):
            return given
    except InvalidOperation:
        pass
    raise ValueError("Under [reliefs], write amount as a sum of 0 or more, and paid_without_cash as true or false")


def own_health(given):
    """What you paid for your own health insurance on sales and on interest and other income, as the form splits it and to the cent: {"sales": (advance, final), "income": (advance, final)}."""
    try:
        if isinstance(given, dict) and set(given) <= {f"{part}_{when}" for part in ("sales", "income") for when in ("advance", "final")} and all(0 <= Decimal(str(x)) < Decimal("Infinity") for x in given.values()):
            return {part: tuple(Decimal(str(given.get(f"{part}_{when}", 0))).quantize(Decimal("0.01"), ROUND_HALF_UP) for when in ("advance", "final")) for part in ("sales", "income")}
    except InvalidOperation:
        pass
    raise ValueError("Under [own_health], write sales_advance, sales_final, income_advance and income_final as sums of 0 or more")


# A disability, children, and children with disabilities: one amount for the whole year. The main employer has it in full (чл. 49, ал. 3), another one only what it used.
ONCE = {"7": "a disability", "13": "children", "14": "children with disabilities"}


def _same(one, other):
    """If two rows are for the same employer. A branch has four more digits. Without a number, the same three sums show it."""
    return one[0][:9] == other[0][:9] if one[0] and other[0] else one[1:] == other[1:]


def counted(found):
    """The certificates that count, and {file: the file of the main employer that already has it}. A main employer can list the salaries from the others (чл. 49, ал. 2)."""
    inside = {}
    for one in found:
        for other in found:
            if one is other or not (shared := [e for e in one.employers if any(_same(e, x) for x in other.employers)]):
                continue
            its, theirs = (all(any(_same(e, x) and e[1:] == x[1:] for x in b.employers) for e in a.employers) for a, b in ((one, other), (other, one)))
            if its and theirs:
                raise ValueError(f"{one.source} and {other.source} are for the same employer. Keep only one")
            if not (its or theirs):
                wrong = next((e for e in shared if e not in other.employers), shared[0])
                raise ValueError(f"{one.source} and {other.source} don't show the same sums for employer {wrong[0]}. Keep only the right one")
            if its:
                inside[one.source] = other.source
    return [x for x in found if x.source not in inside], inside


def reliefs(found):
    """({row: amount}, the rows that the main employer has in full and another one too)."""
    main, others = ([dict(x.reliefs) for x in found if x.main is of] for of in (True, False))
    out, twice = {}, []
    for row in sorted({k for x in found for k, _ in x.reliefs}, key=int):
        full, used = ([x[row] for x in some if row in x] for some in (main, others))
        out[row] = max(full) if row in ONCE and full else sum(full + used)
        if row in ONCE and full and len(full + used) > 1:
            twice.append(row)
    return out, twice


def together(found, profile, currency):
    """(employment, reliefs, questions): what the return counts, from the certificates that were read and from the profile."""
    given, asks = typed_reliefs(profile.get("reliefs", {})), []
    mine, inside = counted(found)
    names = ", ".join(x.source for x in found)
    say = lambda topic, text: asks.append(Question(topic, text, names))
    employment = profile.get("employment")
    if mine:
        base, withheld = sum((x.base for x in mine), ZERO), sum((x.withheld for x in mine), ZERO)
        typed = employment and tuple(Decimal(str(employment.get(k, 0))) for k in ("taxable", "tax_withheld"))
        if typed and any(typed) and typed != (base, withheld):
            say("employment", f"You entered a salary of {typed[0]:,.2f} {currency} and {typed[1]:,.2f} of tax withheld, but the certificate{'s say' if mine[1:] else ' says'} {base:,.2f} and {withheld:,.2f}. "
                              "The draft uses what you entered. Keep that only if it is the sum of all your employers.")
        else:
            employment = {"taxable": base, "tax_withheld": withheld, "certificates": [
                {"source": x.source, "employer": number, "income": income, "paid": paid, "base": income - paid, "tax": tax, "inside": ""} for x in mine for number, income, paid, tax in x.employers]
                + [{"source": x.source, "january": x.withheld - sum(e[3] for e in x.employers)} for x in mine if x.withheld != sum(e[3] for e in x.employers)]
                + [{"source": one, "inside": other} for one, other in inside.items()]}
        if found[1:] and any(not e[0] for x in found for e in x.employers):
            say("employment", "The app can't see the number of every employer in these certificates. A main employer can list the salaries from the others. The app sees that only if all the sums are the same: "
                + (" and ".join(f"it counts {one} as already in {other}" for one, other in inside.items()) if inside else "here it found none") + ". Check that each salary counts once.")
    elif employment is None:
        asks.append(Question("employment", "No salary is entered. If you had one, add it: your employer's certificate (служебна бележка) as a document. Or enter it under [employment] in profile.toml: the yearly base before reliefs, and the tax withheld."
                             + " If you had none and paid your own health insurance (чл. 40, ал. 5 от ЗЗО), those contributions can lower the tax. Enter them under [own_health] in profile.toml." * (not profile.get("own_health"))))
    each, twice = reliefs(found)
    less = sum(each.values(), ZERO)
    sum_of_all = "enter the sum of all from Appendix 10 under [reliefs] in profile.toml"
    if "amount" in given:
        if Decimal(str(given["amount"])) < less:
            say("reliefs", f"You entered {Decimal(str(given['amount'])):,.2f} {currency} of tax reliefs, but your employer already counted {less:,.2f}, so less tax was withheld. If you still use those, {sum_of_all}.")
    elif less:
        given = given | {"amount": less}
        say("reliefs", f"The draft takes off {less:,.2f} {currency} of tax reliefs that your employer already counted. They go in Appendix 10 of the return too. If you use others too, for example for donations, {sum_of_all}.")
    else:
        has = "Only the relief for paying without cash is entered, so the draft has no other" if given.get("paid_without_cash") else "No tax reliefs are entered, so the draft has none"
        asks.append(Question("reliefs", f"{has}. {USE} If you use any, enter their sum from Appendix 10 under [reliefs] in profile.toml"
                                        + (". Your employer's certificate has none." if mine else ", also if your employer already counted them: then less tax was withheld from your salary.") + " If you use none, enter 0."))
    if sum(bool(x.reliefs) for x in found) > 1:
        say("reliefs", "More than one employer counted tax reliefs. Each has a yearly limit, so check that their sum isn't above it."
                       + (f" The relief for {' and '.join(ONCE[row] for row in twice)} counts once, with the yearly amount from your main employer." if twice else ""))
    if gifts := sum((x.donations for x in found), ZERO):
        say("reliefs", f"Donations of {gifts:,.2f} {currency} were taken from your salary, and this employer counts no relief for them. If чл. 22 allows it, add them to your reliefs: {sum_of_all}.")
    return employment, given, asks


__all__ = ["together"]
