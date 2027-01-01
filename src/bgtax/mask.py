"""A copy of a statement that keeps its layout and nothing about its owner, for reporting one that the app can't read.

Only words from the lists here stay. Every other word, number and date is replaced by an invented one of the same shape, so a word that
nobody thought of is hidden and not leaked.
"""
import csv
import io
import re
import secrets
import traceback
import unicodedata
from datetime import date
from itertools import pairwise

from .readers import ibkr, ibkr_csv
from .readers.pdf import UnreadableStatement
from .recognise import SHEET

MONTHS = ibkr.MONTHS
# Without NOK and HKD, which are also symbols of shares. The others are hidden where the symbol of a share stands.
CODES = "EUR USD GBP BGN PLN CHF SEK CZK DKK CAD AUD JPY".split()
_CODE = rf"(?:{'|'.join(CODES)})"
SYMBOL = re.compile(rf"(?<=^Total ){_CODE}(?= \((?:Bought|Sold)\))|(?<=\d\d:\d\d:\d\d ){_CODE}(?= [A-Z])|(?<=\d\d:\d\d:\d\d GMT ){_CODE}(?= [A-Z])|(?<=\d\d:\d\d:\d\d \d{{4}}-\d\d-\d\d ){_CODE}(?= [A-Z])"
                    rf"|\b{_CODE}(?=\()|(?<![\w.])(?<!Currency ){_CODE}(?= \d{{4}}-\d\d-\d\d, \d\d:\d\d:\d\d | \d\d[A-Z]{{3}}\d\d )|^(?!EUR){_CODE}(?=(?: -?[\d,]+(?:\.\d+)?){{4,}}|\s\d{{4}}-\d\d-\d\d)")
MOST = 200                                    # rows of a statement that the app doesn't know: enough to see how it is laid out
HIDDEN = "\ue000"                             # no statement has it, because `text` takes such signs out
UNIT = rf"(?:€|US\$|\$|£|(?:{'|'.join(CODES)})\b)"

