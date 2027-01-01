"""Writes the result as a readable page and as data for later use."""
import json
import re
from dataclasses import asdict, replace
from html import escape
from urllib.parse import urlsplit

from .model import cents

LABELS = [("sale_price", "Appendix 5, table 2, code 508: sale price", "sales_tax_base"),
          ("cost", "Appendix 5, table 2, code 508: purchase price", "lots"),
          ("gains", "Appendix 5, table 2, code 508: gains", "sales_tax_base"), ("losses", "Appendix 5, table 2, code 508: losses", "sales_tax_base"),
          ("crypto_price", "Appendix 5, table 2, code 5082: sale price", "crypto"), ("crypto_cost", "Appendix 5, table 2, code 5082: purchase price", "lots"),
          ("crypto_gains", "Appendix 5, table 2, code 5082: gains", "crypto"), ("crypto_losses", "Appendix 5, table 2, code 5082: losses", "crypto"),
          ("net_sales", "Appendix 5, table 2: gains minus losses", "sales_tax_base"), ("sale_costs", "Appendix 5, table 2: costs, {rate} of gains minus losses", "sales_tax_base"),
          ("taxable_sales", "Appendix 5, table 2: taxable income", "sales_tax_base"),
          ("sales_health", "Appendix 5, part II: your own health contributions", "own_health"),
          ("601", "Appendix 6, code 601: penalties", "penalties"), ("603", "Appendix 6, code 603: interest", "interest"), ("606", "Appendix 6, code 606: other income", "other_income"),
          ("income_health", "Appendix 6, part II: your own health contributions", "own_health"),
          ("employment", "Appendix 1: employment income after contributions", None), ("base", "Total to be taxed", "tax_rate"),
          ("reliefs", "Tax reliefs, from Appendix 10", "reliefs"), ("after_reliefs", "Left to be taxed", "tax_rate"),
          ("tax", "Tax", "tax_rate"), ("without_cash", "Relief for paying without cash, from Appendix 10", "without_cash"), ("foreign_credit", "Appendix 9, part II: tax on interest already paid abroad", "interest_credit"),
          ("withheld", "Tax already withheld by the employer", None),
          ("left_to_pay", "Left to pay", "tax_rate"), ("discount", "Discount", "discount"), ("due", "To pay", "discount"), ("due_late", "To pay without the discount", "discount"),
          ("dividend_tax_due", "Appendix 8, part III: tax on dividends", "dividend_credit")]
RELIEFS = {"reliefs": "reliefs", "after_reliefs": "reliefs", "without_cash": "without_cash", "sales_health": "sales_health", "income_health": "income_health", "601": "601", **dict.fromkeys(("crypto_price", "crypto_cost", "crypto_gains", "crypto_losses"), "crypto_price")}       # these lines are shown only if there is such an amount

MARKS = {   # a draft that can't be filed says so everywhere, also in the name of its folder and files: (title, what it means)
    "example": ("Example, not a return", "All the data in it is invented."),
    "preliminary": ("Preliminary, don't file it", "The year wasn't over when this was made. Make the draft again in January, with statements up to 31 December. Days that have no exchange rate yet use the newest one."),
}

YEAR_END = "31 December"

CSS = """body{font:16px/1.5 system-ui,sans-serif;max-width:70rem;margin:2rem auto;padding:0 1rem;color:#1c2430;background:#fff}
table{border-collapse:collapse;width:100%;margin:.5rem 0 2rem}th,td{text-align:left;padding:.4rem .6rem;border-bottom:1px solid #d9dee5;vertical-align:top}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}.q{background:#fff6dd;padding:.6rem 1rem;margin:.5rem 0;border-radius:6px}
details summary{cursor:pointer;color:#1f5fa8}blockquote{margin:.3rem 0;padding-left:.8rem;border-left:3px solid #b9c4d0}.scroll{overflow-x:auto}small{color:#566273}mark{background:#ffd97a;border-radius:4px;padding:0 .3rem}
@media print{.more::details-content{content-visibility:visible;display:block;height:auto}.more summary{display:none}}"""


