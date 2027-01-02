"""The review screen: the draft as a page on this computer, with forms to settle its questions.

Only this computer can open it. The address holds a random key, and nothing is loaded from elsewhere.
"""
import json
import secrets
import webbrowser
from decimal import Decimal
from html import escape as e
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import groupby
from urllib.parse import parse_qs

from . import example, guide, listed, report, withheld, workbooks
from .engine import COUNTRY, FREE, LOOK_UP, ZERO, asks_market, cents, markets, named_markets, place_id, sale_id, segments, venue_status
from .filed import NONE

HEADERS = {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "Referrer-Policy": "same-origin", "X-Frame-Options": "DENY",
           "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"}


GROUPS = {   # question topic: (title, what to do)
    "missing purchase": ("Missing purchases", "Until you add them, their cost counts as zero."),
    "typed day": ("Purchases that you typed in", "Their day decides which sales they cover."),
    "amundi": ("Employee plan", "Payouts are not in the subscription reports."),
    "units gone": ("Units that left your employee plan", "The gain is taxed once: with your salary, or here."),
    "payout day": ("Units that left your employee plan", "The gain is taxed once: with your salary, or here."),
    "payslip": ("Payouts of the employee plan", "Were they taxed with your salary?"),
    "holding": ("Holdings that don't add up", "Add the missing purchases."),
    "earlier years": ("Purchases from earlier years", "Two sources disagree, or a year is missing."),
    "filed return": ("Shares from last year's return", "It lists no names, so check what the app suggests."),
    "broker": ("Where you bought your shares", "With the oldest first, a sale takes the shares of its own broker."),
    "short sale": ("Short sales and written options", "Check these. The figures can be wrong."),
    "market": ("Markets to confirm", "A sale is tax-free only on a regulated market or a growth market."),
    "tax-free": ("Sales you marked as tax-free", "Write down what proves it."),
    "market report": ("Trade Confirmation Report", "It can lower the tax."),
    "crypto": ("Crypto", "Your file doesn't say all that the tax depends on."),
    "transfer": ("Shares moved between accounts", "Moving them is not a sale."),
    "copy": ("Files that show the same", "They count once."),
    "two accounts": ("Two files of one platform", "Both count. That is right only for two accounts."),
    "entered twice": ("Amounts that may be there twice", "Both count. Delete one if it is the same."),
    "corporate action": ("Splits and spin-offs", "Check these, and enter new purchases by hand."),
    "missing days": ("Statements that end early", "Something is missing at the end of the year."),
    "not_recognised": ("Files not used", "Nothing from them is in the draft."),
    "dividend tax": ("Foreign tax on dividends", "Enter a rate, the amounts, or 0 if there was none."),
    "employment": ("Salary", "Copy it from your employer's certificate."),
    "reliefs": ("Tax reliefs", "They lower the tax."),
    **dict.fromkeys(("own health", "own health, sales", "own health, income"), ("Your own health insurance", "What you entered lowers the tax.")),
    "country": ("Where companies are registered", "The documents don't say it."),
    "same ticker": ("Shares with the same ticker", "Say if they are the same share."),
    "loans_given": ("Money you lent", "Above certain sums, the return asks for a list."),
    "missing file": ("Files still missing", "Nothing from them is in the draft."),
}
OTHER = ("Other things to check", "")
SOLD = {"taxable": "", "doubtful": ", taxed until confirmed", "exempt": ", tax-free", "unproven": ", tax-free, no proof yet", "not counted": ", not counted"}         # what is said about a sale, by its status

