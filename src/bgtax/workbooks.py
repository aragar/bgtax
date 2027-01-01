"""The yearly folder: copies of the statements and the four summary workbooks.

Layout: `<filing year>/` holds the documents of the income year before it. Each table has one row per
transaction, with a summary next to it whose rows are the rows of the declaration.
"""
import csv
import filecmp
import shutil
from collections import defaultdict
from datetime import date
from decimal import Decimal
from itertools import count

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.table import Table, TableStyleInfo

from .engine import COUNTRY, FREE, HOME, load_rules
from .history import LIST
from .model import COIN
from .readers.pdf import is_sheet

NAMES = {"ibkr-trades": "IBKR_Trades", "ibkr-activity": "IBKR_EN_EUR_508_{dividend}", "ibkr-csv": "IBKR_EN_EUR_508_{dividend}", "iuvo": "P2P_iuvo_{cur}_603_508_606",
         "mintos": "P2P_mintos_EUR", "mintos-csv": "P2P_mintos_EUR", "bondora": "P2P_bondora_EUR", "robocash": "P2P_robocash_EUR_603", "lendermarket": "P2P_lendermarket_EUR_603_606",
         "peerberry": "P2P_peerberry_EUR_603", "crowdestor": "P2P_crowdestor_EUR_603_508_606", "debitum": "P2P_debitum_EUR_603_606",
         "amundi": "Amundi_EN_8{label}", "revolut-flexible-cash": "Revolut_FlexibleCash_{year}_{fund}",
         "revolut-securities": "Revolut_Securities_{year}_508_{dividend}", "revolut-excel": "Revolut_Securities_{year}_508_{dividend}", "revolut-profit-loss": "Revolut_Securities_PnL_{year}_{dividend}", "revolut-crypto": "Revolut_Crypto_{year}_5082_606",
         "trading212": "Trading212_{year}_508_{dividend}", "etoro": "eToro_{year}_508_{dividend}", "certificate": ""}
TABLES = "ibkr-csv", "revolut-excel", "revolut-profit-loss", "revolut-crypto", "trading212", "etoro", "mintos-csv"
BOLD, FILL = Font(bold=True), PatternFill("solid", fgColor="D9E6F2")
FOR_NAP = "Приложение 8 за НАП {}.xlsx"
MONEY, DATE = "#,##0.00", 'dd.mm.yyyy "г."'


class Sheet:
    def __init__(self, title, widths):
        self.book = Workbook()
        self.ws = self.book.active
        self.ws.title = title
        for col, width in zip("BCDEFGHIJKLMNOP", widths, strict=False):
            self.ws.column_dimensions[col].width = width
        self.tables = 0

    def put(self, row, col, value, fmt=None, head=False):
        c = self.ws.cell(row, col, float(value) if isinstance(value, Decimal) else value)
        if isinstance(value, str) and not value.startswith("=ref:") and value[:1] in "=+-@" and value not in ("", "-"):
            c.data_type = "s"            # names come from statements, so they are never formulas
        if fmt:
            c.number_format = fmt
        if head:
            c.font, c.fill = BOLD, FILL
        return c

    def formula(self, row, col, text, fmt=MONEY, head=False):
        c = self.ws.cell(row, col, text)
        c.number_format = fmt
        if head:
            c.font, c.fill = BOLD, FILL

    def head(self, row, col, names):
        for i, n in enumerate(names):
            self.put(row, col + i, n, head=True)

    def table(self, first, last, cols):
        self.tables += 1
        t = Table(displayName=f"Table_{self.tables}", ref=f"B{first}:{chr(65 + cols)}{last}")
        t.tableStyleInfo = TableStyleInfo(name="TableStyleLight9", showRowStripes=True)
        self.ws.add_table(t)


def _rate_sheet(s, currency, rates, year, base):
    """Daily rates of the year. Returns the sheet name, or None when there is nothing to look up."""
    days = sorted(d for c, d in rates.eur if c == currency and d.year == year)
    if not days:
        return None
    ws = s.book.create_sheet(f"Курс {currency} {year}")
    ws.append(["Период", None, currency])
    ws.append(["", None, "за", f"в {base}"])
    for d in days:
        ws.append([d, None, 1, float(rates.convert(Decimal(1), currency, d, base))])
        ws.cell(ws.max_row, 1).number_format = DATE
    ws.column_dimensions["A"].width = 14
    return ws.title


