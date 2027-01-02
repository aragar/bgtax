"""How to fill in NAP's form: its own tables, one page at a time, with the figures of the draft in them.

Only for a year whose form was compared with this file: `guide` in its rules. The rows, columns and codes are those of the form.
"…" stands where a longer text of the form is cut. `guide_older` lists the appendices that nobody has compared with the form for that year yet. They come from the form for the year before, and say so. An appendix that isn't new for a year (docs/law/README.md says which are) doesn't belong there.
"""
from dataclasses import dataclass, field
from decimal import Decimal
from html import escape as e

from . import report, workbooks
from .model import APPENDIX_6, cents
from .rates import LEV_PER_EURO

ZERO = Decimal(0)
# What a figure means for the person: they type it, NAP's page may work it out itself, a question about it is still open,
# only they can know it, or it's a box to tick.
TYPE, SUM, OPEN, YOURS, TICK = "type", "sum", "open", "yours", "tick"


@dataclass
class Fill:
    """A figure in a field of the form."""
    value: str
    how: str = TYPE


@dataclass
class Table:
    title: str
    heads: list             # the words of the form. Its first row
    numbers: list           # the numbers that the form gives its columns, or none
    rows: list              # of cells: a text of the form, or a Fill. A cell can be (cell, columns that it covers)
    notes: list = field(default_factory=list)
    lang: str = "bg"        # "en" for a table that isn't NAP's


@dataclass
class Page:
    key: str
    title: str
    words: str = ""         # the title in the form
    lead: str = ""
    tables: list = field(default_factory=list)
    yours: list = field(default_factory=list)       # what the app doesn't know
    parts: tuple = ()       # of report.sections: where the figures come from

    @property
    def open(self):
        return any(isinstance(c, Fill) and c.how == OPEN for t in self.tables for row in t.rows for c, _ in map(_cell, row))


APPENDICES = {
    "1": "доходи от трудови правоотношения",
    "5": "доходи от прехвърляне на права или имущество",
    "6": "доходи от други източници по чл. 35 от ЗДДФЛ",
    "8": "притежавани акции, дялови участия в дружества, място на стопанска дейност, определена база и недвижима собственост в чужбина; дължим данък по чл. 67, ал. 4 от ЗДДФЛ …",
    "9": "прилагане на методи за избягване на двойното данъчно облагане …",
    "10": "ползване на данъчни облекчения",
    "11": "предоставени/получени парични заеми",
}
# The parts of the return that an open question can change. A topic that isn't here can change all of them.
TAXED, SHARES = {"sales", "income", "credits", "salary", "reliefs"}, {"sales", "dividends", "holdings"}
TOPICS = {
    **dict.fromkeys(("market", "market report", "tax-free", "payslip", "currency_conversion"), {"sales"}),
    **dict.fromkeys(("loan prices", "write-offs", "bond", "crypto"), {"sales", "income"}),
    **dict.fromkeys(("rate", "mintos"), {"sales", "income", "credits"}),
    **dict.fromkeys(("interest", "interest paid", "interest correction"), {"income", "credits"}),
    **dict.fromkeys(("other income", "dividend kind"), {"sales", "income", "dividends"}),
    **dict.fromkeys(("dividend tax", "dividend missing", "dividend row", "dividend total", "dividends differ", "tax correction", "dividend rate"), {"dividends"}),
    **dict.fromkeys(("employment", "reliefs"), {"salary", "reliefs"}),
    "own health": {"sales", "income", "credits"}, "own health, sales": {"sales"}, "own health, income": {"income", "credits"}, "accrued_interest": {"income"}, "foreign tax": {"credits", "dividends"}, "country": {"dividends", "holdings"}, "fund units": {"holdings"}, "loans_given": set(),
    **dict.fromkeys(("holding", "missing purchase", "purchase", "no price", "liquidating payment", "same day", "typed day", "settlement date", "year end", "split", "corporate action",
                     "delisted", "units gone", "payout day", "short sale", "broker", "isin", "same ticker", "fees", "earlier years", "filed return"), SHARES),
}


def _cell(cell):
    return cell if isinstance(cell, tuple) else (cell, 1)


def money(amount):
    """As the example in the form writes it: 1000.95."""
    return str(cents(amount))


def waits_for(result):
    """{part of the return: how many open questions can change it}."""
    out = {}
    for q in result.questions:
        for part in () if q.id in result.unproven else TOPICS.get(q.topic, TAXED | SHARES):
            out[part] = out.get(part, 0) + 1
    return out