CSS = """:root{color-scheme:light dark;--bg:light-dark(#f3f4f1,#11161b);--card:light-dark(#fff,#1a2128);--ink:light-dark(#152019,#e8ecef);--soft:light-dark(#56635b,#9ba8b3);
--line:light-dark(#d5dbd3,#303a44);--go:light-dark(#1f6b3a,#a9dfb4);--on:light-dark(#fff,#0f2a17);--wait:light-dark(#7a5000,#f0b44c);--tint:light-dark(#fbf1dc,#33280f)}
*{box-sizing:border-box;min-width:0}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,"Segoe UI",sans-serif}
main{max-width:880px;margin:auto;padding:0 16px 48px}h1,h2,h3,p{margin:0}h2{font-size:18px;margin:32px 0 12px}h3{font-size:16px;font-weight:600}
.top{position:sticky;top:0;z-index:2;background:var(--bg);padding:12px 0;display:flex;flex-wrap:wrap;gap:8px 24px;align-items:center}
.top h1{font-size:32px;line-height:1.2}.top form,.top>button{margin-left:auto}.left{flex:1 1 90px;color:var(--soft);font-size:14px}.left.open{color:var(--wait);font-weight:600}.left .track{max-width:240px;height:4px;margin-top:8px}
.mark{display:block;color:var(--wait);font-size:14px}mark{background:var(--tint);color:var(--wait);border-radius:8px;padding:0 4px}.track{height:6px;border-radius:8px;background:var(--line);overflow:hidden}.track i{display:block;height:100%;background:var(--go)}
button,input,select,textarea{font:inherit;min-height:44px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink);padding:8px 14px;max-width:100%}
button{cursor:pointer;font-weight:600}button.go{background:var(--go);color:var(--on);border-color:transparent}::placeholder{color:var(--soft);opacity:1}:focus-visible{outline:3px solid var(--wait);outline-offset:2px}
.msg{margin:12px 0;padding:12px 16px;border-radius:12px;background:color-mix(in srgb,var(--go) 9%,var(--card))}.warn{background:var(--tint)}small,.soft{color:var(--soft);font-size:14px}
.row{display:grid;grid-template-columns:minmax(90px,150px) 1fr auto;gap:12px;align-items:center;padding:8px 0;font-variant-numeric:tabular-nums}
.card,details.group,.sums{background:var(--card);border:1px solid var(--line);border-radius:12px;margin:12px 0;padding:12px 16px}
details.group+details.group,.kind+:is(.kind,.sums){margin-top:0;border-top-left-radius:0;border-top-right-radius:0}details.group:has(+details.group),.kind:has(+:is(.kind,.sums)){margin-bottom:0;border-bottom:0;border-bottom-left-radius:0;border-bottom-right-radius:0}
summary{cursor:pointer;padding:6px 0}.group>summary{display:flex;gap:12px;align-items:center;min-height:32px;padding:0}.group>summary h3{flex:1}.count{background:var(--tint);color:var(--wait);border-radius:12px;padding:0 12px;font-weight:600}
.q{border-top:1px solid var(--line);padding:12px 0;margin-top:12px}.q form{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.q input{flex:1;padding:8px 10px}.q input[name=proof]{flex:1 1 200px}.q textarea{flex:1 1 100%}.q ol{margin:0;padding-left:20px}
.answers{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0}.q .answers form{margin:0}.answers summary{min-height:44px;border-radius:8px;border:1px solid var(--line);background:var(--card);padding:8px 14px;font-weight:600;width:fit-content;list-style:none}
.answers button,.answers summary{min-width:72px;text-align:center}.answers [open]{flex-basis:100%}.answers [open]>summary{border:2px solid var(--go)}.answers p{margin:8px 0}.answers details form{display:inline-flex}
.pick{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,220px),1fr));gap:12px;margin:12px 0 8px}.pick form{display:grid}.pick button{text-align:left;font-weight:500;height:100%}
.pick button[aria-pressed=true]{border:2px solid var(--go);font-weight:700;background:color-mix(in srgb,var(--go) 7%,var(--card))}.pick b{display:block;font-size:14px;font-weight:600;color:var(--soft)}
.bar{display:grid;grid-template-columns:auto 1fr var(--wide);gap:10px;align-items:center;margin-top:6px;font-size:14px;font-weight:500;font-variant-numeric:tabular-nums}.bar>:last-child{text-align:right}.more{display:block;margin-top:6px;font-weight:500}
.kind>summary{display:grid}.kind .row{padding:0;grid-template-columns:minmax(90px,150px) 1fr minmax(64px,auto) 10px}.kind .row>b{text-align:right}.group>summary::after{content:"";width:8px;height:8px;margin-right:2px;border:solid var(--soft);border-width:0 2px 2px 0;transform:rotate(45deg) translate(-2px,-2px)}.group[open]>summary::after{transform:rotate(-135deg) translate(-2px,-2px)}
.sides{display:flex;justify-content:space-between;gap:12px;align-items:baseline}.kind h4{font-size:14px;margin:16px 0 0;color:var(--soft)}.kind[open]>summary{padding-bottom:8px}
.item{display:flex;gap:12px;justify-content:space-between;align-items:center;border-top:1px solid var(--line);padding:8px 0;font-variant-numeric:tabular-nums}:is(.kind,.sums) .item{padding-right:22px}.item span:first-child{overflow-wrap:anywhere}.item>:last-child{white-space:nowrap;flex:none}.sums .item:first-child{border:0}.sums .item:last-child{font-size:18px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}.n{text-align:right;font-variant-numeric:tabular-nums}
blockquote{margin:4px 0;padding-left:10px;border-left:3px solid var(--line)}a{color:inherit}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr));gap:8px;margin:10px 0}.two p{border:1px solid var(--line);border-radius:8px;padding:8px 14px;overflow-wrap:anywhere}
.q form.lines{display:grid;gap:10px}.lines label{display:grid;grid-template-columns:1fr 1fr;gap:4px 14px;align-items:center;border-top:1px solid var(--line);padding-top:10px}.lines button{justify-self:start}.day{white-space:nowrap}
@media(max-width:560px){.lines label{grid-template-columns:1fr}.row{grid-template-columns:1fr auto}.row .track{grid-column:1/-1;grid-row:2}.row{gap:2px 12px}.kind .row{grid-template-columns:1fr auto 10px}.left{flex-basis:100%;order:1}.left .track{max-width:none}}"""


def _form(action, hidden, inside, button, attrs=""):
    fields = "".join(f"<input type=hidden name='{e(k)}' value='{e(v)}'>" for k, v in hidden.items())
    return f"<form method=post><input type=hidden name=action value={action}>{fields}{inside}<button {attrs}>{button}</button></form>"


def _tax(x, value=""):
    """The field for the foreign tax on the dividends of one symbol."""
    return _form("foreign_tax", {"dividends": f"{x.symbol}|{x.paid}"}, f"<input name=value value='{e(value)}' required aria-label='Foreign tax on {e(x.symbol)}' placeholder='{e(x.example)}'>", "Use")


def _mark(sale, why, proof, button, inside=""):
    """A sale that you mark as tax-free. Without `sale` and `why` the fields for them are in `inside`."""
    return _form("free", ({"sale": sale} if sale else {}) | ({"value": why} if why is not None else {}), inside + ("" if proof is None else
                 f"<input name=proof value='{e(proof)}' aria-label='What proves it' placeholder='What proves it'>"), button)


def _share(one, two, value, button):
    return _form("share", {"one": one, "two": two, "value": value}, "", button)


def _filed(filed):
    """All lines of the filed return in one form, with the share that the app suggests already picked."""
    rows, names, places = [], sorted(filed.offered, key=lambda k: (filed.offered[k], k)), filed.by_country
    alone = {c.lines[0]: c.says for c in places if len(c.lines) == 1}               # one line for a whole country has what the documents say about it
    hint = "Add the statements from when you bought them, or type in each purchase."
    for x in filed.lines:
        m = filed.matches[x]
        picked = (filed.said[x] or NONE) if x in filed.said else m.fits[0] if m.sure else ""
        pick = lambda value, text: f"<option value='{e(value)}'{' selected' if value == picked else ''}>{e(text)}</option>"
        options = pick("", "Choose") + "".join(pick(k, filed.name(k) + " fits" * (k in m.fits)) for k in [*m.fits, *(k for k in names if k not in m.fits)]) + pick(NONE, "Don't use this line")
        shown, compared = filed.only_compare or x in filed.on_file and x not in filed.said, alone.get(x, "")
        says = [f"It {filed.says(x)}."] * (not (compared and (m.together or shown))) + [compared] + ([] if filed.only_compare else ["The draft takes these purchases." if compared else "Your documents show the purchases, and the draft takes those."] if shown else [hint] * bool(m.together and compared))
        rows.append(f"<label><span><b>{x.quantity.normalize():f} {'units' if x.name.startswith('Дялове') else 'shares'}</b>, {e(x.country)}, {cents(x.leva):,} лв.{' ✓' * (x in filed.on_file)}<br><small><span translate=no>{e(x.name)}</span>, {x.acquired}. {e(' '.join(filter(None, says)))}</small></span>"
                    + f"<select name='{e(x.id)}'>{options}</select>" * (not shown) + "</label>")
    compared = "".join(f"<p><b>{e(c.place)}{' ✓' * c.same}</b><br><small>{e(f'{c.head}. ' * bool(c.head) + c.says)}</small></p>" for c in places if len(c.lines) != 1)
    button = "<button class=go>Use these</button>" * any("<select" in row for row in rows)
    return f"{compared}<form method=post class=lines><input type=hidden name=action value=filed>{''.join(rows)}{button}</form>"