def as_json(result, rules, mark="", held=YEAR_END, page=False):
    if page:
        said = lambda q: replace(q, text=on_the_page(q.text), more=on_the_page(q.more), answers=tuple((a, on_the_page(then)) for a, then in q.answers))
        result = replace(result, questions=[said(q) for q in result.questions], settled=[(said(q), note) for q, note in result.settled])
    data = asdict(result) | {"held_on": held, "law": rules["law"], "law_checked": rules["law_checked"], "decisions": rules["decisions"]} | ({"mark": MARKS[mark][0]} if mark else {})
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


def name(text):
    """A name from a statement. The page never translates it, also if it reads like one of the page's own words."""
    return f"<span translate=no>{escape(text)}</span>"


def noted(text, own=()):
    """A file or a note, which stays as the person wrote it. Only what the app itself writes there can be translated: `own` is more of it."""
    return escape(text) if text in ("", "entered by you", "Settled", "No proof", "You went on without it", *own) else name(text)


def _why(rules, ids):
    parts = []
    for i in ids:
        d = rules["decisions"][i]
        basis = {"open": " <b>The law leaves this open.</b>", "ruling": " Based on a NAP ruling.", "form": " From the form's own notes."}.get(d["basis"], "")
        quote = f"<blockquote>„{escape(d['quote'])}“</blockquote>" if d["quote"] else f"<br><small>{escape(d.get('note', ''))}</small>"
        article = f"<a href='{escape(d['url'])}'>{escape(d['article'])}</a>" if "url" in d else escape(d["article"])
        parts.append(f"<p>{escape(d['explain'])}{basis} <small>{article}</small>{quote}</p>")
    return "<details><summary>Why</summary>" + "".join(parts) + "</details>" if parts else ""


def _treaty(t):
    return f"<small><a href='{escape(t['url'])}'>{escape(t['article'])}</a>: „{escape(t['quote'])}“</small>"


def _table(head, rows):
    cells = "".join(f"<th{' class=n' if h.startswith('#') else ''}>{escape(h.lstrip('#'))}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td{' class=n' if h.startswith('#') else ''}>{c}</td>" for h, c in zip(head, r, strict=True)) + "</tr>" for r in rows)
    return f"<div class=scroll><table><tr>{cells}</tr>{body}</table></div>"


def both(found):
    return escape(" and ".join([", ".join(found[:-1]), found[-1]]) if found[1:] else found[0])


def explained(q, words):
    """The closed line under a question."""
    return f"<details class=more><summary>More</summary><p><small>{escape(words(q.more))}</small></p></details>" if q.more else ""


def no_proof(result):
    """Said wherever the figures are shown, as long as a sale is tax-free only because you marked it."""
    if not result.unproven:
        return ""
    one, more = len(result.unproven) == 1, result.unproven_tax
    return (f"<b>No proof yet.</b> You marked {both([sold for *_, sold in result.unproven.values()])} as tax-free. That is your decision, and the app can't check it. "
            f"Without {'this mark' if one else 'these marks'} the tax would be {f'{abs(more)} {result.currency} ' + ('higher' if more > 0 else 'lower') if more else 'the same'}.")


def warning(result):
    """Said next to the tax, also after the question about it is settled: a note doesn't bring the purchase back."""
    out = []
    if result.no_purchase:
        out.append(f"<b>The tax is probably too high.</b> {both([f'{q} {symbol}' for symbol, q in sorted(result.no_purchase.items())])} were sold without a purchase on file. Their cost counts as zero.")
    if result.unsure_price:
        out.append(f"<b>The tax can be wrong.</b> Older purchases of {both(sorted(result.unsure_price))} are missing.")
    if result.unknown_tax:
        own = any(d["treaty"] and not d["tax_known"] for d in result.dividends)          # there the treaty may give no credit, so the tax can also be too low
        out.append(f"<b>The tax on dividends can be {'wrong' if own else 'too high'}.</b> The foreign tax on {both(sorted(x.symbol for x in result.unknown_tax.values()))} is not known, "
                   f"so the full dividend and {'any' if own else 'the'} credit are missing in Appendix 8, part III.")
    return "<br>".join(filter(None, [*out, no_proof(result)]))