LACKS = {"fund units": "Fund units that you owned on 31 December, for example in Revolut Flexible Cash. The app doesn't list them, so add them to Part I.",
         "holding": "Shares that the app left out of Part I or isn't sure about. The question about them in the draft says which."}


def lacking(result):
    """What Part I of Appendix 8 lacks. Settling the question about it is only a note, so what it says is still to be done."""
    asked = [*result.questions, *(q for q, _ in result.settled)]
    return [text for topic, text in LACKS.items() if any(q.topic == topic for q in asked)] + [q.lacks for q in asked if q.lacks]


def list_for_site(result, rules, mark=""):
    """If the list of shares is ready for NAP's site, which takes it from an Excel file. Never one that the app isn't sure of: nobody types it in row by row.
    The units of Flexible Cash are never on the list, so it can be right without them."""
    return bool(rules.get("shares_from_file") and there(rules, mark) and not mark and result.holdings) and not waits_for(result).get("holdings") and not {*lacking(result)} - {LACKS["fund units"]} and all(h["country"] != "?" for h in result.holdings)


def _from_file(result, rules, mark):
    """What to know about that file."""
    if mark or not rules.get("shares_from_file") or not result.holdings:
        return []
    says = "For the return for 2025, people filled in this table on NAP's site from an Excel file. The app saves one"
    if not list_for_site(result, rules, mark):
        return [f"{says} when it's sure that every share is in the table."]
    rows, total = len(result.holdings), lambda column: money(sum(h[column] for h in result.holdings))
    return [f"{says}, “{workbooks.FOR_NAP.format(result.year)}”, with {rows} row{'s' * (rows > 1)}. Columns 5 and 6 add up to {total('cost')} and {total('cost_base')}."
            + " It has no fund units of Flexible Cash. If you owned some on 31 December, use the file first and add them after it, because it could replace what is already there." * bool(lacking(result)),
            "NAP doesn't describe this, and nobody has tried the app's file there yet, so it may not work. If you use it, compare every row with this table before you file."]