def _places(picked=""):
    return "<option value=''>Choose</option>" + "".join(f"<option value={code}{' selected' * (code == picked)}>{e(name)} ({code})</option>" for code, name in sorted(COUNTRY.items(), key=lambda x: x[1]))


LEI = "https://search.gleif.org/#/search/simpleSearch="           # the public register of companies with an LEI. It finds the company also by the ISIN of its ADR


def _registered(asked):
    """All companies whose country you have to say, in one form. asked: {security: (name, symbol, ISIN, the country that you entered, what the statement says)}"""
    look_up = lambda isin: f" <small><a href='{LEI}{e(isin)}' target=_blank rel='noopener noreferrer'>Look it up</a></small>" * bool(isin)
    rows = [f"<label><span><span translate=no><b>{e(name)}</b><br><small>{e(', '.join(dict.fromkeys(x for x in (symbol, isin) if x and x != name)))}</small></span>{look_up(isin)}</span><select name='{e(its)}' aria-label='{e(name)}'>{_places(code)}</select>{says}</label>"
            for its, (name, symbol, isin, code, says) in asked.items()]
    return f"<form method=post class=lines><input type=hidden name=action value=country>{''.join(rows)}<button>Use these</button></form>"


def _sold_on(asked, picked=None):
    """All sales whose market you have to say, in one form. asked: {place_id: (symbol, days)}"""
    rows = []
    for its, (symbol, days) in sorted(asked.items(), key=lambda x: (x[1][0], x[0])):
        options = "".join(f"<option{' selected' * (m == (picked or {}).get(its))}{' translate=no' * bool(segments(m))}>{e(m)}</option>" for m in named_markets())
        rows.append(f"<label><span><b translate=no>{e(symbol)}</b><br><small><span translate=no>{e(its.replace('|', ', '))}</span><br>{', '.join(f'<span class=day>{d}</span>' for d in days)}</small></span>"
                    f"<select name='{e(its)}' aria-label='{e(symbol)}'><option value=''>Not known</option>{options}</select></label>")
    return f"<form method=post class=lines><input type=hidden name=action value=sold_on>{''.join(rows)}<button>Use these</button></form>"


def _answers(q, words, button):
    """A button for each answer. One that leaves something to do opens and says what, with the button that leads there."""
    out = []
    for answer, then in q.answers:
        settle = lambda name: _form("settle", {"id": q.id, "note": answer}, "", name)
        out.append(f"<details><summary>{e(answer)}</summary><p>{e(words(then))}</p>{button}{settle('Done')}</details>" if then else settle(e(answer)))
    return f"<div class=answers>{''.join(out)}</div>"


def _same(symbol, two, key):
    """Two shares with one ticker, next to each other."""
    its = [f"<p><b>{e(one)}</b><br><small>{', '.join([*(report.name(x) for x in about), *(f'<span>{e(x)}</span>' for x in when)])}</small></p>" for one in two for about, when in [key.about(one)]]
    return f"{e(symbol)}: are these the same share?<div class=two>{''.join(its)}</div><div class=answers>{_share(*two, 'same', 'Same share')}{_share(*two, 'different', 'Different shares')}</div>"


def _withheld(asked):
    """All dividends whose foreign tax you have to say. The question stands once for each kind. asked: [(question, withheld.Asked)]"""
    kinds, out = {}, []
    for q, x in asked:
        kinds.setdefault(x.first.platform if x.first.says_none else x.first.isin.startswith("US"), []).append((q, x))
    for kind, found in kinds.items():
        says, where = (("How much foreign tax was withheld? The statement shows only what was left.", "The Revolut app shows the tax in the details of each dividend.") if kind is True else
                       ("Was foreign tax withheld?", "Compare this with the details of each dividend in the Revolut app. If it is what was left after foreign tax, enter that tax. If there was none, enter 0.") if kind is False else
                       ("Was foreign tax withheld? The file shows none.", f"Compare this with the {kind} app. If some was withheld, enter it. If there was none, enter 0."))
        add = " Or add Revolut's profit and loss statement as a CSV, which has the tax." if kind in (True, False) and not all(x.unclear for _, x in found) else ""
        out.append(f"<div class=q>{e(says)}<details class=more><summary>Where to find it</summary><p><small>{e(where)}{e(add)}</small></p></details></div>")
        for q, x in found:
            why = f"<details class=more><summary>Why the app still asks</summary><p><small>{e(x.unclear)}</small></p></details>" if x.unclear else ""
            out.append(f"<div class=q><b translate=no>{e(x.symbol)}</b> <small>{report.noted(q.source)}</small><br>{', '.join(f'<span class=day>{e(paid)}</span>' for paid in x.paid.split(', '))}{_tax(x)}{why}</div>")
    return "".join(out)