def risks(result, rules):
    """Said where a choice is in use that isn't the advisable one, and only if the other one changes the tax."""
    out = {}
    for p in result.open_points:
        about = rules["choices"][p["name"]]
        if said := about.get("warnings", {}).get(p["chosen"]):
            out[p["name"]] = (f"{escape(said['says'])} <a href='{escape(said['url'])}'>{escape(said['link'])}</a> "
                              + ("" if p["tax_change"] is None else f"<b>With the other choice you pay {abs(p['tax_change'])} {escape(result.currency)} {'more' if p['tax_change'] > 0 else 'less'}.</b>"))
    return out


def others(about):
    """What others say about a choice, each with a short link to its site."""
    return [f"{escape(s['says'])}. <a href='{escape(s['url'])}'>{escape(urlsplit(s['url']).hostname.removeprefix('www.'))}</a>" for s in about.get("sources", [])]


def marked(mark):
    return f"<b>{escape(MARKS[mark][0])}.</b> {escape(MARKS[mark][1])}" if mark else ""


def on_the_page(text):
    """The web page has no profile.toml. What the installed app writes there is entered in its steps."""
    text = text.replace(' Install the "pictures" part of the app to read it, or enter', " Enter").replace("add them as earlier documents", "add them to your files").replace(", or add your own rates", "").replace("Keep one of them in the profile", "Keep one of them")
    text = text.replace(", on the review screen or under filed_lines in profile.toml", " on the page").replace(" on the review screen", " on the page")
    text = re.sub(r" \([^()]*profile\.toml[^()]*(?:\([^()]*\)[^()]*)?\)", "", text)
    return re.sub(r" under \[*(?:isins|countries|sold_on|employment|reliefs|own_health|manual_income|opening_purchases|foreign_tax|payouts)\]*(?: in profile\.toml)?| in profile\.toml", " by hand", text).replace(" under market_segments", " below, in Markets of your sales")


def as_html(result, rules, mark="", held=YEAR_END, page=False):
    """The draft. `page`: it is made by the web page, where nothing is written in a profile."""
    words = on_the_page if page else str
    switch = lambda p: "open your answers on the page that made this draft" if page else f"use the review screen, or write <code>{escape(p['name'])} = &quot;{escape(p['other'])}&quot;</code> under [choices] in your profile"
    e, cur = escape, result.currency
    risky = [f"<p class=q><b>{e(rules['choices'][p['name']]['title'])}.</b> {said} To switch, {switch(p)}.</p>"
             for p in result.open_points if (said := risks(result, rules).get(p["name"]))]
    out = [f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'>"
           f"<title>{MARKS[mark][0] + ': ' if mark else ''}Tax return {result.year}</title><style>{CSS}</style><h1>Tax return for {result.year} income</h1>"
           f"{f'<p class=q>{marked(mark)}</p>' if mark else ''}"
           f"<p>Draft, amounts in {cur}. Form: {e(rules['form'])}. Law checked on {rules['law_checked']}: "
           f"<a href='{rules['law']}'>lex.bg</a>.</p>{f'<p class=q>{missing}</p>' if (missing := warning(result)) else ''}"
           f"{''.join(risky)}<h2>Questions to settle ({len(result.questions)})</h2>"]
    out += [f"<div class=q>{e(words(q.text))} <small>{noted(q.source)}</small>{''.join(f'<br><small><b>{e(a)}:</b> {e(words(then))}</small>' for a, then in q.answers if then)}{explained(q, words)}{_why(rules, [q.topic] if q.topic == 'loans_given' else [])}</div>" for q in result.questions]
    if result.settled:
        out += ["<h2>Settled questions</h2>", _table(["Question", "Your note"],
                [[e(words(q.text)), noted(note, dict(q.answers))] for q, note in result.settled])]
    if result.open_points:
        out += ["<h2>Points the law leaves open</h2><p>You can change these on " + ("the page that made this draft." if page else "the review screen, or under [choices] in your profile.") + "</p>",
                _table(["Point", "Used here", "Alternative", f"#Tax with the alternative, {cur}", "What others say"],
                       [[e(rules["choices"][p["name"]]["title"]) + (f"<br><small>{e(why)}</small>" if (why := rules["choices"][p["name"]].get("recommended")) and not p.get("lists") else ""), e(rules["choices"][p["name"]]["options"][p["chosen"]]),
                         e(rules["choices"][p["name"]]["options"][p["other"]]), "not known" if p["tax_change"] is None else f"{p['tax_change']:+}",
                         "<br>".join(others(rules["choices"][p["name"]]))] for p in result.open_points])]
        out += [f"<h3>{e(rules['choices'][p['name']]['title'])}</h3>{more}" for p in result.open_points
                if (more := lists(p, rules["choices"][p["name"]], cur))]
    return "".join(out) + figures(result, rules, held) + "</html>"