def pages(result, rules, mark=""):
    """The pages of the form that this person needs, in its own order. Part IV of the main form is last, because it adds up the others."""
    t, waits, out = result.totals, waits_for(result), []
    asked = {q.topic for q in [*result.questions, *(q for q, _ in result.settled)]}         # settling one is only a note, so what it says is still to be done
    fill = lambda part, value, how=TYPE: Fill(value, OPEN if waits.get(part) else how)
    base = "евро" if result.currency == "EUR" else "лева"
    health = {part: result.own_health.get(part, ()) for part in ("sales", "income")}
    sold = [s for s in result.sales if s.status in ("taxable", "doubtful")] or [g for g in result.platform_gains if g["gains"] or g["losses"]]

    if t["employment"] or t["withheld"]:
        rows = [["1.1", *(Fill("", YOURS) for _ in range(4))]]
        known = [c for c in result.certificates if c.get("employer") is not None and not c["inside"]]
        if known:
            rows = [[f"1.{n}", fill("salary", c["employer"]) if c["employer"] else "", "", fill("salary", "101"), fill("salary", money(c["income"]))] for n, c in enumerate(known, 1)]
        income, paid = (sum((c[k] for c in known), ZERO) for k in ("income", "paid"))
        own, notes = lambda: Fill("", YOURS) if paid or not known else "", []
        if known and paid:
            notes = ["Row 2 is column 6 of your certificates, and row 5 is column 8, what was paid abroad." + f" Together they are {money(paid)}." * (not waits.get("salary"))]
        out.append(Page("1", "Appendix 1", APPENDICES["1"], "Salary", [
            Table("Част І - Данни за платеца на дохода", ["№ по ред", "ЕИК/Служебен номер от регистъра на НАП", "Наименование/Име на работодателя", "Код на дохода", "Размер на дохода"], ["1", "2", "3", "4", "5"], rows),
            Table("Част II – Формиране на облагаемия доход и на годишната данъчна основа", ["№", "", "Доходи с код 101"], ["1", "2", "3"], [
                ["1", "Придобит облагаем доход от трудови правоотношения", fill("salary", money(income)) if known else own()],
                ["2", "Удържани задължителни осигурителни вноски по реда на КСО и ЗЗО", own()],
                ["5", "Внесени в чужбина задължителни осигурителни вноски за сметка на физическото лице", own()],
                ["6", "Годишна данъчна основа (ред 1 – ред 2 – ред 5)", fill("salary", money(t["employment"]), SUM)],
                ["7", "Годишна данъчна основа (сборът от сумите на ред 6 в колони 3, 4 и 5)", fill("salary", money(t["employment"]), SUM)]], notes),
            Table("Част ІII – Данъци подлежащи на приспадане от данъка върху общата годишна данъчна основа", ["№", "", "Размер"], [], [["1", "Общ размер на удържания данък за доходите от трудови правоотношения от работодателя по реда на ЗДДФЛ …", fill("salary", money(t["withheld"]))]])],
            ["The name of each employer" + ", and the number that is empty here" * any(not c["employer"] for c in known) + "." if known else "The number and name of each employer, the income and the contributions, from their certificates. Code 101 is for an employment contract."], ("salary",)))

    if sold:
        s, costs = lambda value, how=TYPE: fill("sales", money(value), how), Decimal(rules["sale_cost_rate"])
        loans = [g for g in result.platform_gains if g["gains"] or g["losses"]]
        prices = t["sale_price"] - sum((g["gains"] for g in loans), ZERO), t["cost"] - sum((g["losses"] for g in loans), ZERO)
        notes = [f"Columns 3 and 4 are yours: {', '.join(dict.fromkeys(g['platform'] for g in loans))} shows only the gains and losses from sold loans, not their prices. Add up from its list of transactions what you got for them, and what you paid for them."
                 + f" Then add your shares: sold for {money(prices[0])}, bought for {money(prices[1])}." * (any(prices) and not waits.get("sales"))] if loans else []
        total = lambda value: Fill("", YOURS) if loans else s(value)
        coins = any(s.kind == "crypto" for s in sold if s not in loans)
        others = not coins or loans or any(s.kind != "crypto" for s in sold)
        out.append(Page("5", "Appendix 5", APPENDICES["5"], "Sales of shares and loans" if not coins else "Sales of shares, loans and crypto" if others else "Sales of crypto", [
            Table("Част І, Таблица 2", ["№", "Код", "Общ размер на продажните цени при продажба или замяна на финансови активи", "Общ размер на цените на придобиване на финансовите активи от к. 3", "Реализирани през годината печалби …", "Реализирани през годината загуби …"], ["1", "2", "3", "4", "5", "6"], [
                *[["1", "508", total(t["sale_price"]), total(t["cost"]), s(t["gains"]), s(t["losses"])]] * bool(others),
                *[["2", "5082", s(t["crypto_price"]), s(t["crypto_cost"]), s(t["crypto_gains"]), s(t["crypto_losses"])]] * coins,
                ["4", ("Обща сума за годината …", 3), s(t["all_gains"], SUM), s(t["all_losses"], SUM)],
                ["5", ("Разлика между сумата на ред 4 в колона 5 и колона 6 (ако сумата е отрицателна величина, се вписва нула)", 3), (s(t["net_sales"], SUM), 2)],
                ["6", (f"Разходи за дейността ({costs:.0%} от ред 5)".replace("%", " на сто"), 3), (s(t["sale_costs"], SUM), 2)],
                ["7", ("Облагаем доход за имуществото по Таблица 2 (ред 5 – ред 6)", 3), (s(t["taxable_sales"], SUM), 2)]], notes),
            Table("Част ІІ - Формиране на годишната данъчна основа", ["№", "", "Размер"], [], [
                ["1", "Облагаем доход (ред 7 в колона 9 на Таблица 1 + ред 7 на Таблица 2)", s(t["taxable_sales"], SUM)],
                *([row, label, s(x)] for row, label, x in zip("23", OWN_HEALTH, health["sales"], strict=False) if x),
                ["4", "Годишна данъчна основа за доходите от прехвърляне на права или имущество (ред 1 – ред 2 – ред 3)", s(t["sales_base"], SUM)]], [NOT_BELOW.format("4", "2 and 3", "row 1")] * (t["sales_health"] > t["taxable_sales"]))],
            ["Sales of other property, such as a home or a car: table 1.", *[HEALTH.format("Rows 2 and 3 of Part II")] * (not any(health["sales"]))], ("sales",)))

    codes = [c for c in APPENDIX_6 if t[c]]
    if codes:
        s = lambda value, how=TYPE: fill("income", money(value), how)
        row = {"601": "2", "603": "3", "606": "6"}
        out.append(Page("6", "Appendix 6", APPENDICES["6"], "Interest and other income", [
            Table("Част І - Данни за платеца на доходите", ["№ по ред", "Наименование/Име на платеца", "Код на дохода", "Размер на дохода"], ["1", "3", "4", "5"],
                  [[row[c], f"Обща сума на доходите с код {c}, платците на които не са предприятия или самоосигуряващи се лица", c, s(t[c])] for c in codes]),
            Table("Част ІІ - Формиране на облагаемия доход и на годишната данъчна основа", ["№", "", "код", "размер"], ["1", "2", "3", "4"],
                  [["1", "Облагаем доход по чл. 35 от ЗДДФЛ", c, s(t[c])] for c in codes] + [
                      ["2", ("Общ размер на облагаемия доход (сборът на доходите от ред 1 в колона 4)", 2), s(t["other_income"], SUM)],
                      *([row, (label, 2), s(x)] for row, label, x in zip("34", OWN_HEALTH, health["income"], strict=False) if x),
                      ["5", ("Годишна данъчна основа за доходите по чл. 35 от ЗДДФЛ (ред 2 – ред 3 – ред 4)", 2), s(t["income_base"], SUM)]], [NOT_BELOW.format("5", "3 and 4", "row 2")] * (t["income_health"] > t["other_income"]))],
            ["Income that a Bulgarian company or a self-insured person paid you goes in row 1, with their number and name. The tax that they withheld goes in Part III.", *[HEALTH.format("Rows 3 and 4 of Part II")] * (not any(health["income"]))], ("income",)))

    gaps = lacking(result)
    dividends = _listed(result)
    if result.holdings or dividends or gaps:
        tables = []
        if result.holdings or gaps:
            h, rows, count = lambda value: Fill("", OPEN) if value == "?" else fill("holdings", value), [], {}
            for kind, x in workbooks.owned(result):
                count[kind] = count.get(kind, 0) + 1
                rows.append([kind, str(count[kind]), h(x["country"]), h(f"{x['quantity'].normalize():f}"), h(f"{x['acquired']:%d.%m.%Y}"), h(money(x["cost"])), h(money(x["cost_base"])), f"{x['name']}, {x['currency']}"])
            rows += [["", "", *(Fill("", YOURS) for _ in range(5)), "See “Still yours”"]] * bool(gaps)
            tables.append(Table("Част І - Информация за притежаваните към 31 декември на данъчната година акции и дялови участия в дружества в чужбина",
                                ["Вид", "", "Държава", "Брой", "Дата и година на придобиване", "Обща цена на придобиване в съответната валута", f"Обща цена на придобиване в {base}", "Not in the form: which one it is"], ["1", "", "2", "3", "4", "5", "6", ""], rows, _from_file(result, rules, mark)))
        if dividends:
            tables.append(_dividends(result, dividends, waits))
        out.append(Page("8", "Appendix 8", APPENDICES["8"], " and ".join(["shares you own abroad"] * bool(result.holdings or gaps) + ["dividends"] * bool(dividends)).capitalize(), tables,
                        [*gaps, *["The papers that prove the tax in column 9 of Part III. NAP wants them with the return."] * any(d["method"] == "1" or not d["tax_known"] for d in dividends), "A home or other property abroad: Part II."], ("holdings",) * bool(result.holdings) + ("dividends",) * bool(dividends)))

    if result.credits:
        c = lambda value, how=TYPE: fill("credits", value, how)
        out.append(Page("9", "Appendix 9", APPENDICES["9"], "Tax on interest that you already paid abroad", [
            Table("Част ІІ", ["Column 2: country", "Column 3: code", "Column 4: income" if any(health["income"]) else "Columns 4 and 7: income", "Column 8: tax paid abroad", "Column 9: allowed credit", "Column 10: credit used"], [],
                  [[c(x["name"]), c("603"), c(money(x["income"])), c(money(x["counted"])), c(money(x["bulgarian_tax"])), c(money(x["credit"]))] for x in result.credits])],
            [*["Columns 5 to 7: your own health contributions lower the income there."] * any(health["income"]), "Column 11: the number and date of the paper that proves the tax paid abroad."], ("credits",)))

    if t["reliefs"] or t["without_cash"]:
        out.append(Page("10", "Appendix 10", APPENDICES["10"], "Tax reliefs", [
            Table("The sum that row 2 of Part IV takes from here", ["Rows", "Amount"], [], [["Row 11 of Part IX, column 4, and row 1 of Part XI", fill("reliefs", money(t["reliefs"]), SUM)]], lang="en")] if t["reliefs"] else [],
            ["Each relief, from your own papers. The rows must add up to the sum here."] * bool(t["reliefs"])
            + ["If your main employer already used a relief in full, tick it in the table at the top, and fill in only its row of Part IX."] * bool(t["reliefs"] and rules.get("reliefs_at_work")) + ["Part X, for paying without cash."] * bool(t["without_cash"]), ("reliefs",)))

    unsure = lambda p: p.key == "8" and not p.parts             # only what the app doesn't list
    ticks = Page("ticks", "Main form, Part III", "", "Tick the appendices that you need", [
        Table("Част ІІІ – Приложения към декларацията", ["№", "Приложение", ""], [], [[p.key, f"Приложение № {p.key} {APPENDICES[p.key]}", Fill("X", YOURS if unsure(p) else OPEN if all(map(waits.get, p.parts)) else TICK)] for p in out])] if out else [],
        ["Parts I and II: your own details.", *["Appendix 11, if you need it for the loans you gave. The draft says when."] * ("loans_given" in asked),
         "Any other appendix, for income that isn't in your files, such as rent.", "Row 18: how many documents you attach."])
    return [ticks, *out, _part_iv(result, waits)]