def _questions(result, add=None, key=None, filed=None, look_up="", too_new=False):
    groups, same = {}, key.questions() if key else {}
    words, says = report.on_the_page if add is not None else str, lambda its: f"<small>The statement names {e(COUNTRY[code])}.</small>" if (code := result.other_country.get(its)) in COUNTRY else ""
    for q in result.questions:
        groups.setdefault(GROUPS.get(q.topic, OTHER), []).append(q)
    out = []
    for (title, hint), found in sorted(groups.items(), key=lambda g: -len(g[1])):
        out.append(f"<details class=group><summary><h3>{title}</h3><span class=count>{len(found)}</span></summary><p class=soft>{hint}</p>")
        button = f"<button type=button data-step={to[0]}>{e(to[1])}</button>" if (to := (add or {}).get(found[0].topic)) else ""
        if not all(q.answers for q in found):
            out.append(button)
        if sum(x.elsewhere for x in result.unknown_tax.values()) > 1 and found[0].topic == "dividend tax":
            out.append(_form("foreign_tax", {"dividends": "elsewhere", "value": "0"}, "", "No tax was withheld outside the USA"))
        if found[0].topic == "market":
            out.append(look_up)
        if found[0].topic == "dividend tax":
            out.append(_withheld([(q, result.unknown_tax[q.id]) for q in found]))
            found = []
        for q in found:
            if filed and q == filed.asks:
                out.append(f"<div class=q>Which share is each line? Until you say so, the draft doesn't use it. <small>{report.noted(q.source)}</small>{_filed(filed)}</div>")
                continue
            if q.topic == "country":
                out.append(f"<div class=q>Choose the country where each company is registered. Appendix 8 asks for it, and for a dividend it can change the tax.{' “Look it up” opens the public register of companies. The link holds only the ISIN.' * any(x[2] for x in result.no_country.values())} <small>{report.noted(q.source)}</small>{report.explained(q, words)}{_registered({its: (*x[:3], '', says(its)) for its, x in result.no_country.items()})}</div>")
                continue
            if q.id in result.unknown_market:
                several = any(len(days) > 1 for _, days in result.unknown_market[q.id].values())
                out.append(f"<div class=q>The statement doesn't say where these were sold, so the draft taxes them. If you know the market, choose it.{' One answer counts for all days of a share. Leave it open if they were on different markets.' * several}"
                           f" <small>{report.noted(q.source)}</small>{report.explained(q, words)}{_sold_on(result.unknown_market[q.id])}</div>")
                continue
            if pair := same.get(q):
                out.append(f"<div class=q>{_same(pair[0], pair[1:], key)}{report.explained(q, words)}</div>")
                continue
            if q.answers:
                out.append(f"<div class=q>{e(words(q.text))} <small>{report.noted(q.source)}</small>{_answers(q, words, button)}{report.explained(q, words)}</div>")
                continue
            text = q.text.replace(LOOK_UP, "") if look_up and not too_new else q.text          # the link above says it for all of them
            out.append(f"<div class=q>{e(words(text))} <small>{report.noted(q.source)}</small>{report.explained(q, words)}" + (_mark(*result.unproven[q.id][:2], "", "Use") + _form("settle", {"id": q.id, "note": "No proof"}, "", "I have none") if q.id in result.unproven else
                       _form("settle", {"id": q.id},
                       "<input name=note aria-label='Note, if you want one' placeholder='Note, if you want one'>", "Settled")) + "</div>")
        out.append("</details>")
    return "".join(out)


def _owned(point, option):
    """The shares that an option leaves, purchase by purchase, as bars. Only of the first security, and of many purchases the two oldest and the two newest, where the options differ most. The table has them all."""
    purchases = point["lists"][0]["purchases"]
    shown = purchases if len(purchases) < 5 else purchases[:2] + purchases[-2:]
    left = lambda p, o: round((p["in"][o] or [ZERO])[0], 4).normalize()
    most, wide = max(left(p, o) for p in shown for o in p["in"]) or 1, max(len(f"{left(p, o):,f}") for p in shown for o in p["in"])         # the same for every option, so that the bars can be compared
    twice = len({p["acquired"] for p in shown}) < len(shown)         # on one day in two currencies
    rows = []
    for p in shown:
        q, name = f"{left(p, option):,f}", f"{p['acquired']} {p['currency'] if twice else ''}".strip()
        rows.append(f"<span class=bar role=img aria-label='Bought {name}, {q} left' style='--wide:{wide}ch'><span>{name}</span><span class=track><i style='width:{100 * left(p, option) / most:.0f}%'></i></span><span>{q}</span></span>")
    if shown is not purchases:
        rows.insert(2, f"<span class='soft more'>{len(purchases) - 4} more purchase{'s' if len(purchases) > 5 else ''}</span>")
    return "".join(rows)


def _choices(case, result):
    out, risks = [], report.risks(result, case.rules)
    for _, points in groupby(result.open_points, lambda p: p["name"]):          # a choice between three has a point for each of the other two
        points = {p["other"]: p for p in points}
        p = next(iter(points.values()))
        about = case.rules["choices"][p["name"]]
        buttons = ""
        for key, says in about["options"].items():
            if key != p["chosen"] and key not in points:          # it changes nothing in this draft
                continue
            used, change = key == p["chosen"], points[key]["tax_change"] if key in points else 0
            effect = "Used now" if used else "Tax not known" if change is None else f"{change:+} {result.currency} tax" if change else "Same tax"
            unsure = about.get("in_use", "not the advisable one") if key in about.get("warnings", {}) and not used else ""       # the one in use has the whole warning above
            said = ("Recommended. " if "recommended" in about else "Default. ") * (key == about.get("start", about["cautious"])) + (f"{unsure[:1].upper() + unsure[1:]}. " if unsure else "")
            by = ", ".join(s["supports"][key] for s in about.get("sources", []) if key in s.get("supports", {}))
            buttons += _form("choice", {"name": p["name"], "value": key}, "", f"{e(says[:1].upper() + says[1:])}<b>{said}{effect}</b>" + (f"<small style='font-weight:400'>Supported by {e(by)}</small>" if by else "") + (_owned(p, key) if p.get("lists") else ""),
                             f"aria-pressed={str(used).lower()}")
        sources = "".join(f"<li>{x}</li>" for x in report.others(about))
        intro, why = f"<p class=soft>{e(about['recommended'])}</p>" if "recommended" in about else "", ""
        if p.get("lists"):
            others = len(p["lists"]) - 1
            intro = f"<p class=soft>{e(report.effect(p, about))}</p><p style='margin-top:10px'>{e(p['lists'][0]['name'])}, shares left:</p>"
            why = f"<details><summary class=soft>Why, and what you paid{f', also for {others} other securities' if others > 1 else ', also for another security' if others else ''}</summary>{report.lists(p, about, result.currency)}</details>"
        out.append(f"<div class=card id={p['name']}><h3>{e(about['title'])}</h3>" + (f"<p class='msg warn'>{risks[p['name']]}</p>" if p["name"] in risks else "") + f"{intro}<div class=pick>{buttons}</div>{why}" +
                   (f"<details><summary class=soft>What others say</summary><ul class=soft>{sources}</ul></details>" if sources else "") + "</div>")
    return "".join(out)