def _rate(s, row, col, date_cell, day, currency, base, rates, sheets):
    """Looked up when the day is in the rate sheet, typed in otherwise. A day off takes the rate before it."""
    sheet = sheets.get(currency)
    first = min((d for c, d in rates.eur if c == currency and sheet and d.year == int(sheet[-4:])), default=None)
    if sheet and day and first and day >= first and day.year == int(sheet[-4:]):
        last = s.book[sheet].max_row
        s.formula(row, col, f"=VLOOKUP({date_cell},'{sheet}'!$A$3:$D${last},4,TRUE)", "0.000000")
    else:
        s.put(row, col, rates.convert(Decimal(1), currency, day or date.today(), base), "0.000000")


def sales(result, rates, names):
    base, s = result.currency, Sheet("Капиталови Продажби", (31, 10, 14, 17, 14, 17, 16, 16, 6, 31, 17, 17, 17))
    sheets = {c: _rate_sheet(s, c, rates, result.year, base) for c in sorted({x.currency for x in result.sales} - {base, "EUR", "BGN"})}
    groups = defaultdict(list)
    for x in result.sales:
        kind = {"option": "Опции", "bond": "Облигации", "crypto": "Криптоактиви"}.get(x.kind, "Акции")
        by_you = 4 if x.unproven else 3 if x.status == "exempt" and {*FREE} & {*x.decisions} else 0
        groups[by_you or {"taxable": 0, "doubtful": 1, "exempt": 2, "not counted": 5}[x.status], kind, x.currency].append(x)
    notes = {0: "", 1: " (непотвърдени)", 2: " (необлагаеми, регулиран пазар или пазар за растеж)", 3: " (необлагаеми, отбелязани от вас)", 4: " (необлагаеми, отбелязани от вас БЕЗ ДОКАЗАТЕЛСТВО)", 5: " (не се отчитат)"}
    row = 6
    for (order, kind, currency), items in sorted(groups.items()):
        s.put(row, 2, f"{kind} {currency}{notes[order]}").font = BOLD
        head = row + 1
        s.head(head, 2, ["Company", "Stocks", "Date", "Total", "Курс за деня", base, "Продажна", "Придобивна"])
        r = head + 1
        order_names = []
        for x in items:
            name = names.get(x.symbol, x.symbol)
            if name not in order_names:
                order_names.append(name)
            rows = [(-x.quantity, x.day, x.amount, x.currency)] + [(m["quantity"], m["day"], -m["amount"], m["currency"]) for m in x.matches]
            for n, (quantity, day, amount, cur) in enumerate(rows):
                s.put(r, 2, name)
                s.put(r, 3, quantity, "#,##0.########" if x.kind == "crypto" else "#,##0.####")
                s.put(r, 4, day or "средна цена", DATE)
                s.put(r, 5, amount, f'#,##0.00 "{cur}"')
                _rate(s, r, 6, f"D{r}", day, cur, base, rates, sheets)
                s.formula(r, 7, f"=E{r}*F{r}")
                s.formula(r, 8, f"=G{r}" if n == 0 else '=""')
                s.formula(r, 9, '=""' if n == 0 else f"=-G{r}")
                r += 1
        last = r - 1
        s.table(head, last, 8)
        s.head(head, 11, ["Company", f"Сума {base}", "Сума Продажна", "Сума Придобивна"])
        for i, name in enumerate(order_names, head + 1):
            s.put(i, 11, name)
            for col, src in ((12, "G"), (13, "H"), (14, "I")):
                s.formula(i, col, f"=SUMIF($B${head + 1}:$B${last},$K{i},{src}${head + 1}:{src}${last})")
        total = head + 1 + len(order_names)
        s.put(total, 11, "Общо", head=True)
        for col in "LMN":
            s.formula(total, ord(col) - 64, f"=SUM({col}{head + 1}:{col}{total - 1})", head=True)
        row = max(r, total + 1) + 2
    return s.book