NOT_BELOW = "Row {} is 0, because the form allows no sum below 0 there. Rows {} are more than {}."
OWN_HEALTH = "Задължителни осигурителни вноски по чл. 40, ал. 5 от ЗЗО, внесени авансово през годината", "Окончателни осигурителни вноски по чл. 40, ал. 5 от ЗЗО, включително за минали години"
HEALTH = "{} are only for health contributions that you owe yourself on this income (чл. 40, ал. 5 от ЗЗО)."


def _listed(result):
    """The dividends that have a row. One that was paid and then taken back has none."""
    return [d for d in result.dividends if d["gross"] or d["foreign_tax"] or not d["tax_known"]]


def _dividends(result, listed, waits):
    t = result.totals
    unknown = {q.id for q in result.questions} & {*result.unknown_tax}
    whole = waits.get("dividends", 0) > len(unknown)             # something else than the foreign tax of single rows is open
    rows = []
    for n, d in enumerate(listed, 1):
        put = lambda value, sure=True: Fill(value, TYPE if sure and not whole else OPEN)
        known, share = d["tax_known"], d["code"] == "8142"
        price = [put(money(d["cost"])), put(money(max(d["gross"] - d["cost"], ZERO)), known)] if share else ["", ""]
        # By the notes of the form, 9 to 12 stay empty with method 2. Without a method there is no credit, but the total adds up column 12.
        credit = [put(money(d[k]), known) for k in ("foreign_tax", "allowed_credit", "credit")] if d["method"] == "1" or not known else ["", "", ""]
        rows.append([str(n), Fill("", YOURS) if "fund_income" in d["decision"] else put(d["payer"]), put(d["country"], d["country"] != "?"), put(d["code"]), put(d["method"], known), put(money(d["gross"]), known), *price,
                     *(["", "", "", ""] if d["method"] == "2" else [*credit, put(money(d["due"]), known)])])
    lacking = [d["payer"] for d in listed if not d["tax_known"]]
    notes = [f"{', '.join(lacking)}: your documents show only what was left after foreign tax. The form wants the amount before it, so enter that tax in the app first."] * bool(lacking)
    if any("fund_income" in d["decision"] for d in listed):
        notes.append("“Yours” in column 2 is the name of the fund behind Revolut Flexible Cash, because the form asks who paid the income. Revolut's page about Flexible Cash Funds names Fidelity Institutional Liquidity Fund plc. Check that it's yours.")
    if any(d["method"] == "3" and d["due"] for d in listed):
        notes.append("Column 12 has the tax with method 3 too, because the total adds it up. The form's own notes name that column only for methods with a credit.")
    if result.shared_credit:
        notes.append("Some rows use more credit than was paid abroad for them. The form doesn't say how to show that, so ask NAP before you type it in.")
    rows.append([("Обща сума на окончателния данък по чл. 38, ал. 1 от ЗДДФЛ за доходи от дивиденти и ликвидационни дялове от източници в чужбина", 11), Fill(money(t["dividend_tax_due"]), OPEN if waits.get("dividends") or lacking else SUM)])
    return Table("Част ІII – Определяне на дължимия окончателен данък по чл. 38 от ЗДДФЛ за доходи от източници в чужбина", [
        "№", "Наименование на лицето, изплатило дохода", "Държава", "Код вид доход", "Код за прилагане на метод за избягване на двойното данъчно облагане", "Брутен размер на дохода, включително платения данък …", "Документално доказана цена на придобиване …", "Положителна разлика между колона 6 и колона 7 …",
        "Платен данък в чужбина", "Допустим размер на данъчния кредит", "Размер на признатия данъчен кредит", "Дължим данък, подлежащ на внасяне …"], [str(n) for n in range(1, 13)], rows, notes)