# Headings and names of rows. They stay wherever they stand, because two words in this order are not a person or a place.
PHRASES = [line for line in """
Trade Confirmation Report|Activity Statement|Interactive Brokers|Financial Instrument Information|Equity and Index Options|Open Positions|Cash Report|Cash rows|Base Currency Summary
Change in Dividend Accruals|Corporate Actions|Forex Balances|Broker Interest Paid and Received|Withholding Tax|Other Fees|Transaction Fees|Sales Tax|Starting Cash|Ending Cash|Ending Settled Cash
Cash Dividend|Ordinary Dividend|Bonus Dividend|Payment in Lieu of Dividend|Credit Interest for|Debit Interest for|per Share|US Tax|Total Securities Futures|Positions Value|Portfolio breakdown
Trades (Sales)|Trades (Purchase)|Account Statement|Revolut Securities Europe UAB|Revolut Securities|Trade - Market|Trade - Limit|Stock split|Cash top-up|Cash withdrawal|Robo management fee|Custody fee
Flexible Cash Funds Statement|Flexible Cash Funds|Total Earned Interest|Opening Balance|Closing Balance|Total Value purchased|Total Value sold|Total Withdrawn Interest|Total Reinvested Interest
Total Fees|Service Fee Charged|Interest PAID|Interest Reinvested|Mintos Marketplace|Reporting year|Account statement|had the following account balance|Smart Cash|Direct bonds|Notes backed by
In the period from|the investor received the below interest payments from investments|the investor received the following interest|the investor received the below capital gains
the investor received the following capital gains|the investor received the below other income|the investor received the following other income|the investor has the below expenses
Amounts below have been written-off|the following investments were classified as bad debt|Classified as bad debt|Deposits & Withdrawals|Please see Annex|See Annex|see Annex|See detailed information in Annex|Income from Sells
For Claims details|For Interest earned from investments in Claims detailed information|Interest earned from investments in Claims|From investments in|The amounts in the table above|This statement is prepared
Go & Grow|Bonus income received on Bondora account|Grand Total|Income statement for period|Tax report for the year ended|Gross income for period|Deductions for period|Earned interest|Earned bonuses
Earned income from bonuses|Total earned income|Taxes withheld|The interest, received from currently closed loans|Principal write-offs|Fees paid|Net income|Net profit|Total account value|Invested funds|Uninvested funds
Tax statement for operations on Lendermarket from|generated on Lendermarket is|generated on iuvo marketplace is|Account value as of|Available funds as of|Available funds|Payments Received|Principal Amount
Late Payment Fees|Campaign rewards and bonuses|Campaign rewards|Tax withheld|Interest income iuvoSAVE|Interest income|Your income for the period|Late fees|Secondary market gains|Secondary market losses
Secondary market fees|Originators from|Early withdraw fees|Taxable income for the operations on PeerBerry for the|TAX STATEMENT|Total balance on|period starting|period from|received the following income in the period from
CROWDESTOR platform|Interest received|Profit from secondary market|Loss from secondary market|Capital gains|Capital gain|Capital loss|Unreceived capital gains|Unreceived capital gain|Business capital loss
Cashback/referrals|Cashback/referral|Total income|Account balance|from the investor account|to the investor account|Applies to the Secondary Market transactions. For example, if the price of the deal was
Symbol Company ISIN Quantity Price Value % of Portfolio|Date Symbol Type Quantity Price Side Value Fees Commission|Symbol Quantity Mult Cost Price Cost Basis Close Price Value Unrealized P/L Code
Symbol Date Ex Date Pay Date Quantity Tax Fee Gross Rate Gross Amount Net Amount Code|Portfolio Capital invested Capital withdrawn Withdrawal fees Profit realized Interest accrued Net profit
Interest received Currency Amount Withholding tax Amount after tax|Income type Currency Amount|Launched on the|Change (€)|Employee shareholding account|Account position|Detailed account situation as of|Your assets by availability date|Investment instrument Quantity Price total|Investmentinstrument Quantity Price total
Investment instrument Availability date Quantity Price Amount|Investmentinstrument Availabilitydate Quantity Price Amount|SUBSCRIPTION FOR CAPITAL INCREASE|SUBSCRIPTIONFOR CAPITALINCREASE|CREDIT / SUBSCRIPTION|SUMMARY REPORT|SUMMARYREPORT|Amundi Group|Reference number of this transaction|All amounts are in
SIA DN Operator|https://debitum.investments|Account holder|Account identifier|Report date from (inclusive)|Report date to (inclusive)|ACCOUNT STATEMENT|Balance on|during reporting period
DEPOSITS during reporting period|WITHDRAWALS during reporting period|Other balance increases|Other balance decreases|Other balance decreases during reporting|Opening Investments as at|Closing Investments as at|New investments|Repaid principal
Interest payments|Penalty payments|Calculated (accrued) interest|Calculated (accrued) penalty|Paid interest|Paid penalty|Income tax withheld|provisions of Directive 2014/65/EU shall apply to all Financial
Treasury Bills|TBILL MATURITY|Bond Maturity FOR|PER BOND|Bond Coupon Payment|Bond Interest Paid and Received|Purchase Accrued Interest|Sold Accrued Interest|Sales Accrued Interest
""".strip().replace("\n", "|").split("|")]
PHRASES += ["ISIN:", "(Loan"]          # what stands before the numbers of a loan in the CSV of Mintos
PHRASES += [f"{kind} - Held with Interactive Brokers (U.K.) Limited carried by{company}" for kind in ibkr.KINDS for company in (" Interactive Brokers LLC", "")]

# Single words stay only in a row that has no other words, so next to a name they are hidden too. Words that are also usual surnames are left out.
WORDS = set("""account accounts accrued acquired actions activity after amount amounts and annex are as asset at available balance balances basis before below bonus bonuses bought broker brokers buy by claims
closing code commission commissions company corporate cost country credit credits currency currencies custody date debit deductions deposit deposits description details dividend dividends earned earnings
end ending equity ex exchange expenses fee fees flexible for forex from fund funds futures gain gains general glossary holdings in income information instrument instruments interest invested investment investments isin
is are this that been has have not or all each issuer late loan loans loss losses mult net notes number of on open opening operation operations option options order orders other paid pay payment payments per period portfolio positions principal
proceeds profit purchase purchased purchases quantity realized received reference report reporting result rewards securities security sell settled share shares side sold statement statements
stocks subscription sum summary symbol tax taxable taxes the to total totals trade trades transaction transactions transferred transfers type unrealized value values warrants was were withdrawal withdrawals withheld withholding
year""".split())
# The words of NAP's certificate from an employer (form № 1, and № 1а for tax-free income), for the same use.
WORDS |= set("""а авансов авансово ако ал бележка в внесени вноски всяко възстановена г година годината годишен годишна годишния годишното данни данните данък данъка данъчна данъчната данъчно дарения дата декември
деца до доброволно доход дохода доходи доходите дружеството дължим е евро живот за задължителни закръглява застраховки здравно и издава изплатени изплатил изплащане или име както код който колона към
лица лице лицето лични между на намалена намаленията настоящата не необлагаеми облагаем облагаеми облекчение облекчението общ определен осигурителен осигурителни осигуряване основа основният основно от
пенсиониране по подпис полза ползвало попълва попълване посочват посочени правоотношение правоотношения предоставяне представляващия през презиме преизчисляване при придобил пълно работодател
работодателя работоспособност разлика размер регис регистъра ред реда ряващото с само самоосигу сбора сборът се сл след следва следващата служебен служебна служебната сметка собствено стаж сума сумата
суми сумите т такова това трудови трудово търа уверение увреждания удържана удържани удържания указания фамилно физическото х ч че чл чрез чужбина януари""".split())