def _waiting(result):
    """The sales that ESMA's register can settle."""
    return [s for s in result.sales if s.isin and segments(s.venue) and s.kind == "stock" and s.status == "doubtful" and s.listed is None and s.type_fits and "fund_payout" not in s.decisions]


def _unread(case, result):
    """{isin: segments} of the shares whose sales wait for ESMA's register, and can be looked up already."""
    on_markets = [s for s in result.sales if s.isin and segments(s.venue) and s.kind == "stock"]
    waiting = {s.isin for s in _waiting(result) if s.day + listed.WAIT <= case.today}
    return {isin: {m for s in on_markets if s.isin == isin for m in segments(s.venue)} for isin in waiting}


def _look_up(case, result):
    """One link to ESMA's register for all of them, and a field for what it shows."""
    if not (shares := _unread(case, result)):
        return ""
    some = f"{listed.AT_ONCE} of these {len(shares)} shares" if len(shares) > listed.AT_ONCE else f"these {len(shares)} shares" if len(shares) > 1 else "this share"
    text, steps = "", (f"<ol><li><a href='{e(listed.link(shares, case.today))}' target=_blank rel='noopener noreferrer'>Open ESMA's register for {some}</a></li><li>Copy the whole page.</li><li>Paste it here.</li></ol>"
                       "<small>The link holds the ISINs and today's date, and nothing about you. If ESMA's page shows an error, open the link again. In Firefox, click Raw Data before you copy.</small>")
    if case.mark == "example":
        text, steps = example.register(shares, case.today), "<p>In your own draft, a link here opens ESMA's register, and you paste what it shows. For the example it's already there.</p>"
    return f"<div class=q>{steps}" + _form("register", {}, f"<textarea name=value rows=3 required aria-label='What the register shows'>{e(text)}</textarea>", "Use", "class=go") + "</div>"


def _markets(case, result):
    """A segment for every sale on a market with segments that the app knows, and the markets that you entered."""
    names = {mic: m["name"] for mic, m in markets().items()}
    sales, chosen, said = {}, case.engine.answers, case.sold_on
    for s in result.sales:
        if s.isin and (segments(s.venue) and s.type_fits or chosen.get((s.isin, s.venue))) and s.kind == "stock":
            sales.setdefault((s.isin, s.venue), []).append(s)
    entered = {its: ([s.symbol for s in found][-1], sorted({s.day for s in found})) for its in said if (found := [s for s in result.sales if (place_id(s), s.venue) == (its, said[its])])}
    rows = []
    for (isin, venue), its in sorted(sales.items(), key=lambda x: x[0]):
        options = "<option value=''>Not confirmed</option>" + "".join(
            f"<option value={mic}{' selected' if chosen.get((isin, venue)) == mic else ''}>{mic}: {e(names[mic])}</option>" for mic in segments(venue))
        ways = {s.status for s in its}
        treated = {"exempt": "tax-free", "taxable": "taxed"}.get(its[0].status, "taxed until confirmed") if len(ways) == 1 else "not all tax-free" if "exempt" in ways else "taxed"
        seen = sorted({", ".join(s.listed) or "not listed" for s in its if s.listed is not None})
        rows.append(f"<div class=q><b translate=no>{e(its[-1].symbol)}</b> {e(venue)}, {treated} <small>{e(isin)}{'. ESMA: ' * bool(seen)}{' or '.join(seen)}</small>" +
                    _form("segment", {"isin": isin, "venue": venue}, f"<select name=value aria-label='Segment'>{options}</select>", "Use") + "</div>")
    return (f"<details class=group><summary><h3>Markets of your sales</h3><small>{len(rows) or len(entered) or ''}</small></summary><p class=soft>Pick a segment only if you know where the share was sold, or looked it up in ESMA's register (FIRDS) yourself: "
            "if all of these segments that it lists for the day of the sale are tax-free, or all are taxed, pick one of them. It counts for every sale of the share on that market, so pick none if that changed between two sales.</p>" + "".join(rows) + (f"<div class=q>The markets that you entered:{_sold_on(entered, said)}</div>" if entered else "") + "</details>") if rows or entered else ""


def markable(case):
    """{sale_id: what to call it} of each sale that you can mark as tax-free, because no market makes it so."""
    found, answers = {}, case.engine.answers
    for t in case.completed().trades:
        if t.quantity < 0 and t.role != "open" and not t.in_payslip and not t.unseen and venue_status(t, answers, case.engine.register)[0] != "exempt":
            found.setdefault(sale_id(t), []).append(t)
    return {k: f"{its[0].symbol}, {-sum(t.quantity for t in its).normalize():f} sold on {its[0].traded}{f' ({where})' if (where := its[0].venue or its[0].platform) else ''}"
            for k, its in sorted(found.items(), key=lambda x: (x[1][0].symbol, x[1][0].traded))}


def _free(case):
    """The sales that you marked as tax-free, to change them, and a way to mark one."""
    sales, marks = markable(case), {}
    for t in case.records.trades:
        if t.quantity < 0 and (said := case.engine.marked(t))[0]:
            marks[sale_id(t)] = said
    marks |= {k: v for k, v in case.review["free"].items() if v[0] and k not in marks}            # its statement is gone
    rows = [f"<div class=q><b>{e(sales.get(k) or ', '.join(k.split('|')[:2]))}</b><br>{e(FREE[why][1])}.{f' Proof: {report.name(proof)}' if proof else ' <mark>No proof yet</mark>'}" + _mark(k, "", None, "Undo") + "</div>" for k, (why, proof) in marks.items()]
    if left := {k: v for k, v in sales.items() if k not in marks}:
        pick = lambda field, label, of: f"<select name={field} required aria-label='{label}'><option value=''>{label}</option>" + "".join(f"<option value='{e(k)}'>{e(v)}</option>" for k, v in of.items()) + "</select>"
        rows.append("<div class=q>Mark a sale:" + _mark("", None, "", "Mark", pick("sale", "Which sale", left) + pick("value", "Why it is tax-free", {k: x[0] for k, x in FREE.items()})) + "</div>")
    return (f"<details class=group><summary><h3>Tax-free for another reason</h3><small>{len(marks) or ''}</small></summary><p class=soft>A statement doesn't say if a fund took its own units back, or if you inherited a share. "
            f"Mark such a sale here.</p>{''.join(rows)}</details>") if rows else ""