def _part_iv(result, waits):
    t, cur = result.totals, result.currency
    off = t["withheld"] + sum((c["credit"] for c in result.credits), ZERO)
    waiting = any(waits.get(part) for part in TAXED)
    same = off == t["withheld"] + t["foreign_credit"]               # otherwise the form would ask back tax that was paid abroad, which the draft doesn't do
    put = lambda value, sure=True: Fill(value, OPEN if waiting or not sure else SUM)
    left = t["left_to_pay"]
    rows = [["1", "Сума от годишните данъчни основи по чл. 17 от ЗДДФЛ …", "4001", put(money(t["base"]))],
            ["2", "Общ размер на данъчните облекчения …", "4002", put(money(t["reliefs"]))],
            ["3", "Обща годишна данъчна основа (ред 1 – ред 2)", "4003", put(money(t["after_reliefs"]))],
            ["4", "Данък върху общата годишна данъчна основа (ред 3 х 10%)", "4004", put(money(t["tax"]))],
            ["5", "Размер на данъчното облекчение за извършени безкасови плащания …", "4005", put(money(t["without_cash"]))],
            ["6", "Данъци подлежащи на приспадане от данъка върху общата годишна данъчна основа …", "4006", put(money(off), same)],
            ["7", "Данък върху общата годишна данъчна основа, намален със сумите по ред 5 и ред 6 (ред 4 – ред 5 – ред 6)", "4007", put(money(left), same)]]
    notes = []
    if left > 0:
        rows += [["9", "Дължим данък за довнасяне", "4009", put(money(left), same)], ["10", "Отстъпка …", "4010", put(money(t["discount"]), same)],
                 ["11", "Дължим данък за довнасяне, намален с отстъпката (ред 9 – ред 10)", "4011", put(f"{t['due']}", same)]]
        notes.append(f"Row 10 is only for you if you file online and pay by 31 March, and owe nothing else. If not, leave it empty and write {t['due_late'] if same and not waiting else 'row 9 without the cents'} in row 11.")
    elif left < 0:
        rows.append(["12", "Надвнесен данък", "4012", put(f"{abs(t['due'])}", same)])
        notes.append("Below row 12, tick what NAP should do with this money.")
    elif same:
        notes.append("Nothing to pay and nothing to get back, so rows 9 to 12 stay empty.")
    if not same:
        notes.append("More tax was paid abroad on your interest than the Bulgarian tax that is left. The form doesn't say what to write then, so ask NAP before you fill in rows 6 to 12.")
    owed = []
    if waiting or not same:
        owed.append("the income tax, when it's known")
    elif t["due_late"] > 0:
        owed.append(f"{t['due_late']} {cur} of income tax, or {t['due']} if you file online and pay it by 31 March")
    if t["dividend_tax_due"] or waits.get("dividends") and result.dividends:
        sure = not waits.get("dividends") and all(d["tax_known"] for d in result.dividends)
        owed.append(f"{money(t['dividend_tax_due'])} {cur} of tax on dividends" if sure else "the tax on dividends, when it's known")
    pay = [f"Pay by 30 April {result.year + 1}: {'. And '.join(owed)}." + f" You pay in euro, 1 for {LEV_PER_EURO} leva." * (cur == "BGN")] if owed else []
    return Page("total", "Main form, Part IV", "", "The tax. These figures come from the other pages", [
        Table("Част ІV – Изчисляване на данъка върху общата годишна данъчна основа", ["№", "", "Код", "Размер"], [], rows, notes)], ["Row 8: only if you paid tax in advance yourself, for example on rent.", *pay], ("totals",))