DAY = rf"(?<![\d./-])(?:\d{{4}}-\d\d-\d\d|(?<!\d,)(?:\d\d?(?P<sep>[./])\d\d?(?P=sep)\d{{4}}|(?:{'|'.join(MONTHS)}|{'|'.join(m[:3] for m in MONTHS)}) \d\d?,? \d{{4}}|\d\d? (?:Sept|{'|'.join(MONTHS)}|{'|'.join(m[:3] for m in MONTHS)}) \d{{4}}))(?![\d/-])"
_PHRASES = "|".join(re.escape(p).replace("\\ ", r"\s+") for p in sorted(PHRASES, key=len, reverse=True))
FORM = (r"(?<!\w)(?:СЛУЖЕБНА БЕЛЕЖКА|ДАННИ ЗА РАБОТОДАТЕЛЯ|НАИМЕНОВАНИЕ|ЗДДФЛ|ЕГН|ЕИК|ЛНЧ|НАП|КСО|ЗЗО|(?:чл|ал)\. \d\d?|(?:код|ред|колона|и/или) \d{1,3}|\d\d?(?= х|(?: ?%| декември| януари)(?!\w)))(?![\w])"
        r"|^\d\.\d (?:\| )?10[13](?!\S)|^3 (?:\| )?102(?!\S)")            # the numbers of its articles, rows and codes
KEPT = re.compile("|".join([rf"(?<!\w)(?:{_PHRASES})(?!\w)", FORM,
                            r"^Bonds$|(?<=Annex No\.)\s?\d(?!\d)|(?<=Annex )No(?=\.)", rf"(?<!\w){UNIT}(?=\s?-?\d)|(?<=\d)\s?{UNIT}|(?<=\d )(?:Buy|Sell)(?= [€$£U]\S*\d)|(?<=:\d\d )GMT(?= )",
                            r"(?<=\d{4}-\d\d-\d\d)T(?=\d\d:\d\d:)|(?:(?<=:\d\d)|(?<=:\d\d\.\d{3})|(?<=:\d\d\.\d{6}))(?:Z|\+00:00)$|(?<=\) )Split(?= \d+ for \d)|(?<=Split \d )for(?= \d)|(?<=\) )(?:Delisted|Spinoff|Merged|Tendered|Stock Dividend)\b"]))
# Words that stay only at their place in a row that has a date and a time.
AT = re.compile(r"^.*\d{4}-\d\d-\d\d, \d\d:\d\d:\d\d (?:\d{4}-\d\d-\d\d )?\S+ (BUY|SELL) -?\d|^\d\d \w+ \d{4} \d\d:\d\d:\d\d GMT \S+ (Dividend) \S*\d|^(Dividends|Interest)\t[A-Z]{3}\t\d{4}-\d\d-\d\d\t")
# Statements that are a table, and their columns with nothing but words of the platform. Those stay, and so do the headings.
TABLES = {
    "ibkr-csv": ("Currency Summary", "Currency", "DataDiscriminator", "Asset Category", "Type", "Listing Exch", "Code"),
    "trading212": ("Action",), "mintos-csv": ("Currency", "Payment Type"), "revolut-excel": ("Type", "Currency"), "revolut-crypto": ("Type",), "revolut-profit-loss": ("Currency", "Country"), "etoro": ("Long / Short", "Type", "Asset type"),
}
NAMED = "Symbol", "Underlying", "Ticker", "Account", "Xfer Company", "Xfer Account"         # never a word of the platform, even if it looks like one
PARTS = re.compile(rf"(?P<day>{DAY})|(?P<half>\b\d\d?:\d\d:\d\d(?P<noon>\s?[AP]M)\b)|(?P<time>\b\d\d:\d\d(?::\d\d)?\b)|(?P<number>\d+(?: \d{{3}}(?!\d)|[,.]\d+)*)(?![^\W_])|(?P<word>[^\W_]+)", re.S)