def _by_country(s, head, last, keys, columns):
    """Summary with a total per country, as in the earlier workbooks."""
    first, r, totals = head + 1, head + 1, []
    for country in sorted({k[0] for k in keys}):
        start = r
        for c, name in sorted(k for k in keys if k[0] == country):
            s.put(r, 11, c)
            s.put(r, 12, name)
            for col, (make, fmt) in columns.items():
                s.formula(r, col, make(r, first, last), fmt)
            r += 1
        s.put(r, 11, f"{country} общо", head=True)
        s.put(r, 12, None, head=True)
        for col, (_, fmt) in columns.items():
            letter = chr(64 + col)
            s.formula(r, col, f"={'MAX' if fmt == DATE else 'SUM'}({letter}{start}:{letter}{r - 1})", fmt, head=True)
        totals.append(r)
        r += 1
    s.put(r, 11, "Общо", head=True)
    s.put(r, 12, None, head=True)
    for col, (_, fmt) in columns.items():
        letter = chr(64 + col)
        s.formula(r, col, ("=MAX(" if fmt == DATE else "=SUM(") + ",".join(f"{letter}{t}" for t in totals) + ")", fmt, head=True)
    return r


def _sumifs(col):
    return lambda r, a, b: f"=SUMIFS({col}${a}:{col}${b},$C${a}:$C${b},$K{r},$B${a}:$B${b},$L{r})"


def dividends(result, records, rates):
    base, s = result.currency, Sheet("Дивиденти", (33, 12, 14, 12, 11, 13, 13, 13, 4, 15, 33, 14, 16, 18))
    items, country_of = [d for d in [*records.dividends, *result.fund_dividends] if result.place(d) != HOME], lambda d: COUNTRY.get(result.place(d), "?")
    sheets = {c: _rate_sheet(s, c, rates, result.year, base) for c in sorted({d.currency for d in items} - {base, "EUR", "BGN"})}
    s.put(5, 2, "Дивидент").font = BOLD
    s.head(8, 2, ["Компания", "Държава", "Дата", "Дивидент", "Данък", "Курс", base, f"Данък {base}"])
    for r, d in enumerate(sorted(items, key=lambda d: (d.paid, d.payer)), 9):
        s.put(r, 2, d.payer)
        s.put(r, 3, country_of(d))
        s.put(r, 4, d.paid, DATE)
        s.put(r, 5, d.gross, f'#,##0.00 "{d.currency}"')
        s.put(r, 6, "неизвестен" if d.after_tax else d.tax, f'#,##0.00 "{d.currency}"')
        _rate(s, r, 7, f"D{r}", d.paid, d.currency, base, rates, sheets)
        s.formula(r, 8, f"=E{r}*G{r}")
        if not d.after_tax:
            s.formula(r, 9, f"=F{r}*G{r}")
    if unknown := sorted({d.payer for d in items if d.after_tax}):
        s.put(6, 2, f"Данъкът в чужбина не е известен: {', '.join(unknown)}. Сумите им може да са след данък.")
    if items:
        last = 8 + len(items)
        s.table(8, last, 8)
        s.head(8, 11, ["Държава", "Компания", f"Сума {base}", f"Сума Данък {base}", "Кредитен Лимит"])
        own = defaultdict(Decimal)          # where the treaty has its own rule for dividends
        for d in result.dividends:
            if d["treaty"]:
                own[d["country"], d["payer"]] += d["allowed_credit"]
        limit = lambda r, a, b: float(own[k]) if (k := (s.ws.cell(r, 11).value, s.ws.cell(r, 12).value)) in own else f"=M{r}*0.05"
        _by_country(s, 8, last, {(country_of(d), d.payer) for d in items}, {13: (_sumifs("H"), MONEY), 14: (_sumifs("I"), MONEY), 15: (limit, MONEY)})
    return s.book


