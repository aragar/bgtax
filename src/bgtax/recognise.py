"""Which statement a file is, from the words on its first page."""
import re

PROFIT_LOSS = r"\ufeff?\s*(?:\"?(?:Income from Sells|Other income & fees)\"?[,;\t]*\s+)+\"?Date[^,;\t\r\n]*"         # the start of the CSV from Revolut: the names of its tables, then a heading
HISTORY = r"\ufeff?\"?Action\"?{0}\"?Time(?: \(UTC\))?\"?[,;\t]"         # and that of the CSV from Trading 212
OPERATIONS = r"\ufeff?\"?Date\"?{0}\"?Ticker\"?{0}\"?Type\"?{0}"           # and that of Revolut's account statement as an Excel file or a CSV
PURCHASES = r"\ufeff?symbol{0}isin{0}acquired{0}quantity{0}cost{0}currency{0}deductible"           # and that of the list that the app saves for the next year
PAYMENTS = r"(?=[^\r\n]*Transaction ID:?\"?{0})(?=[^\r\n]*Turnover\"?{0})(?=[^\r\n]*Payment Type)\ufeff?\"?(?:Date|Transaction ID)"          # and that of Mintos's account statement
COINS = r"\ufeff?\"?Symbol\"?{0}\"?Type\"?{0}\"?Quantity\"?{0}\"?Price\"?{0}\"?Value\"?{0}"           # and that of Revolut's account statement for crypto
SAVED = "|".join(x.format(r"[;\t]") for x in (HISTORY, OPERATIONS, PURCHASES, PAYMENTS, COINS))
HISTORY, OPERATIONS, PURCHASES, PAYMENTS, COINS = (x.format(",") for x in (HISTORY, OPERATIONS, PURCHASES, PAYMENTS, COINS))
LIST = "saved-list"
SHEET, BOOK = "Sheet", {"Closed Positions", "Account Activity"}           # what stands before the name of each sheet in the text of an Excel file with several, and the sheets by which that of eToro is known
SIGNS = {
    "ibkr-csv": r"^\ufeff?Statement,Header,Field Name[\s\S]*Statement,Data,Title,\"?Activity (?:Statement|Summary)",
    "ibkr-trades": r"Trade Confirmation Report",
    "ibkr-activity": r"^(?!\ufeff?Statement,Header)[\s\S]*?(?:Activity Statement[\s\S]*Interactive Brokers|Interactive Brokers[\s\S]*Activity Statement)",
    "iuvo": r"generated on iuvo",
    "mintos": r"Mintos Marketplace[\s\S]*Reporting year|Reporting year[\s\S]*Mintos Marketplace",
    "bondora": r"Go & Grow[\s\S]*Bonus income received on Bondora",
    "robocash": r"Robocash[\s\S]*(?:Tax report for the year ended|Income statement for period)|(?:Tax report for the year ended|Income statement for period)[\s\S]*Robocash",
    "lendermarket": r"[Tt]ax statement for operations on Lendermarket",
    "peerberry": r"(?i)tax statement[\s\S]*on peerberry",
    "debitum": r"https://debitum\.investments[\s\S]*Report\s+date\s+from\s+\(inclusive\)",
    "crowdestor": r"received the following income in the period from[\s\S]*CROWDESTOR platform",
    "revolut-flexible-cash": r"Flexible Cash Funds Statement",
    "revolut-securities": r"Account Statement[\s\S]*(?:Portfolio breakdown|Revolut Securities)",
    "revolut-excel": rf"^{OPERATIONS}",
    "revolut-crypto": rf"^{COINS}",
    "revolut-profit-loss": rf"^{PROFIT_LOSS},",
    "trading212": rf"^{HISTORY}",
    "mintos-csv": rf"^{PAYMENTS}",
    "etoro": rf"(?m)^{SHEET},Account Activity$",
    LIST: rf"^{PURCHASES}",
    "return": r"ГОДИШНА ДАНЪЧНА ДЕКЛАРАЦИЯ[\s\S]*Данъчна година >> \d \d \d \d",
    "certificate": r"(?i)служебна\s+бележка\s[\s\S]{0,40}?за\s+облагаеми\s+доходи\s+от\s+трудови\s+правоотношения",
    "amundi": r"SUBSCRIPTION[\s\S]*Reference number of this transaction|Detailed account situation as ?of \d\d/\d\d/\d{4}\s[\s\S]*Investment ?instrument Quantity Price",
}

TAX_FREE = r"(?i)служебна\s+бележка\s[\s\S]{0,80}?\bнеоблагаеми\s+доходи"             # form № 1а, the other certificate under чл. 45, ал. 1
ONLY_TAX_FREE = "an employer's certificate of tax-free income (необлагаеми доходи). Nothing in it counts for the tax. If you had a salary, add the other certificate, „за облагаеми доходи“"


def is_csv(text):
    """If a file starts like a CSV that the app reads."""
    return bool(re.match(rf"\ufeff?Statement,Header,|{PROFIT_LOSS},|{HISTORY}|{OPERATIONS}|{PURCHASES}|{PAYMENTS}|{COINS}", text))


def other(text):
    """What a CSV is that the app can't use, or nothing."""
    if kind(text):
        return ""
    if re.match(rf"\ufeff?\"?Statement\"?[;\t]\"?Header|{PROFIT_LOSS}[;\t]|{SAVED}", text):
        return "a CSV that another program saved. Download it again, and don't open it in Excel first"
    if not re.match(r"\ufeff?[A-Z][\w ]*,Header,", text):
        return ""
    title = re.search(r"^Statement,Data,Title,\"?([^\",\r\n]+)", text, re.M)
    return (f'the file "{title[1]}"' if title else "another report") + " of Interactive Brokers. Download the Activity Statement as a CSV instead"


def tax_free(text):
    """If a file is an employer's certificate of nothing but tax-free income. Anything that can be about a salary, such as code 101, says that it isn't."""
    return bool(re.search(TAX_FREE, text)) and not re.search(r"(?i)\bоблагаеми|(?<![\d.,])101(?![\d.,])", text)


def kind(text):
    """The type, or None when no type fits or more than one does."""
    found = [k for k, sign in SIGNS.items() if re.search(sign, text)]
    return found[0] if len(found) == 1 else None