def _taxed_abroad(case, result):
    """The foreign tax that you entered, to change it."""
    typed, rows = case.profile.get("foreign_tax", {}), []
    for x, found in zip(withheld.asked(case.records.dividends), withheld.left(case.records.dividends).values(), strict=True):
        if x not in result.unknown_tax.values():
            if (says := case.review["foreign_tax"].get(f"{x.symbol}|{x.paid}", typed.get(x.symbol))) is None:          # a Bulgarian company: nobody asked
                continue
            rows.append(f"<div class=q><b translate=no>{e(x.symbol)}</b> {e(withheld.told(x.symbol, found, str(says)))}" + _tax(x, str(says)) + "</div>")
    return f"<details class=group><summary><h3>Foreign tax on dividends</h3><small>{len(rows) or ''}</small></summary>{''.join(rows)}</details>" if rows else ""


def _shares(case):
    """Which shares you said are the same, and a way to join two that no question asks about."""
    key = case.records.key
    known = {its: f"{symbol} ({its})" if key.isin(its) else its for symbol, its in sorted((symbol, its) for its, symbol in key.symbol.items())}
    rows = [f"<div class=q>{e(one)} and {e(two)}: {'the same share' if same else 'different shares'}" + _share(one, two, "", "Undo") + "</div>" for (one, two), same in case.answers.items()]
    if len(known) > 1:
        pick = lambda field, label: f"<select name={field} required aria-label='{label}'><option value=''>{label}</option>" + "".join(f"<option value='{e(k)}'>{e(v)}</option>" for k, v in known.items()) + "</select>"
        rows.append("<div class=q>If a share changed its ticker and its ISIN, join the two here." + _form("share", {"value": "same"}, pick("one", "Share") + pick("two", "Same as"), "Join") + "</div>")
    return f"<details class=group><summary><h3>Same share or not</h3><small>{len(case.answers) or ''}</small></summary>{''.join(rows)}</details>" if rows else ""


def _funds(case):
    """The funds that you own, to leave one out of the list of shares if it isn't a company."""
    key, about = case.records.key, case.rules["decisions"]["fund_units"]
    rows = {key(h): h.name for h in case.records.holdings if h.fund and h.quantity > 0}
    out = {*rows} & {key.now(x) for x in case.review["not_companies"]}
    row = lambda x, name: f"<div class=q><b translate=no>{e(name)}</b>{' Not on the list' * (x in out)}" + _form("fund", {"fund": x, "value": "" if x in out else "out"}, "", "Put it back on the list" if x in out else "Take it off the list") + "</div>"
    return (f"<details class=group><summary><h3>Funds that aren't companies</h3><small>{len(out) or ''}</small></summary><p class=soft>NAP says that their units don't have to be on the list of shares. The fund's prospectus says what it is. "
            f"A SICAV or a plc is a company. A French FCP or FCPE isn't. If you don't know, leave it on the list. Your tax stays the same. <a href='{e(about['url'])}'>The summary of the ruling.</a></p>{''.join(row(*x) for x in rows.items())}</details>") if rows else ""


def _companies(case, result):
    """{security: a record of it}, for what Appendix 8 lists."""
    return {case.records.key(x): x for x in [*case.records.dividends, *result.fund_dividends, *(h for h in case.records.holdings if h.quantity > 0)]}


def _countries(case, result):
    """The countries that you entered, to change them, and a way to enter one that no question asks about."""
    said, rows, others = case.countries, {}, {}
    for its, x in _companies(case, result).items():
        name = getattr(x, "payer", "") or getattr(x, "name", "") or x.symbol
        if its in said:
            rows[its] = name, x.symbol, x.isin, said[its], ""
        elif its not in result.no_country:
            others[its] = f"{name} ({x.symbol})" if name != x.symbol else name
    form = f"<div class=q>Pick another one to change it, or “Choose” to take it back.{_registered(rows)}</div>" if rows else ""
    if others:
        pick = "<option value=''>Company</option>" + "".join(f"<option value='{e(its)}' translate=no>{e(name)}</option>" for its, name in sorted(others.items(), key=lambda x: x[1]))
        form += "<div class=q>If you own an ADR and its name doesn't say so, enter the country of the company here." + _form("country", {}, f"<select name=company required aria-label='Company'>{pick}</select><select name=code required aria-label='Country'>{_places()}</select>", "Use") + "</div>"
    return f"<details class=group><summary><h3>Countries you entered</h3><small>{len(rows) or ''}</small></summary>{form}</details>" if form else ""


def _last_return(case, result):
    """What you said about the lines of the filed return, to change it."""
    if not case.filed or case.filed.asks in result.questions:
        return ""
    says = ("<p>The draft takes the purchases from the list that the app saved. This only compares the two.</p>" if case.filed.only_compare else
            "<p>Your documents show every purchase, so the draft doesn't need these lines.</p>" * case.filed.needless)
    return f"<details class=group><summary><h3>Shares from last year's return</h3><small>{len(case.filed.lines) or ''}</small></summary><div class=q>{says}{_filed(case.filed)}</div></details>"