def holdings(result, records, rates):
    base, s = result.currency, Sheet("Притежавани Акции и Дялове", (33, 12, 11, 14, 16, 13, 14, 4, 4, 15, 33, 12, 16, 15, 15))
    sheets = {c: _rate_sheet(s, c, rates, result.year, base) for c in sorted({h["currency"] for h in result.holdings} - {base, "EUR", "BGN"})}
    groups = defaultdict(list)
    for h in result.holdings:
        groups["Дялове" if h["fund"] else "Акции", h["currency"]].append(h)
    row = 7
    for (kind, currency), items in sorted(groups.items()):
        s.put(row, 2, f"{kind} {currency}").font = BOLD
        head = row + 1
        s.head(head, 2, ["Компания", "Държава", "Брой", "Дата", "Цена", "Курс", base])
        for r, h in enumerate(items, head + 1):
            s.put(r, 2, h["name"])
            s.put(r, 3, h["country"])
            s.put(r, 4, h["quantity"], "#,##0.####")
            s.put(r, 5, h["acquired"], DATE)
            s.put(r, 6, h["cost"], f'#,##0.00 "{currency}"')
            _rate(s, r, 7, f"E{r}", h["acquired"], currency, base, rates, sheets)
            s.formula(r, 8, f"=F{r}*G{r}")
        last = head + len(items)
        s.table(head, last, 7)
        s.head(head, 11, ["Държава", "Компания", "Сума Брой", "Последна Дата", "Сума Цена", f"Сума {base}"])
        newest = lambda r, a, b: f"=SUMPRODUCT(MAX(($C${a}:$C${b}=$K{r})*($B${a}:$B${b}=$L{r})*E${a}:E${b}))"
        end = _by_country(s, head, last, {(h["country"], h["name"]) for h in items},
                          {13: (_sumifs("D"), "#,##0.####"), 14: (newest, DATE), 15: (_sumifs("F"), MONEY), 16: (_sumifs("H"), MONEY)})
        row = max(last, end) + 3
    return s.book


def for_nap(result):
    """The rows of Appendix 8, Part I, in the layout that people used for the import on NAP's site. Its last column was in leva then. NAP doesn't describe it: docs/law/notes.md."""
    book = Workbook()
    ws = book.active
    ws.append(["Акции", "Държава", "Брой", "дата", "цена", "цена в евро" if result.currency == "EUR" else "цена в лв."])
    for kind, h in owned(result):
        ws.append([kind, h["country"], h["quantity"], h["acquired"], h["cost"], h["cost_base"]])
        ws.cell(ws.max_row, 4).number_format = DATE
        ws.cell(ws.max_row, 5).number_format = ws.cell(ws.max_row, 6).number_format = "0.00"
    for col, width in zip("ABCDEF", (10, 24, 12, 14, 14, 14), strict=True):
        ws.column_dimensions[col].width = width
    return book


def owned(result):
    """The rows of Appendix 8, Part I, in the order of the form: (its word for the kind, the share)."""
    return [("Дялове" if h["fund"] else "Акции", h) for h in sorted(result.holdings, key=lambda h: h["fund"])]


def p2p(result):
    base, s = result.currency, Sheet("Sheet1", (13, 13, 13, 13, 13))
    s.ws.column_dimensions["A"].width = 34
    rows = defaultdict(lambda: defaultdict(Decimal))
    for i in result.income:
        rows[i["currency"], i["platform"]][i["code"]] += i["original"]
    for g in result.platform_gains:
        rows[g["currency"], g["platform"]]["508"] += g["net"]
    row, totals = 2, []
    codes = ["603", "508", "606"] + ["601"] * any("601" in x for x in rows.values())
    columns = [*zip("BCDE", codes, strict=False)]
    for currency in sorted({c for c, _ in rows}):
        s.head(row, 2, codes)
        first = row = row + 1
        for name in sorted(n for c, n in rows if c == currency):
            s.put(row, 1, f"{name} {currency}")
            for col, code in enumerate(codes, 2):
                s.put(row, col, rows[currency, name][code], f'#,##0.00 "{currency}"')
            row += 1
        s.put(row, 1, "Общо", head=True)
        for col, _ in columns:
            s.formula(row, ord(col) - 64, f"=SUM({col}{first}:{col}{row - 1})", f'#,##0.00 "{currency}"', head=True)
        if currency != base:
            row += 1
            s.put(row, 1, base, head=True)
            for col, code in columns:
                rate = {("EUR", "BGN"): "*1.95583", ("BGN", "EUR"): "/1.95583"}.get((currency, base))
                if rate:
                    s.formula(row, ord(col) - 64, f"={col}{row - 1}{rate}", f'#,##0.00 "{base}"', head=True)
                else:                    # another currency: the amounts were converted by their dates
                    s.put(row, ord(col) - 64, sum((i["amount"] for i in result.income if i["currency"] == currency and i["code"] == code), Decimal(0))
                          + sum((g["gains"] - g["losses"] for g in result.platform_gains if g["currency"] == currency and code == "508"), Decimal(0)), MONEY, head=True)
        totals.append(row)
        row += 2
    if len(totals) > 1:
        s.put(row, 1, "Общо", head=True)
        for col, _ in columns:
            s.formula(row, ord(col) - 64, "=" + "+".join(f"{col}{t}" for t in totals), f'#,##0.00 "{base}"', head=True)
    return s.book