CSS = """
.nap{border-collapse:collapse;width:auto;min-width:min(100%,560px);background:var(--card);font-size:14px}.nap th,.nap td{border:1px solid var(--soft);padding:7px 8px;text-align:center;vertical-align:middle;font-weight:500}.nap th{font-size:13px;line-height:1.3;max-width:180px}
.nap td{font-variant-numeric:tabular-nums}.nap td.l{text-align:left;max-width:380px}.nap .no td{color:var(--soft);font-size:13px;padding:2px}
.nap button{display:block;width:100%;min-height:44px;border:2px solid var(--go);border-radius:6px;background:color-mix(in srgb,var(--go) 16%,var(--card));padding:4px 10px;font-weight:700;font-size:16px;line-height:1.25;white-space:nowrap}.nap button.name{white-space:normal;min-width:130px}.nap button small{display:block;color:var(--go);font-size:13px;font-weight:600}
.nap button.sum{border:1px dashed var(--soft);background:none;font-weight:600}.nap button.sum small{color:var(--soft)}.nap button.did{background:var(--go);color:var(--on)}.nap button.did small{color:inherit}.nap .wait{color:var(--wait);font-weight:700;white-space:nowrap}
.sheet{display:grid;grid-template-columns:28px 1fr auto;gap:4px 16px;align-items:center;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin:12px 0}.sheet+.sheet{margin-top:0;border-top-left-radius:0;border-top-right-radius:0}.sheet:has(+.sheet){margin-bottom:0;border-bottom:0;border-bottom-left-radius:0;border-bottom-right-radius:0}.sheet i{width:28px;height:28px;border-radius:50%;display:grid;place-items:center;font-style:normal;font-size:14px;font-weight:700;border:1px solid var(--line);color:var(--soft)}
.sheet.ok i{background:var(--go);color:var(--on);border-color:transparent}.sheet small{display:block}.sheet .wait{color:var(--wait);font-size:14px;font-weight:600}.sheet .wait::before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;background:currentColor;margin-right:8px}
.guide h3{margin:22px 0 8px}.guide summary h3{margin:0}.swipe{display:none}@media(max-width:700px){.swipe{display:block}}.guide ul{margin:6px 0;padding-left:20px}.guide li{margin:4px 0}.guide .turn{display:flex;justify-content:space-between;gap:10px;margin:22px 0}
"""

