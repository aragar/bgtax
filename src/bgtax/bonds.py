"""The interest that came with the price of a bond. A statement prints it in another table than the trade, and that table can be in another file."""
from dataclasses import replace


def with_prices(parts):
    """Gives each trade in a bond the interest that came with its price. parts: the Records of some documents. Interest that fits no trade stays income."""
    trades = [(found, n) for found in parts for n, t in enumerate(found.trades) if t.kind == "bond" and not t.repaid]
    for found in parts:
        rest = []
        for x in found.income:
            own = [(p, n, t) for p, n in trades for t in (p.trades[n],) if (t.platform, t.traded, t.currency, t.quantity < 0) == (x.platform, x.on, x.currency, x.amount > 0)
                   and (t.symbol == x.symbol or x.isin and t.isin == x.isin)] if x.code == "bond_price" else []
            if not own:
                rest.append(x)
            for p, n, t in own:         # each trade gets its part
                p.trades[n] = replace(t, interest=t.interest + x.amount * t.quantity / sum(t.quantity for *_, t in own))
        found.income = rest