def named(name, mark):
    """`Чернова 2026.html` becomes `Чернова 2026 example.html`, so the file says what it is after it leaves its folder."""
    stem, dot, end = name.rpartition(".")
    return f"{stem} {mark}{dot}{end}" if mark else name


def folder_name(year, mark=""):
    return f"{year + 1} {mark}".strip()


def write_year(out, documents, result, records, rates, replace=False, mark="", says=("", ""), until=None, for_site=False):
    """Create `<out>/<filing year>/`. Nothing that is already there is overwritten unless asked. mark: a word for a draft that can't be filed.
    for_site: also write the list of shares for NAP's site."""
    folder, year = out / folder_name(result.year, mark), result.year
    names = {h.symbol: h.name for h in records.holdings} | records.names
    books = {"P2P Обобщение.xlsx": p2p(result), f"Дивиденти {year}.xlsx": dividends(result, records, rates),
             f"Капиталови Продажби {year}.xlsx": sales(result, rates, names),
             f"Притежавани Акции и Дялове {year}.xlsx": holdings(result, records, rates)}
    for book in books.values() if mark else ():
        first = book.create_sheet(mark.upper(), 0)
        first["A1"], first["A2"] = says
        first["A1"].font = Font(bold=True, size=20, color="B00020")
        first.sheet_properties.tabColor = "B00020"
        for sheet in book:
            sheet.sheet_view.tabSelected = sheet is first
        book.active = 0
    if until:
        books[f"Притежавани Акции и Дялове {year}.xlsx"].active["B2"] = f"Не е към 31.12.{year}: има извлечение само до {until:%d.%m.%Y}, а дните след него липсват."
    books = {named(name, mark): book for name, book in books.items()} | ({FOR_NAP.format(year): for_nap(result)} if for_site else {})
    left = named(f"Покупки за {year + 1}{f' до {until}' * bool(until)}.csv", mark)      # opening_purchases of the next year, which doesn't take one with a mark
    lists = [p.name for p in folder.glob("*.csv") if not mark and (m := LIST.fullmatch(p.name)) and int(m[1]) == year + 1]
    there = [n for n in dict.fromkeys((*books, left, *lists, FOR_NAP.format(year))) if (folder / n).exists()]
    if there and not replace:
        raise FileExistsError(f"{folder} already has {', '.join(there)}. Use --replace to write them again.")
    folder.mkdir(parents=True, exist_ok=True)
    dividend = load_rules(year)["dividend_code"]
    fund = "603" if any(i["decision"] == "fund_income" for i in result.income) else dividend         # the code that you chose for it
    for kind, path, label in documents:
        name = NAMES[kind].format(cur=label or "EUR", label=label, year=year, dividend=dividend, fund=fund) + (path.suffix.lower() if kind not in TABLES else ".xlsx" if is_sheet(path) else ".csv")         # a phone can give them another ending
        target = original = folder / named(path.name if kind == "certificate" or kind == "amundi" and label is None else name, mark if mark == "example" else "")      # a real statement keeps its name
        for n in count(2):
            if not target.exists():      # an original document is never overwritten
                shutil.copy2(path, target)
            if filecmp.cmp(path, target, shallow=False):
                break
            target = original.with_stem(f"{original.stem} {n}")          # another account
    for name, book in books.items():
        book.save(folder / name)
    for name in {*lists} - {left}:           # from a draft with another last day. Next year would take the wrong one
        (folder / name).unlink()
    if not for_site:                         # one from an earlier draft would have shares that a question is open about now
        (folder / FOR_NAP.format(year)).unlink(missing_ok=True)
    with open(folder / left, "w", encoding="utf-8-sig", newline="") as f:
        rows = csv.DictWriter(f, ["symbol", "isin", "acquired", "quantity", "cost", "currency", "deductible", "deductible_currency", "source", "platform", "broker", "now_at", *["interest", "deductible_interest"] * any(x["interest"] or x["deductible_interest"] for x in result.purchases_left)], extrasaction="ignore")         # only a bond has interest that came with its price
        rows.writeheader()
        rows.writerows(x for x in result.purchases_left if not x["symbol"].endswith(COIN))           # a file of coins is always for all time
    return folder