# One page at a time, copying with one tap, and what is done. The file remembers that in the browser that opened it, as a number
# made from the figures and not the figures themselves, so a changed figure opens the page again.
SCRIPT = """const formGuide = (root, name, read = x => x.textContent) => {
  let done = {}, now = {}; try { done = name && JSON.parse(localStorage.getItem(name)) || {}; } catch {}
  const keep = () => { try { if (name) localStorage.setItem(name, JSON.stringify(done)); } catch {} };
  const all = (q) => [...root.querySelectorAll(q)], number = (page) => [...page.children].filter(x => !x.matches("details, .turn")).map(read).join("|").split("").reduce((n, c) => (n * 31 + c.charCodeAt(0)) | 0, 7);
  const open = (key) => { all("[data-page]").forEach(p => p.hidden = p.dataset.page !== key); all(".sheet").forEach(s => { const ok = done[s.dataset.of] === now[s.dataset.of]; s.classList.toggle("ok", ok); s.querySelector("i").textContent = ok ? "✓" : s.dataset.n; }); };
  root.addEventListener("click", (ev) => {
    const b = ev.target.closest("button"); if (!b) return;
    if (b.dataset.done) { done[b.dataset.done] = now[b.dataset.done]; keep(); }
    if (b.dataset.open) { open(b.dataset.open); scrollTo(0, 0); }
    if (b.dataset.value !== undefined) {
      const put = (e) => { e.clipboardData.setData("text/plain", b.dataset.value); e.preventDefault(); ok = true; }; let ok = false;
      document.addEventListener("copy", put); document.execCommand("copy"); document.removeEventListener("copy", put);
      if (ok) { b.classList.add("did"); b.querySelector("small").textContent = "Copied"; } else b.querySelector("small").textContent = "Select and copy it";
    }
  });
  return () => { now = Object.fromEntries(all("[data-page]").map(p => [p.dataset.page, number(p)])); open("list"); };
};"""


def _own(text):
    """What the app itself says inside a table of the form is in English, like the rest of the page."""
    return " lang=en" * text.startswith(("Not in the form", "See “"))


def _html(cell):
    cell, across = _cell(cell)
    wide = f" colspan={across}" * (across > 1)
    if not isinstance(cell, Fill):
        return f"<td{wide}{' class=l' if len(cell) > 8 else ''}{_own(cell)}>{e(cell)}</td>"
    if cell.how == OPEN:
        return f"<td{wide}><span class=wait lang=en>not ready</span></td>"
    if cell.how in (YOURS, TICK):
        return f"<td{wide}><b lang=en>{'yours' if cell.how == YOURS else e(cell.value)}</b></td>"
    kind = "sum" if cell.how == SUM else "name" if len(cell.value) > 12 else ""
    return f"<td{wide}><button type=button{f' class={kind}' * bool(kind)} data-value='{e(cell.value)}'>{e(cell.value)}<small lang=en>Copy</small></button></td>"


def _table(t):
    head = "".join(f"<th{_own(h)}>{e(h)}</th>" for h in t.heads)
    rows = "".join("<tr>" + "".join(map(_html, row)) + "</tr>" for row in t.rows)
    numbers = f"<tr class=no>{''.join(f'<td>{n}</td>' for n in t.numbers)}</tr>" if t.numbers else ""
    return (f"<h3 lang={t.lang}>{e(t.title)}</h3><div class=scroll><table class=nap lang={t.lang}><tr>{head}</tr>{numbers}{rows}</table></div>"
            + f"<p class='soft{' swipe' * (len(t.heads) < 9)}'>Move the table sideways to see all of it.</p>" * (len(t.heads) > 4)
            + "".join(f"<p class=soft>{e(n)}</p>" for n in t.notes))