def _came_from(case, result):
    """What each kind of income brings in tax, down to what is to be paid. A line opens to show what it is made of."""
    t, rate, cur = result.totals, Decimal(case.rules["income_tax_rate"]), result.currency
    signed = lambda x: f"{'+' if x > 0 else '−' if x < 0 else ''}{abs(cents(x)):,}"
    item = lambda name, says, value: f"<div class=item><span><span translate=no>{e(name)}</span><br><small>{e(says)}</small></span><b>{value}</b></div>"
    added = lambda pairs: "".join(f"<div class=item><span>{name}</span><span>{value}</span></div>" for name, value in pairs)
    kinds = []              # (name, amount, what the amount is, tax, what it is made of)
    if t["employment"]:
        kinds.append(("Salary", t["employment"], "taxed", cents(t["employment"] * rate), ""))
    sold = {}
    for s in result.sales:
        sold.setdefault((s.security or s.isin or s.symbol, "unproven" if s.unproven else s.status), []).append(s)
    loans = [g for g in result.platform_gains if g["gains"] or g["losses"]]
    if sold or loans:
        cost_rate = Decimal(case.rules["sale_cost_rate"])
        made = [("Gains", signed(t["all_gains"])), ("Losses", signed(-t["all_losses"]))] + ([(f"{cost_rate:.0%} off for costs", signed(-t["sale_costs"]))] if cost_rate else [])
        if over := t["taxable_sales"] - t["all_gains"] + t["all_losses"] + t["sale_costs"]:
            made.append(("A loss doesn't lower other tax", signed(over)))
        made.append(("<b>Taxed</b>", f"<b>{t['taxable_sales']:,}</b>"))
        rows = [(ZERO if status == "not counted" else sum(x.result for x in its), its[-1].symbol, f"{sum(abs(x.quantity) for x in its).normalize():,f} in {len(its)} sale{'s' if len(its) > 1 else ''}" + SOLD[status]) for (_, status), its in sold.items()]
        rows += [(g["gains"] - g["losses"], g["platform"], "sold loans") for g in loans]
        kinds.append(("Sales", t["taxable_sales"], "taxed", cents(t["taxable_sales"] * rate), added(made) + "<h4>Gain or loss of each</h4>" + "".join(item(name, says, signed(x)) for x, name, says in sorted(rows, key=lambda r: -abs(r[0])))))
    for name, code in (("Interest", "603"), ("Penalties", "601"), ("Other income", "606")):
        paid = {}
        for i in result.income:
            if i["code"] == code:
                paid[i["platform"]] = paid.get(i["platform"], ZERO) + i["amount"]
        if paid:
            kinds.append((name, t[code], "taxed", cents(t[code] * rate), added((report.name(k), f"{cents(v):,}") for k, v in sorted(paid.items(), key=lambda x: -x[1]))))
    if result.dividends:
        abroad = lambda d: "foreign tax not known" if not d["tax_known"] else f"{d['foreign_tax']:,} paid abroad" if d["foreign_tax"] else "no foreign tax"
        kinds.append(("Dividends", sum(d["gross"] for d in result.dividends), "received", t["dividend_tax_due"],
                      "<h4>Tax on each</h4>" + "".join(item(d["payer"], f"{d['gross']:,} received, {abroad(d)}", f"{d['due']:,}") for d in sorted(result.dividends, key=lambda d: -d["gross"]))))
    if not kinds:
        return "<p class=soft>Nothing yet</p>"
    most, out = max(k[3] for k in kinds) or 1, []
    for name, amount, what, tax, inside in kinds:
        line = f"<span><h3>{name}</h3><small>{amount:,} {what}</small></span><span class=track><i style='width:{max(1, round(100 * tax / most)) if tax > 0 else 0}%'></i></span><b>{tax:,}</b>"
        out.append(f"<details class='group kind'><summary class=row>{line}</summary>{inside}</details>" if inside else f"<div class='card kind'><div class=row>{line}</div></div>")
    total = t["due"] + t["dividend_tax_due"]
    health = t["taxable_sales"] + t["other_income"] - t["sales_base"] - t["income_base"]
    less = [(f"Your own health contributions<br><small>{health:,} is not taxed</small>", cents(t["base"] * rate) - cents((t["base"] + health) * rate)), (f"Tax reliefs<br><small>{t['base'] - t['after_reliefs']:,} is not taxed</small>", t["tax"] - cents(t["base"] * rate)), ("Paid without cash", -t["without_cash"]), ("Tax on interest paid abroad", -t["foreign_credit"]), ("Withheld by your employer", -t["withheld"]),
            (("The highest discount" if t["discount"] == Decimal(case.rules["discount_cap"]) else f"{Decimal(case.rules['discount_rate']):.0%} off") + "<br><small>if you file online and pay by 31 March, and owe nothing else" + f". Otherwise you pay {t['due_late'] + t['dividend_tax_due']:,} {cur}" * (t["due_late"] != t["due"]) + "</small>", -t["discount"])]
    less = [x for x in less if x[1]]
    if rounding := total - sum(k[3] for k in kinds) - sum(x for _, x in less):
        less.append(("Rounding", rounding))
    return "".join(out) + "<div class=sums>" + added([(name, signed(x)) for name, x in less] + [("<b>To pay</b>", f"<b>{total:,} {cur}</b>")]) + "</div>"


def body(case, result, message, save, where, add=None):
    """The inside of the page. `add` maps a question topic to a button that leads to where it can be answered."""
    t, cur, left, done = result.totals, result.currency, len(result.questions), len(result.settled)
    words = report.on_the_page if add is not None else str
    settled = "".join(f"<div class=q>{e(words(q.text))} <small>{report.noted(note, dict(q.answers))}</small>" + _form("reopen", {"id": q.id}, "", "Open again") + "</div>" for q, note in result.settled)
    return (f"<div class=top><div>{f'<b class=mark>{e(report.MARKS[case.mark][0])}</b>' if case.mark else ''}<small>To pay for {result.year}</small><h1>{t['due'] + t['dividend_tax_due']} {cur}</h1></div>"
            f"<div class='left{' open' * bool(left)}'>{f'{left} left to settle' if left else 'Everything is settled'}<div class=track><i style='width:{100 * done // ((left + done) or 1)}%'></i></div></div>{save}</div>"
            + (f"<p class='msg warn'>{e(report.MARKS[case.mark][1])}</p>" if case.mark == "preliminary" else "")
            + (f"<p class='msg warn'>{missing}</p>" if (missing := report.warning(result)) else "")
            + "".join(f"<p class='msg warn'><b>{e(case.rules['choices'][name]['title'])}:</b> the choice in use is {case.rules['choices'][name].get('in_use', 'not the advisable one')}. <a href='#{name}'>See why, and switch</a></p>" for name in report.risks(result, case.rules)) + (f"<p class=msg role=status>{e(message)}</p>" if message else "")
            + f"<div class=sides><h2>Where the tax comes from</h2><small>Tax, {cur}</small></div>{_came_from(case, result)}"
            + (f"<h2>To settle</h2>{_questions(result, add, case.records.key, case.filed, _look_up(case, result), any(s.day + listed.WAIT > case.today for s in _waiting(result)))}" if left else "") + (f"<h2>Your choice</h2>{_choices(case, result)}" if result.open_points else "")
            + "<h2>Details</h2>" + _markets(case, result) + _free(case) + _taxed_abroad(case, result) + _shares(case) + _funds(case) + _countries(case, result) + _last_return(case, result)
            + (f"<details class=group><summary><h3>Settled</h3><small>{done}</small></summary>{settled}</details>" if done else "")
            + f"<details class=group><summary><h3>Every figure, its source and the law</h3></summary>{report.figures(result, case.rules, case.held)}</details><p class=soft>{where}</p>")