def _listed(word):
    """Never a word in capitals: it could be the symbol of a share, such as ALL or COST."""
    return word.lower() in WORDS and (word.islower() or word.istitle()) or word in CODES


class Mask:
    """Replaces the same word by the same invented one everywhere, so that a symbol still fits the rows that belong to it."""

    def __init__(self, year, pick=secrets.randbelow):
        self.year, self.pick, self.known, self.short = year, pick, {}, False        # drawn again each time, a number on every page could be worked out from what it never becomes

    def _other(self, char):
        if char.isnumeric():
            return str((int(unicodedata.numeric(char)) + 1 + self.pick(9)) % 10) if char.isdigit() and char.isascii() else str(self.pick(10))
        letters = "абвгдежзиклмнопрстуфхц" if "CYRILLIC" in unicodedata.name(char, "") else "abcdefghijklmnopqrstuvwxyz"
        letters = letters.replace(char.lower(), "")
        new = letters[self.pick(len(letters))]
        return new.upper() if char.isupper() else new

    def _word(self, word):
        """Words that differ only in their capitals stay the same word. Single letters don't: a name with spaces between its letters would be a riddle."""
        if len(word) == 1 and word.isalpha():
            new = self._other(word)
            return new if self.pick(26) else word
        if (new := self.known.get(word.lower())) is None:
            while (new := "".join(map(self._other, word)).lower()) in WORDS:
                pass
            self.known[word.lower()] = new
        return "".join(n.upper() if w.isupper() else n for w, n in zip(word, new, strict=True))

    def _number(self, text):
        if not any(unicodedata.numeric(c) for c in text if c.isnumeric()):
            return text                      # nothing is still nothing
        figures = re.sub(r"\D", "", text)
        if len(figures) < 4:                 # short ones say nothing by themselves, and can become themselves for the same reason
            new = "".join(str(self.pick(10)) if c.isdigit() else c for c in text)
            return new if re.search("[1-9]", new) else re.sub(r"\d(?=\D*$)", str(1 + self.pick(9)), new)           # and something is never nothing
        if figures in self.known:
            new = iter(self.known[figures])
            return "".join(next(new) if c.isdigit() else c for c in text)
        new = "".join(self._other(c) if c.isdigit() else c for c in text)
        if new[0] == "0" and text[0] != "0" and len(new) > 1:
            digits = [d for d in "123456789" if d != text[0]]
            new = digits[self.pick(len(digits))] + new[1:]
        self.known[figures] = re.sub(r"\D", "", new)
        return new

    def _day(self, text):
        """Another day of the same form. The first and last day of the year stay, because every statement has them."""
        a, sep, b, sep2, c = re.fullmatch(r"(\w+)(\W)(\w+)(\W+)(\w+)", text).groups()
        year = int(a if len(a) == 4 and a.isdigit() else c)
        name = next((x for x in (a, b) if x.isalpha()), "")
        if year == self.year and re.fullmatch(r"\d{4}-01-01|\d{4}-12-31|0?1[./]0?1[./]\d{4}|31[./]12[./]\d{4}|12/31/\d{4}|January 1,? \d{4}|December 31,? \d{4}|0?1 Jan(?:uary)? \d{4}|31 Dec(?:ember)? \d{4}", text):
            return text
        if text in self.known:
            return self.known[text]
        while True:
            new = date(self.year if year == self.year else self.year - 1, 1 + self.pick(12), 1 + self.pick(12 if sep == "/" else 28))          # 5/12 is a day in either order
            month = MONTHS[new.month - 1] if name in MONTHS and not self.short else MONTHS[new.month - 1][:3]
            first, second = (new.year, new.month) if len(a) == 4 and a.isdigit() else (month, new.day) if a == name else (new.day, month) if name else (new.month, new.day) if sep == "/" else (new.day, new.month)
            fit = lambda x, old: x if isinstance(x, str) else f"{x:0{2 if len(old) == 2 else 1}d}"
            out = f"{fit(first, a)}{sep}{fit(second, b)}{sep2}{fit(new.day, c) if first == new.year else new.year}"
            if not {x.lstrip("0") for x in re.findall(r"\w+", text)} & {x.lstrip("0") for x in re.findall(r"\w+", out)} - {str(self.year), str(self.year - 1)}:
                self.known[text] = out
                return out

    def _plain(self, text, known):
        def new(m):
            if m["day"]:
                return self._day(m["day"])
            if m["half"]:
                return f"{1 + self.pick(12)}:{self.pick(60):02d}:{self.pick(60):02d}{m['noon']}"
            if m["time"]:
                return ":".join(f"{self.pick(24 if not i else 60):02d}" for i in range(len(m["time"].split(":"))))
            if m["number"]:
                return self._number(m[0])
            return m[0] if known and _listed(m[0]) else self._word(m[0])
        return PARTS.sub(new, text)

    def line(self, line):
        line = re.sub(r"(?<![\w.,])(?:\d[ \t\xa0-]{1,2}){3,}\d(?![\w.,])", lambda m: re.sub(r"\d", lambda _: str(self.pick(10)), m[0]) if re.search("[1-9]", m[0]) else m[0], line)          # a number with spaces between its figures
        if symbols := SYMBOL.findall(line):
            symbols = iter(map(self._word, symbols))
            return re.sub(HIDDEN, lambda _: next(symbols), self.line(SYMBOL.sub(HIDDEN, line)))
        if re.fullmatch(r"(?:(\S)\1|\s)+", line) and line.strip():           # bold letters that are printed twice
            return re.sub(r"(\S)", r"\1\1", self.line(re.sub(r"(\S)\1", r"\1", line)))
        out, spans = [], [m.span() for m in KEPT.finditer(line)]
        if at := AT.match(line) or re.search(rf"\b(?:[Yy]ear:?|през) ({self.year})(?![\w.,-])", line):
            spans = sorted([*spans, at.span(at.lastindex)])
        rest = [line[a:b] for a, b in zip([0, *(b for _, b in spans)], [*(a for a, _ in spans), len(line)], strict=True)]
        words = [w for part in rest for w in re.findall(r"[^\W\d_]+", re.sub(DAY, " ", part))]
        known = all(map(_listed, words))
        if known and (words or spans) and (m := re.match(r"\s*(?:\d{1,2}\. (?=[A-Z])|\d\d?(?:\.\d)? (?=[А-Яа-я(])|\d\.\d\. (?=(?:Profit|Loss|Capital|Unreceived|Deposits|Withdrawals|Wallet)\b))", line)):        # the number of a row
            return m[0] + self.line(line[m.end():])
        for (a, b), part in zip([*spans, (len(line), len(line))], rest, strict=True):
            out += [self._plain(part, known), line[a:b]]
        return "".join(out)

    def table(self, text, kind):
        """A statement that is a table, cell by cell. Of a part that the app doesn't read, such as the one about the owner, only the headings stay."""
        out, part, heads = io.StringIO(), "", {}
        self.short = not re.search("|".join(m for m in MONTHS if m != "May"), text)         # May is both a whole name and a short one
        write, by_part = csv.writer(out, lineterminator="\n").writerow, kind == "ibkr-csv"
        for row in csv.reader(text.lstrip("\ufeff").splitlines()):
            if by_part or row[:1] == [SHEET]:
                part = row[not by_part] if len(row) > 1 else ""
            if row[:1] == [SHEET] or (row[1:2] == ["Header"] if by_part else re.match(r"Date\b|Action$|Position ID$|Symbol$", "".join(row[:1])) and part != "Account Summary" and not re.search(r"\d", "".join(row))):
                heads[part] = row
                write(row)
                continue
            if by_part and part not in ibkr_csv.COLUMNS:
                continue
            names = heads.get(part, [])
            write(self._cell(cell, name, row, part, kind) if n > 1 or not (by_part and names) else cell for n, (cell, name) in enumerate(zip(row, [*names, *[""] * len(row)], strict=False)))
        return out.getvalue()

    def _cell(self, cell, name, row, part, kind):
        owner = part == "Account Summary"
        if (name in TABLES[kind] or name.startswith("Currency (")) and not re.search(r"\d", cell) or owner and (cell is row[0] or row[0] == "Currency" and {*cell.split("/")} <= {*CODES}) or name == "Field Value" and row[2] in ("BrokerName", "Title") \
                or name == "Field Name" and cell in ("BrokerName", "BrokerAddress", "Title", "Period", "WhenGenerated"):
            return cell
        if name in NAMED or owner or name == "Field Value" and row[2] != "Period":
            return self._plain(self._clean(cell), False)
        return self.text(cell)

    def text(self, text):
        return "".join(self.line(line) for line in self._clean(text).splitlines(True))

    def _clean(self, text):
        def plain(c):               # letters in circles are letters
            if unicodedata.category(c)[0] == "S" and " LETTER " in unicodedata.name(c, "") + " " and unicodedata.normalize("NFKC", c) == c:
                return "x"
            return unicodedata.normalize("NFKC", c) if unicodedata.category(c)[0] in "LNS" else c
        return "".join(c for c in "".join(map(plain, unicodedata.normalize("NFC", text))) if unicodedata.category(c) not in ("Mn", "Cf", "Co", "Cn"))