def there(rules, mark=""):
    """If there is a form to fill in: the year is over, and its form was compared with this file."""
    return bool(rules.get("guide")) and mark != "preliminary"


def body(result, rules, mark="", held=report.YEAR_END):
    """The inside of the guide. Its script shows one page at a time."""
    if not rules.get("guide"):
        return f"<p class=msg>This guide isn't ready for {result.year}: nobody has compared it with the form of that year yet.</p>"
    if mark == "preliminary":
        return f"<p class='msg warn'>{result.year} isn't over yet, so there is nothing to type in. Make the draft again in January.</p>"
    sheets, made, older = pages(result, rules, mark), report.sections(result, rules, held), rules.get("guide_older", ())
    rows = ""
    for n, p in enumerate(sheets, 1):
        more = f"<small>From the form for {result.year - 1}</small>" * (p.key in older) + "<span class=wait>Not ready</span>" * p.open
        rows += f"<div class=sheet data-of={p.key} data-n={n}><i>{n}</i><div><b>{e(p.title)}</b><small>{e(p.lead)}</small>{more}</div><button type=button data-open={p.key} aria-label='Open {e(p.title)}'>Open</button></div>"
    left = sum(q.id not in result.unproven for q in result.questions)            # a mark without a proof counts, so no figure waits for that one
    unproven = f"<p class='msg warn'>{said}</p>" if (said := report.no_proof(result)) else ""
    out = [f"<section data-page=list><h2>Type it into NAP's form</h2><p class=soft>You need these pages.</p>{rows}"
           + (f"<p class='msg warn'>{left} question{'s are' if left > 1 else ' is'} still open. Figures that can change because of {'them' if left > 1 else 'it'} say “not ready”.</p>" if left else "") + unproven
           + "<p class=soft>Nobody has tried this on NAP's site yet. If it shows another figure than the one here, stop and compare.</p></section>"]
    for n, p in enumerate(sheets):
        after = sheets[n + 1] if n + 1 < len(sheets) else None
        ahead = e(after.title) if after else ""
        turn = f"data-open={after.key if after else 'list'}>" + (f"Next: {ahead}" if p.open else f"Done, next: {ahead}" if ahead else "Done")
        turn = "" if p.open and not after else f"<button type=button class=go {'' if p.open else f'data-done={p.key} '}{turn}</button>"     # what isn't ready can't be done
        fills = [c for t in p.tables for row in t.rows for c, _ in map(_cell, row) if isinstance(c, Fill)]
        out.append(f"<section data-page={p.key} hidden><h2>{e(p.title)}</h2>" + f"<p class=soft lang=bg>{e(p.words)}</p>" * bool(p.words)
                   + f"<p class='msg warn'>This is the form for {result.year - 1}. Nobody has compared it with {e(p.title)} for {result.year} yet, so compare the rows and columns.</p>" * (p.key in older) + unproven * (p.key in ("5", "total"))
                   + "".join(map(_table, p.tables))
                   + ("<p class=soft>Type the green ones. The others are sums that NAP's page may work out itself.</p>" if {c.how for c in fills} >= {TYPE, SUM} else "")
                   + (f"<h3>Still yours</h3><ul>{''.join(f'<li>{e(y)}</li>' for y in p.yours)}</ul>" if p.yours else "")
                   + (f"<details class=group><summary><h3>Where these figures come from</h3></summary>{''.join(made[k] for k in p.parts if k in made)}</details>" if any(k in made for k in p.parts) else "")
                   + f"<div class=turn><button type=button data-open=list>All pages</button>{turn}</div></section>")
    return f"<div class=guide>{''.join(out)}</div>"


def as_html(result, rules, mark="", held=report.YEAR_END):
    """A file of its own in the year folder. It works without the app and without the internet."""
    from .screen import CSS as SCREEN
    title = f"NAP's form for {result.year}"
    return (f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><meta http-equiv=Content-Security-Policy content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'\">"
            f"<title>{title}</title><style>{SCREEN}{CSS}</style><main id=guide><h1 style='margin-top:20px'>{title}</h1>{f'<p class=q>{report.marked(mark)}</p>' if mark else ''}{body(result, rules, mark, held)}</main>"
            f"<script>{SCRIPT}\nformGuide(document.getElementById('guide'), 'bgtax {result.year} {mark}')();</script></html>")