def page(case, result, out, message=""):
    folder = out / workbooks.folder_name(result.year, case.mark)
    saved = (folder / workbooks.named(f"Чернова {result.year}.html", case.mark)).exists()
    save = _form("write", {"replace": "on"} if saved else {}, "", "Save again" if saved else "Save", "class=go")
    where = f"{'Replaces the draft and workbooks in' if saved else 'Saves to'} {e(str(folder))}"
    if guide.there(case.rules, case.mark):
        where += f". Also saves “{workbooks.named(f'Формуляр {result.year}.html', case.mark)}”, NAP's form with these figures in it" + f", and “{workbooks.FOR_NAP.format(result.year)}”, your list of shares for NAP's site" * guide.list_for_site(result, case.rules, case.mark)
    return (f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Tax return {result.year}</title><style>{CSS}</style><main>"
            + body(case, result, message, save, where) + "</main></html>")


def apply(case, out, form):
    """One change from the page. Returns the message to show."""
    get, review, message = lambda k: form.get(k, [""])[0], case.review, ""
    action = get("action")
    if action == "write":
        folder, _ = case.write(out, replace="replace" in form)
        return f"Saved to {folder}."
    if action == "settle" and get("id"):
        review["settled"][get("id")] = get("note").strip() or "Settled"
    elif action == "reopen":
        review["settled"].pop(get("id"), None)
    elif action == "choice" and get("value") in case.rules["choices"].get(get("name"), {}).get("options", {}):
        review["choices"][get("name")] = get("value")
        case.join()                      # some questions about older years depend on it
    elif action == "segment" and get("value") in ["", *segments(get("venue"))]:
        review["segments"][f"{get('isin')}|{get('venue')}"] = get("value")
    elif action == "sold_on" and (said := {its: form[its][0] for its in {place_id(t) for t in case.records.trades if asks_market(t)} if its in form}) and {*said.values()} <= {"", *named_markets()}:
        review["sold_on"] |= said
    elif action == "register":
        read = listed.read(get("value"), case.today)
        if not {*read} & {*_unread(case, case.draft())}:
            raise ValueError("None of the shares to look up is in what you pasted")
        review["register"] |= read
        message = f"ESMA's register was read for {len(read)} share{'s' if len(read) > 1 else ''}."
    elif action == "foreign_tax":
        known = {f"{symbol}|{paid}": (symbol, rows) for (symbol, paid), rows in withheld.left(case.records.dividends).items()}
        asked = [f"{x.symbol}|{x.paid}" for x in case.draft().unknown_tax.values() if x.elsewhere] if get("dividends") == "elsewhere" else [get("dividends")]
        if not {*asked} <= {*known}:
            raise ValueError("That change was not understood")
        message = "; ".join(f"{known[key][0]}: {withheld.told(*known[key], get('value'))}" for key in asked) + "."          # stops here if it can't be right
        review["foreign_tax"] |= {key: get("value").strip() for key in asked}
    elif action == "free" and (sale := get("sale")) in {*markable(case), *review["free"]} and get("value") in ("", *FREE):
        review["free"][sale] = [get("value"), get("proof").strip()]         # without a reason it takes back a mark in the profile too
    elif action == "fund" and (fund := get("fund")) in {case.records.key(h) for h in case.records.holdings if h.fund}:
        review["not_companies"] = [x for x in review["not_companies"] if case.records.key.now(x) != fund] + [fund] * (get("value") == "out")
    elif action == "country" and (said := {its: form.get(its, form.get("code"))[0] for its in _companies(case, case.draft()) if its in form or its == get("company") and get("code")}) and {*said.values()} <= {"", *COUNTRY}:
        review["countries"] |= said
    elif action == "filed" and case.filed and all(get(x.id) in ("", NONE, *case.filed.names) for x in case.filed.lines):
        review["filed"] = {x.id: get(x.id) for x in case.filed.lines if get(x.id)}
        case.join()
    elif action == "share" and (pair := tuple(sorted((get("one"), get("two"))))) and (
            pair in case.answers if get("value") == "" else get("value") in ("same", "different") and pair[0] != pair[1] and {*pair} <= {*case.records.key.root}):
        review["shares"]["|".join(pair)] = get("value")
        case.join()
    else:
        raise ValueError("That change was not understood")
    case.saved.write_text(json.dumps(review, ensure_ascii=False, indent=2), "utf-8")
    return f"Saved. {message}".strip()


def server(case, out):
    key, state = secrets.token_urlsafe(24), {"message": ""}

    class Page(BaseHTTPRequestHandler):
        def _allowed(self):
            host = f"127.0.0.1:{self.server.server_port}"
            ok = self.headers.get("Host") == host and self.path == f"/{key}/" and self.headers.get("Origin", f"http://{host}") == f"http://{host}"
            if not ok:
                self.send_error(404)
            return ok

        def do_GET(self):
            if not self._allowed():
                return
            body = page(case, case.draft(), out, state["message"]).encode()
            state["message"] = ""
            self.send_response(200)
            for k, v in HEADERS.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if not self._allowed():
                return
            size = int(self.headers.get("Content-Length") or 0)
            if size > 2_000_000:           # what ESMA's register shows is far less
                return self.send_error(413)
            try:
                state["message"] = apply(case, out, parse_qs(self.rfile.read(size).decode(), keep_blank_values=True))
            except (ValueError, OSError) as err:
                state["message"] = f"Not done: {err}"
            self.send_response(303)
            self.send_header("Location", f"/{key}/")
            self.end_headers()

        def log_message(self, *_):
            pass

    http = HTTPServer(("127.0.0.1", 0), Page)
    return http, f"http://127.0.0.1:{http.server_port}/{key}/"


def serve(case, out):
    http, address = server(case, out)
    print(f"Review screen: {address}\nOnly this computer can open it. Press Ctrl+C to stop.", flush=True)
    webbrowser.open(address)
    try:
        http.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        http.server_close()