def _fails(read, text, year):
    """(where in the code, what it says) if the statement can't be read."""
    try:
        read(text, year, "statement")
    except Exception as err:
        last = [f for f in traceback.extract_tb(err.__traceback__) if "bgtax" in f.filename.replace("\\", "/").split("/")][-1]
        return f"{last.filename.replace(chr(92), '/').rpartition('/')[2]}, line {last.lineno}", str(err) if isinstance(err, UnreadableStatement) else type(err).__name__


def table(data):
    """The text of a CSV that the app doesn't know, or nothing. Two of its first rows need the same number of cells."""
    try:
        text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1251", "replace")          # older programs in Bulgaria
    rows = text.splitlines()[:MOST]
    if any(unicodedata.category(c) == "Cc" and c not in "\t" for row in rows for c in row):
        return ""
    return text if any(a == b > 1 for sep in ",;\t" for counts in [[row.count(sep) for row in rows if row.strip()]] for a, b in pairwise(counts)) else ""


def headings(text):
    """(its place, the row) of what looks like the headings of a table: three words or more and no figure, above the longest run of rows with as many
    cells and figures in them. A row that shares a word or a cell with the next one is not it: it can say whose account this is. A name can still pass, so the person decides."""
    rows, best = text.splitlines()[:MOST], (1, None)
    words = lambda row: set(re.findall(r"[^\W\d_]+", row.casefold()))
    for sep in ",;\t":
        cells = [[c.strip() for c in next(csv.reader([row[:9999]], delimiter=sep), [])] for row in rows]
        for n, row in enumerate(cells[:-1]):
            if sum(map(bool, row)) < 3 or re.search(r"\d|@", rows[n]) or words(rows[n]) & words(rows[n + 1]) or set(filter(None, row)) & set(cells[n + 1]):
                continue
            run = next((k for k, other in enumerate(cells[n + 1:]) if len(other) != len(row) or not any(re.search(r"\d", c) for c in other)), len(cells) - n - 1)
            if run > best[0]:
                best = run, (n, rows[n])
    return best[1]