def effect(point, about):
    """Which shares are left doesn't change the tax, unless a payment from the company is divided over them."""
    return "This changes the list of shares you still own, and here also the tax." if point["tax_change"] else about["short"]


def lists(point, about, cur):
    """The lists that a choice decides between, side by side with your own figures."""
    if not point.get("lists"):
        return ""
    order = list(about["options"])
    heads = {"spread": "Part of every one", "oldest": "Oldest first"}
    out = [f"<p>{escape(about['recommended'])}</p>"]
    for x in point["lists"]:
        cell = lambda row: f"{row[0]:,}<br><small>{row[1]:,}</small>" if row else "none left"
        rows = [[f"<span style='white-space:nowrap'>{p['acquired']}</span><br><small>shares, paid in {escape(p['currency'])}</small>", *(cell(p["in"][o]) for o in order)] for p in x["purchases"]]
        rows.append([f"Total paid, {cur}", *(f"<b>{x['total'][o]:,}</b>" for o in order)])
        out.append(f"<p><b>{escape(x['name'])}</b></p>" + _table(["Bought", *(f"#{heads[o]}" for o in order)], rows))
    return "".join(out) + f"<p><small>{escape(effect(point, about))} {escape(about['note'])}</small></p>"


def sections(result, rules, held=YEAR_END):
    """Every figure with its source and reason, as {part of the return: what the draft says about it}."""
    e, cur, two, parts = escape, result.currency, bool(result.if_exempt), {}
    if result.notes:
        parts["left out"] = ["<h2>Left out of the draft</h2>", _table(["What", "Reason", "Source"], [[e(n.text), _why(rules, [n.topic]), noted(n.source)] for n in result.notes])]
    head = ["Line", "#Amount"] + (["#If the unconfirmed sales are not taxed"] if two else []) + ["Reason"]
    rate = f"{float(rules['sale_cost_rate']):.0%}"
    parts["totals"] = ["<h2>Totals</h2>", f"<p>{missing}</p>" if (missing := warning(result)) else "", _table(head, [[e(label.format(rate=rate)), result.totals[k]] + ([result.if_exempt[k]] if two else []) +
                                             [_why(rules, [d] if d else [])] for k, label, d in LABELS if (k != "sale_costs" or rate != "0%") and (k not in RELIEFS or result.totals[RELIEFS[k]]) and (k != "due_late" or result.totals["due_late"] != result.totals["due"])])]
    if result.certificates:
        parts["salary"] = ["<h2>Salary (Appendix 1)</h2>", _table(["Employer", "#Income", "#Contributions", "#Income after contributions", "#Tax withheld", "Source"],
                [["Taken or given back in January", "", "", "", f"{c['january']:+}", noted(c["source"])] if "january" in c else [f"Already in {name(c['inside'])}", "", "", "", "", noted(c["source"])] if c["inside"] else
                 [name(c["employer"]), c["income"], c["paid"], c["base"], c["tax"], noted(c["source"])] for c in result.certificates])]
    parts["sales"] = ["<h2>Sales</h2>", _table(["Security", "Date", "Market", "#Sale", "#Purchase", "#Result", "Treatment", "Source"],
            [[name(s.symbol), s.day, e(s.venue), cents(s.proceeds), cents(s.cost), cents(s.result),
              f"<b>{s.status}{', <mark>no proof yet</mark>' * s.unproven}</b><br><small>{e(s.reason)}</small>{_why(rules, s.decisions)}", noted(", ".join(s.sources))] for s in result.sales] +
            [[f"{name(g['platform'])}, sold loans", "whole year", "", cents(g['gains']), cents(g['losses']), cents(g['gains'] - g['losses']),
              f"<b>taxable</b><br><small>gains and losses, not prices</small>{_why(rules, [g['decision']])}", noted(g["source"])] for g in result.platform_gains if g["gains"] or g["losses"]])]
    parts["income"] = ["<h2>Interest and other income</h2>", _table(["Platform", "Code", "#Original", "#Amount", "Reason", "Source"],
            [[name(i["platform"]), i["code"], f"{i['original']} {i['currency']}", cents(i['amount']), _why(rules, [i["decision"]]), noted(i["source"])] for i in result.income])]
    if result.credits:
        parts["credits"] = out = ["<h2>Tax on interest already paid abroad (Appendix 9, part II)</h2>", _table(["Country (column 2)", "Code (3)", f"#Interest ({'4' if result.totals['income_health'] else '4 and 7'})", "#Withheld abroad", "#Treaty limit", "#Tax paid abroad (8)", "#Bulgarian tax (9)", "#Credit used (10)", "Reason"],
                [[e(c["name"]), "603", c["income"], c["foreign_tax"], f"{c['within_treaty']}<br><small>{e(c['treaty_rate'])}%</small>", c["counted"], c["bulgarian_tax"], f"<b>{c['credit']}</b>",
                  _why(rules, ["interest_credit"] + ["own_health_credit"] * bool(result.totals["income_health"])) + _treaty(c["treaty"])] for c in result.credits]),
                "<p><small>The interest itself still goes in Appendix 6. The columns are those of the 2025 form, where column 10 is the smaller of columns 8 and 9.</small></p>"]
        out += [f"<p class=q>{said}</p>" for name, said in risks(result, rules).items() if name == "interest_credit"]
        if (rows := sum(c["credit"] for c in result.credits)) > (used := result.totals["foreign_credit"]):
            out.append(f"<p><small>These rows add up to {rows}, but all your income has only {used} of tax left. So the draft subtracts {used}.</small></p>")
        if any(c["counted"] < c["foreign_tax"] for c in result.credits):
            out.append("<p><small>More was withheld than the treaty allows. The form has no place for that limit, so here column 8 holds only the part within it. "
                       "This is the app's reading, not an instruction from NAP. You can choose to count all of it.</small></p>")
    where = lambda x: x["country"] + "<br><small>you entered it</small>" * x["entered"]

    def abroad(d):                  # by the instructions of the form, column 9 is only for a credit
        return "not known" if not d["tax_known"] else d["foreign_tax"] if d["method"] == "1" or not d["foreign_tax"] else f"{d['foreign_tax']}<br><small>leave column 9 empty</small>"
    parts["dividends"] = out = ["<h2>Dividends (Appendix 8, part III)</h2>", _table(["Payer", "Country", "Code", "Method", "#Gross", "#Purchase price", "#Foreign tax", "#Allowed credit", "#Credit used", "#Due", "Reason"],
            [[name(d["payer"]), where(d), d["code"], d["method"], d["gross"], d["cost"] or "",
              *(["", "", "", ""] if d["method"] == "2" else [abroad(d), d["allowed_credit"], d["credit"], d["due"]]),     # by the notes of the form
              _why(rules, d["decision"]) + (_treaty(d["treaty"]) if d["treaty"] else "")] for d in result.dividends])]
    for c in result.shared_credit:
        out.append(f"<p>{e(c['country'])}: {c['paid']} was paid abroad, and {c['counts']} of it counts{' by the limit of the tax treaty' if c['counts'] < c['paid'] else ''}. "
                   f"{c['own']} covers the companies that paid it, and {c['moved']} covers the others.</p>")
    if result.shared_credit:
        out.append("<p><small>So a row can use more credit than was paid abroad for it. The form doesn't say how to show this, and nobody has checked if NAP's site accepts it.</small></p>")
    parts["holdings"] = [f"<h2>Foreign holdings on {held} (Appendix 8, part I)</h2>", _table(["Security", "Country", "#Quantity", "Acquired", "#Cost", "#Cost in " + cur, "Reason"],
            [[name(h["name"]), where(h), h["quantity"], h["acquired"], f"{h['cost']} {h['currency']}", h["cost_base"], _why(rules, [h["decision"], *["fund_units"] * h["fund"]])] for h in result.holdings])]
    return {name: "".join(x) for name, x in parts.items()}


def figures(result, rules, held=YEAR_END):
    return "".join(sections(result, rules, held).values())