def copy(text, kind, year, read=None, version="", tries=5, keep=None):
    """(the report, if its copy fails in the same way as the statement). `read` is the reader, or None for a statement that the app doesn't know.
    Of such a statement only the first rows are copied, and `keep` is the place of a row that the person wants to leave as it is."""
    rows = text.splitlines()
    if cut := not read and len(rows) > MOST:
        text = "\n".join(rows[:MOST])
    was = read and _fails(read, text, year)
    for _ in range(tries):
        new = Mask(year).table(text, kind) if kind in TABLES else Mask(year).text(text)
        now = read and _fails(read, new, year)
        if not was or now and now[0] == was[0]:
            break
    same = bool(was and now and now[0] == was[0])
    if keep is not None:
        new = "\n".join(rows[n] if n == keep else row for n, row in enumerate(new.splitlines()))
    said = f"{now[1]} ({now[0]})" if same else f"at {was[0]}" if was else "The app reads it" if read else "The app doesn't know this statement"
    head = [f"bgtax {version}".strip(), f"Statement: {kind or 'unknown'}, income year {year}", f"Problem: {said}",
            "Every name, number and date below is invented. Words that the app doesn't know are replaced by random letters."] + ["The row of headings is as in the file."] * (keep is not None) + [f"These are the first {MOST} rows."] * cut
    return "\n".join(head) + "\n\n" + new.strip() + "\n", same
