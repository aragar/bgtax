"""The app inside a web page. Python runs in the browser there, so the files stay on the device.

The page keeps what the person entered and passes it in whole each time. This module turns it into the same
profile the installed app reads, so both work out the same draft.
"""
import csv
import hashlib
import io
import json
import re
import shutil
import sys
import zipfile
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

USES = {   # what a person can have used: (name, the files it needs, whether a second file of the same type counts twice)
    "employer": ("Your employer", {"certificate": "Certificate of your income (служебна бележка)"}, False),
    "ibkr": ("Interactive Brokers", {"ibkr-activity": "Activity Statement", "ibkr-trades": "Trade Confirmation Report"}, False),
    "revolut": ("Revolut investing or robo-advisor", {"revolut-securities": "Account Statement", "revolut-profit-loss": "Profit and loss statement as a CSV"}, False),
    "crypto": ("Revolut crypto", {"revolut-crypto": "Account statement for crypto as an Excel file, for all time"}, False),
    "trading212": ("Trading 212", {"trading212": "History as a CSV, from 1 January to 31 December"}, False),
    "etoro": ("eToro", {"etoro": "Account Statement as an Excel file, from the day you opened the account to 31 December"}, False),
    "flexible": ("Revolut Flexible Cash", {"revolut-flexible-cash": "Flexible Cash Funds Statement"}, False),
    "amundi": ("Amundi employee plan", {"amundi": "Subscription reports, one for each purchase you still owned this year, and the yearly account statement"}, False),
    "iuvo": ("iuvo", {"iuvo": "Yearly tax report"}, True),
    "mintos": ("Mintos", {"mintos": "Yearly tax report"}, True),
    "bondora": ("Bondora Go & Grow", {"bondora": "Yearly tax report"}, True),
    "robocash": ("Robocash", {"robocash": "Yearly tax report"}, True),
    "lendermarket": ("Lendermarket", {"lendermarket": "Yearly tax statement"}, True),
    "peerberry": ("PeerBerry", {"peerberry": "Yearly tax statement"}, True),
    "crowdestor": ("Crowdestor", {"crowdestor": "Yearly report"}, True),
    "debitum": ("Debitum", {"debitum": "Account statement as a PDF, from 1 January to 31 December"}, True),
}
ADD = {"transfer": ("extra", "Add purchases"), "market report": ("files", "Add files"), "missing purchase": ("files", "Add older statements"), "typed day": ("extra", "Add purchases"), "broker": ("extra", "Say where"), "amundi": ("extra", "Add a payout"), "units gone": ("extra", "Add a payout"), "payout day": ("extra", "Add a payout"), "payslip": ("extra", "Answer it"), "holding": ("files", "Add older statements"), "filed return": ("files", "Add older statements"), "picture": ("extra", "Add purchases"),
       "corporate action": ("extra", "Add purchases"), "crypto": ("extra", "Add what is missing"), "isin": ("extra", "Add ISINs"), "employment": ("extra", "Add salary"), "reliefs": ("extra", "Add reliefs"), **dict.fromkeys(("own health", "own health, sales", "own health, income"), ("extra", "Check what you entered")), "other": ("extra", "Add income"),
       "missing file": ("files", "Add files"), "missing days": ("files", "Add files"), "not_recognised": ("files", "Check the files")}
EXAMPLE = "Try it: open Markets to confirm below, press Use and see the tax change."
ANSWERS, PURCHASES, WITHOUT = "Отговори {}.json", "purchases.csv", "You went on without it"


def stand_ins():
    """pdfplumber imports drawing and decryption libraries that the browser doesn't have. Text extraction doesn't use them."""
    from types import ModuleType

    class Missing:
        def __init__(self, *_, **__):
            raise RuntimeError("This file is locked with a password")

    def module(name, **names):
        sys.modules[name] = m = ModuleType(name)
        m.__path__ = []
        m.__dict__.update(names)
        parent, _, last = name.rpartition(".")
        if parent:
            setattr(sys.modules[parent], last, m)

    module("PIL")
    module("PIL.Image", Image=Missing, Resampling=Missing)
    module("PIL.ImageDraw", ImageDraw=Missing)
    module("pypdfium2", PdfDocument=Missing)
    module("charset_normalizer", detect=lambda data: {"encoding": "utf-8"})
    module("cryptography")
    module("cryptography.hazmat")
    module("cryptography.hazmat.backends", default_backend=Missing)
    module("cryptography.hazmat.primitives")
    module("cryptography.hazmat.primitives.ciphers", Cipher=Missing)
    module("cryptography.hazmat.primitives.ciphers.algorithms", AES=Missing, ARC4=Missing)
    module("cryptography.hazmat.primitives.ciphers.modes", CBC=Missing, ECB=Missing)


if sys.platform == "emscripten":
    stand_ins()

from . import __version__, cli, example, filed, guide, history, mask, readback, recognise, report, screen, workbooks  # noqa: E402
from .engine import COUNTRY, FREE, HOME, load_rules, named_markets, renamed  # noqa: E402
from .model import APPENDIX_6, Question, Records  # noqa: E402
from .readers.pdf import is_sheet, office_text  # noqa: E402

CSV = {"ibkr-csv": ("Activity Statement as a CSV", ("ibkr-activity",), ("ibkr-trades",)),
       "revolut-excel": ("Account Statement as an Excel file or a CSV", ("revolut-securities",), ()),
       "mintos-csv": ("Account statement as a CSV, until the tax report is there", ("mintos",), ())}      # what it replaces, and what is then optional


EXTRA = {"revolut-profit-loss": "It shows the foreign tax on your dividends, so you don't have to type it in. The app knows this file only from public examples, so compare one tax with the Revolut app"}      # files that nobody has to add, and what each is good for

NEXT = "<div class=next><button type=button class=go data-step=form>Next: fill in NAP's form</button></div>"
ON_THE_WEB = "https://www.interactivebrokers.ie/support/faq/content/"
IN_REVOLUT = "https://help.revolut.com/en-BG/help/wealth/stocks/getting-started-with-trading/managing-your-trading-account/trading-statements/accessing-my-trading-statements-and-reports/"
GUIDES = {   # the way to each file: (steps, the help page that they are from). Only what the platform itself describes, read on 30 December 2026. {year} is the income year
    "ibkr-activity": (["Log in to Client Portal and open Performance & Reports, then Statements.", "Choose the Activity Statement.", "Set Period to Custom Date Range, from 1 January to 31 December {year}.", "Press Download. The app needs it in English."], ON_THE_WEB + "create-activity-statement-custom-date-40342310"),
    "ibkr-trades": (["Log in to Client Portal and open Performance & Reports, then Statements.", "Choose Trade Confirmation.", "Choose 1 January to 31 December {year}, PDF and English, and press Download."], ON_THE_WEB + "download-trade-confirmation-reports-43883490"),
    "revolut-securities": (["In the Revolut app open Invest, then More, then Documents.", "Choose the account, then Account statement.", "Take the PDF, for a period that ends on 31 December {year}. It can start in an earlier year."], IN_REVOLUT),
    "revolut-profit-loss": (["In the Revolut app open Invest, then More, then Documents.", "Choose the account, then Profit and loss statement.", "Choose 1 January to 31 December {year}, as a CSV."], IN_REVOLUT),
    "revolut-flexible-cash": (["In the Revolut app tap your profile icon, then Documents & statements.", "Open Savings & Funds and choose the account.", "Choose 1 January to 31 December {year}."], IN_REVOLUT),
    "revolut-crypto": (["In the Revolut app, in English, open Crypto, then More, then Documents.", "Choose Account statement, and Excel.", "Choose all time, or from your first purchase to 31 December {year}, and press Generate."], "https://help.revolut.com/en-BG/help/profile-and-plan/managing-my-account/cryptocurrency-statement/"),
    "trading212": (["In Trading 212 open the menu ☰, then History.", "Tap the export button.", "Choose 1 January to 31 December {year} and all kinds of data."], "https://helpcentre.trading212.com/hc/en-us/articles/360016898917-Can-I-export-the-trading-data-from-my-account"),
    "mintos": (["Log in, click the profile icon at the top right and choose Reports.", "Download the tax report for {year}. It is usually there from March.", "Until then, choose Statement there and download it as a CSV in English, for 1 January to 31 December {year}."], "https://help.mintos.com/hc/en-us/articles/43210112798225-When-will-my-2025-tax-report-be-available"),
    "bondora": (["Log in to Go & Grow and open the Reports page.", "Choose 1 January to 31 December {year} and generate the Tax Report."], "https://goandgrow.eu/en/blog/everything-need-tax-season-one-place/"),
    "robocash": (["Log in and open the account statement page.", "Under Statement type choose Tax report.", "Choose 1 January to 31 December {year}."], "https://robo.cash/questions/25/96"),
    "lendermarket": (["Log in and click your initials at the top right.", "Choose Tax Report, for 1 January to 31 December {year}."], "https://lendermarket.com/faq/"),
    "peerberry": (["Log in and open Statement in your profile.", "Set 1 January to 31 December {year} for the tax statement and press Generate.", "Download the file."], "https://peerberry.com/help/investments-and-earnings"),
    "debitum": (["Log in and open My Balance, then All Transactions, and select Tax.", "Choose 1 January to 31 December {year}, and PDF.", "Press Download selected statement."], "https://debitum.investments/blog/debitum-taxes-explained-10-common-questions-investors-ask/"),
}


def about(year):
    return {"uses": {k: {"name": n, "files": f} for k, (n, f, _) in USES.items()}, "csv": {k: {"what": w, "replaces": r, "optional": o} for k, (w, r, o) in CSV.items()}, "extra": EXTRA, "guides": GUIDES, "countries": [[code, f"{name} ({code})"] for code, name in sorted(COUNTRY.items(), key=lambda x: x[1]) if code != HOME], "form": load_rules(year)["form"]}


def _amount(value, what):
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        number = None
    if number is None or not number.is_finite() or number < 0:
        raise ValueError(f"{what}: enter an amount, such as 1234.56")
    return number


def _income(r):
    """One line of income that was typed in, as profile.toml has it."""
    name, amount = r["platform"].strip() or "Other", _amount(r["amount"], "Income")
    tax, country = _amount(r.get("tax") or 0, f"Income from {name}, tax withheld abroad"), r.get("country") or ""
    if str(r["code"]) not in APPENDIX_6:
        raise ValueError("Income needs the code 601, 603 or 606")
    if tax > amount:
        raise ValueError(f"Income from {name}: the tax withheld abroad is more than the amount before tax")
    if tax and not country:
        raise ValueError(f"Income from {name}: choose the country that withheld the tax")
    return ({"platform": name, "code": str(r["code"]), "amount": str(amount), "currency": r["currency"], "source": "entered by you"} | ({"date": date.fromisoformat(r["date"])} if r.get("date") else {})
            | ({"tax": str(tax)} if tax else {}) | ({"country": country} if country else {}))


def _isin(r):
    """One line under Missing ISINs. Half a line would change nothing, so it has to be finished."""
    symbol, isin = r["symbol"].strip(), r["isin"].strip().upper()
    if bool(symbol) != bool(isin):
        raise ValueError(f"Missing ISINs: enter the ISIN of {symbol}, or remove the line" if symbol else f"Missing ISINs: enter the symbol of {isin}, or remove the line")
    return symbol, isin


def _wants(kind, found):
    """The files that would make the draft better because of what this one shows, and that nobody has to add."""
    return (["revolut-profit-loss"] if kind in ("revolut-securities", "revolut-excel") and any(d.after_tax for d in found.dividends) else
            ["ibkr-trades"] if kind == "ibkr-csv" and any(t.quantity < 0 and t.kind == "stock" for t in found.trades) else [])


def _why(name, err):
    """What a reader says about a file, on its own card."""
    why = re.sub(rf"^{re.escape(name)} ", "It ", str(err)).removeprefix(f"{name}: ")
    return why[:1].upper() + why[1:]


class Session:
    """One visit: the files that were added, and the draft made from them."""

    def __init__(self, folder, mark=""):
        self.folder, self.texts, self.cards, self.case, self.mark = Path(folder), {}, {}, None, mark
        (self.folder / "in").mkdir(parents=True, exist_ok=True)

    def _path(self, name):
        return self.folder / "in" / Path(name).name

    def _list(self, name):
        """The list that the app saved for the next year, in a folder of its own under the name that the app gave it. A phone can add something to that name."""
        named = re.search(r"Покупки за \d{4}(?: до \d{4}-\d\d-\d\d)?", name)
        if not named or any(mark in name for mark in report.MARKS):
            raise ValueError(f"{name} belongs to a draft that can't be filed, so it can't be used for another year" if named else
                             f"{name} looks like a list of purchases that the app saved, but its name doesn't say for which year. The app calls it Покупки за <year>.csv")
        path = self.folder / "lists" / Path(name).name / f"{named[0]}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self._path(name), path)
        return path

    def add(self, name, data):
        """Keeps the file and says what it is. A file that can't be used says why, in words for the person."""
        import pdfplumber
        data = data.to_bytes() if hasattr(data, "to_bytes") else data       # a browser array
        self._path(name).write_bytes(data)
        self.texts, self.cards = ({k: v for k, v in kept.items() if k[0] != name} for kept in (self.texts, self.cards))
        found = {"id": hashlib.sha256(data).hexdigest(), "type": None, "why": "", "text": False}       # text: a copy of it can be reported
        if data[:2] == b"PK":                        # a Word or Excel file
            try:
                text = office_text(self._path(name))
                if recognise.tax_free(text):
                    return found | {"why": f"This is {recognise.ONLY_TAX_FREE}"}
                found["type"] = recognise.kind(text)
                found["text"] = not is_sheet(self._path(name)) or found["type"] in (None, *mask.TABLES)
            except cli.UnreadableStatement:
                pass
            return found | {"why": "" if found["type"] else "Not a statement the app knows"}
        if b"%PDF" not in data[:1024]:               # a phone can rename or relabel a file, so only what is in it counts
            start = data[:5000].decode("utf-8-sig", "ignore")
            if recognise.is_csv(start) and recognise.kind(start):
                return found | {"type": recognise.kind(start), "text": recognise.kind(start) in mask.TABLES}
            if other := recognise.other(start):
                return found | {"why": f"This is {other}"}
            if mask.table(data):
                return found | {"why": "Not a statement the app knows", "text": True}
            return found | {"why": "Not a PDF, a Word or Excel file or a CSV that the app knows"}
        try:
            with pdfplumber.open(self._path(name)) as pdf:
                text = pdf.pages[0].extract_text() or "" if pdf.pages else ""
                if recognise.tax_free(text):               # the certificate that counts can be on another page
                    text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        except Exception as err:                                      # a damaged or locked file can fail in many ways
            return found | {"why": "This PDF is locked with a password" if "password" in repr(err).lower() else "This PDF can't be opened"}
        if not text.strip():
            return found | {"why": "This is a picture, so its text can't be read here"}
        if example.NOTE in text and self.mark != "example":
            return found | {"why": "This is from the example, not a real statement"}
        if recognise.tax_free(text):
            return found | {"why": f"This is {recognise.ONLY_TAX_FREE}"}
        found["type"] = recognise.kind(text)
        found["text"] = found["type"] != filed.TYPE             # a copy of a return would be about nothing but its owner
        return found | {"why": "" if found["type"] else "Not a statement the app knows"}

    def example(self):
        """Everything that an invented person entered. The page keeps it in a visit of its own, so it never meets the person's files."""
        return example.STATE | {"files": {name: self.add(name, data) for name, data in example.files().items()}}

    def report(self, name, kind, year, keep=False):
        """A copy of a statement without anything about its owner, for the person to look at. It goes nowhere by itself.
        `keep`: the person looked at the headings of an unknown table and says that nothing in them is theirs."""
        text = (not kind and mask.table(self._path(name).read_bytes())) or self._text(self._path(name), kind, [])
        head = None if kind else mask.headings(text)
        text, same = mask.copy(text, kind, int(year), cli.READERS.get(kind), __version__, keep=head[0] if head and keep else None)
        return {"text": text, "same": same, "known": bool(kind), "headings": head[1] if head else ""}

    def remove(self, name):
        self._path(name).unlink(missing_ok=True)

    def _text(self, path, kind, pictures):
        key = path.name, kind
        if key not in self.texts:
            seen = []
            self.texts[key] = cli.text_for(path, kind, seen), seen
        text, seen = self.texts[key]
        pictures += seen
        return text

    def _short(self, name, kind, year):
        """What to do about a statement that ends before the year does."""
        try:
            gone = readback.missing(kind, self._text(self._path(name), kind, []), year)
        except (cli.UnreadableStatement, ValueError, OSError):
            return ""
        return gone and gone + (" Download it again in January." if cli.running(year) else " Download one that covers the whole year.")

    def _older(self, name, kind, year):
        """The card of a file from before this year, which only says something about shares, and `older`, its year. If it can't be used, `why` instead of the card. {} if it isn't one."""
        if kind == recognise.LIST:
            path = self._list(name)
            rows, separate, listed = cli.purchases(path, year)
            left = [*rows, *separate, *(listed[2] if listed else [])]
            return {"older": int(history.LIST.fullmatch(path.name)[1]), "card": readback.card(kind, "", Records(lots=left), year, before=True)}
        try:
            its = readback.last_year(kind, self._text(self._path(name), kind, [])) if kind in cli.SHARES else None
        except (cli.UnreadableStatement, ValueError):
            its = None                      # what is wrong with it has nothing to do with the year
        if not its or its >= year:
            return {}
        try:
            found, text, pictures = cli.read({"type": kind}, self._path(name), its, name, self._text, self.mark)
        except (cli.UnreadableStatement, ValueError) as err:
            return {"older": its, "why": f"It is from {its}. {_why(name, err).rstrip('.')}."}
        if short := readback.missing(kind, text, its):          # what was owned when it ended says nothing about the next year
            return {"older": its, "why": f"It is from {its}. {short} Download one that covers the whole year."}
        return {"older": its, "card": readback.card(kind, text, found, its, pictures, before=True)}

    def _card(self, name, kind, year, partial=False):
        """`partial`: the person agreed to count it although it ends before the year does."""
        if (name, kind, year, partial) not in self.cards:
            try:
                found, text, pictures = cli.read({"type": kind, "partial": partial}, self._path(name), year - (kind == filed.TYPE), name, self._text, self.mark) if kind != recognise.LIST else (None, "", [])
                seen = self._older(name, kind, year) if not found else {"card": readback.card(kind, text, found, year, pictures), "short": self._short(name, kind, year), "wants": _wants(kind, found)}
            except (cli.UnreadableStatement, ValueError, OSError) as err:
                why = _why(name, err)
                short = self._short(name, kind, year)
                early = bool(short and re.search(r"the whole of|is not for", why))          # nothing else is known to be wrong
                seen = not early and kind != recognise.LIST and self._older(name, kind, year) or {"why": short if early else " ".join(filter(None, [why.rstrip(".") + "." if short else why, short])), "early": early}
            except Exception as err:                                  # a file may hold something no reader expects
                seen = {"why": f"The app could not read this file ({type(err).__name__})"}
            self.cards[name, kind, year, partial] = seen
        return self.cards[name, kind, year, partial]

    def check(self, files, year, partial="[]"):
        """What was read from each file, or why it can't be used for this year. `files` is {name: kind} as text, `partial` the names of those that may end early."""
        seen = {name: dict(self._card(name, kind, int(year), name in json.loads(partial))) for name, kind in json.loads(files).items()}
        said = readback.between({n: (json.loads(files)[n], c["card"]) for n, c in seen.items() if "card" in c and "older" not in c})
        return {name: c | {"notes": [n for n in (c.get("short"), *said.get(name, [])) if n]} for name, c in seen.items()}

    def _profile(self, s):
        used, files = set(s["used"]), s["files"]
        profile = {"year": int(s["year"]), "documents": [{"type": f["type"], "file": n} | ({"partial": True} if f.get("partial") is True else {}) for n, f in files.items() if f["type"]]}
        profile["earlier_documents"] = [d | {"year": profile["year"] - 1} for d in profile["documents"] if d["type"] == filed.TYPE]
        profile["documents"] = [d for d in profile["documents"] if d["type"] != filed.TYPE]
        older = {n: f["kind"] for n, f in files.items() if f.get("older") and not f.get("why")}
        profile["earlier_documents"] += [{"type": kind, "file": n, "year": int(files[n]["older"])} for n, kind in older.items() if kind != recognise.LIST]
        lists = [n for n, kind in older.items() if kind == recognise.LIST]
        if len(lists) > 1:
            raise ValueError(f"{' and '.join(lists)} each say what you owned when a year began. Keep only the newest")
        profile["earlier"] = [str(self._list(n).parent.relative_to(self.folder)) for n in lists]
        types = [d["type"] for d in profile["documents"]]
        for name, needs, once in USES.values():
            for t in [*needs, *(c for c, (_, replaced, _) in CSV.items() if set(replaced) & set(needs))]:
                if once and types.count(t) > 1:
                    raise ValueError(f"There are {types.count(t)} {name} files. Each covers the whole year, so keep only one")
        if "salary" not in used:
            profile["employment"] = {}
        elif str(s["salary"].get("taxable") or "").strip():
            profile["employment"] = {"taxable": str(_amount(s["salary"]["taxable"], "Salary")), "tax_withheld": str(_amount(s["salary"].get("tax_withheld") or 0, "Tax withheld"))}
        less = s.get("reliefs") or {}
        if less.get("none") or str(less.get("amount") or "").strip():
            profile["reliefs"] = {"amount": "0" if less.get("none") else str(_amount(less["amount"], "Tax reliefs"))}
        if less.get("without_cash") and not less.get("none"):
            profile["reliefs"] = profile.get("reliefs", {}) | {"paid_without_cash": True}
        if health := {k: str(_amount(x, "Your own health insurance")) for k, x in (s.get("health") or {}).items() if str(x or "").strip()}:
            profile["own_health"] = health
        typed = []
        for r in s["purchases"]:
            symbol = r["symbol"].strip()
            try:
                date.fromisoformat(r["acquired"])
            except ValueError:
                raise ValueError(f"Purchase of {symbol or 'a security'}: enter its date") from None
            if not symbol or not _amount(r["quantity"], f"Quantity of {symbol}"):
                raise ValueError("Each purchase needs a symbol and a quantity")
            typed.append({"symbol": symbol, "acquired": r["acquired"], "currency": r["currency"], "quantity": str(_amount(r["quantity"], "Quantity")), "cost": str(_amount(r["cost"], f"Price paid for {symbol}")),
                          "source": "entered by you", "broker": r.get("broker", "")})
        if typed:
            with open(self.folder / PURCHASES, "w", encoding="utf-8", newline="") as f:
                table = csv.DictWriter(f, list(typed[0]))
                table.writeheader()
                table.writerows(typed)
            profile["opening_purchases"] = PURCHASES
        profile["manual_income"] = [_income(r) for r in s["income"]]
        profile["payouts"] = [{k: r.get(k) for k in ("date", "currency", "plan")} | {k: str(_amount(r.get(k), f"Payout, {k}")) for k in ("units", "amount") if k == "units" or r.get(k) or r.get("payslip") != "yes"}
                              | ({"payslip": r["payslip"] == "yes"} if r.get("payslip") else {}) for r in s.get("payouts", [])]
        if any(r.get("payslip") not in (None, "", "yes", "no") for r in s.get("payouts", [])):
            raise ValueError("Payout: say if it was taxed with your salary, yes or no")
        profile["isins"] = {symbol: isin for symbol, isin in map(_isin, s["isins"]) if symbol}
        return profile, types

    def draft(self, state):
        """The result page for everything entered so far."""
        s = json.loads(state)
        profile, types = self._profile(s)
        case = cli.open_case(self.folder / "in", profile, self.folder, self._text, self.mark)
        ask, missing = lambda *a, lacks="": case.more.append(Question(*a, lacks=lacks)), {}
        owns = {*cli.SHARES, "revolut-flexible-cash"} - {"ibkr-trades"}         # the files that say which shares and fund units you own. That one only adds the markets, and a purchase that is missing without it has its own question
        for key in s["used"]:
            for t, what in USES.get(key, ("", {}, False))[1].items():
                if t not in types and t not in EXTRA and not any(c in types and t in replaced + optional for c, (_, replaced, optional) in CSV.items()):
                    if any(not f["type"] and not f.get("older") and f.get("kind") == t for f in s["files"].values()):
                        continue                                          # it is there, and the question about it says what is wrong
                    ask("missing file", f"{USES[key][0]}: the {what} for {case.rules['year']} is missing.", lacks=(t in owns) * f"What you own at {USES[key][0]}. The app doesn't have its {what}, so add it to Part I by hand.")
                    missing[t] = case.more[-1].id
        if "other" in s["used"] and not s["income"]:                  # only a draft from before the page started with the files has it
            ask("other", "You used something the app can't read. Add its income by hand.")
        for name, f in s["files"].items():
            if not f["type"] and (f.get("why") or not f.get("older")):
                ask("not_recognised", f"{name}: {(f['why'] or 'not used').rstrip('.')}.", name, lacks=(f.get("kind") in owns and not f.get("older")) * f"What you own by {name}. The app didn't use this file, so add it to Part I by hand.")
        known, saved = case.rules["choices"], s.get("review") or {}
        case.review = {"choices": {k: v for k, v in ((k, renamed(case.rules, k, v)) for k, v in saved.get("choices", {}).items()) if v in known.get(k, {}).get("options", {})},
                       "segments": dict(saved.get("segments", {})), "foreign_tax": dict(saved.get("foreign_tax", {})), "shares": dict(saved.get("shares", {})), "filed": dict(saved.get("filed", {})), "free": {k: v for k, v in saved.get("free", {}).items() if v[0] in ("", *FREE)}, "register": dict(saved.get("register", {})), "sold_on": {k: v for k, v in saved.get("sold_on", {}).items() if v in named_markets()}, "not_companies": list(saved.get("not_companies", [])), "countries": {k: v for k, v in saved.get("countries", {}).items() if v in COUNTRY}, "settled": dict(saved.get("settled", {}))}
        case.review["settled"] = {q: note for q, note in case.review["settled"].items() if note != WITHOUT}          # only `without` says it now
        for t in s.get("without") or []:
            if t in missing:
                case.review["settled"].setdefault(missing[t], WITHOUT)
        case.join()
        self.missing = missing
        self.case, case.page = case, True
        return self.show(EXAMPLE if self.mark == "example" and not case.review["segments"] and not case.review["register"] else "")

    def show(self, message=""):
        result = self.case.draft()
        save = "<button type=button class=go data-save>Download</button>"
        folder = workbooks.folder_name(result.year, self.case.mark)
        form = "NAP's form with its figures, " * guide.there(self.case.rules, self.case.mark) + "your list of shares as an Excel file for NAP's site, " * guide.list_for_site(result, self.case.rules, self.case.mark)
        where = f"The download is one zip with the folder {folder}: the draft, {form}four workbooks and your statements."
        return {"html": screen.body(self.case, result, message, save, where, ADD) + NEXT * guide.there(self.case.rules, self.case.mark), "form": guide.body(result, self.case.rules, self.case.mark, self.case.held), "review": self.case.review, "left": len(result.questions), "folder": folder, "without": [t for t, q in self.missing.items() if q in self.case.review["settled"]]}

    def act(self, form):
        """One change on the result page, the same ones the review screen of the installed app takes."""
        form = json.loads(form)
        if form.get("action") == "write":
            raise ValueError("That change was not understood")
        return self.show(screen.apply(self.case, self.folder, {k: [v] for k, v in form.items()}))

    def zip(self, state):
        """The year folder as one file. The answers in it can be opened again on the page."""
        out, s = self.folder / "out", json.loads(state)
        shutil.rmtree(out, ignore_errors=True)
        folder, result = self.case.write(out)
        kept = {k: s.get(k, []) for k in ("year", "used", "salary", "reliefs", "health", "purchases", "payouts", "income", "isins")} | {"without": [] if self.case.mark == "preliminary" else s.get("without", [])} | {"review": self.case.review | ({"settled": {}} if self.case.mark == "preliminary" else {})} | ({"example": True} if self.mark == "example" else {})
        (folder / workbooks.named(ANSWERS.format(result.year), self.case.mark)).write_text(json.dumps(kept, ensure_ascii=False, indent=2), "utf-8")
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
            for path in sorted(folder.iterdir()):
                z.write(path, f"{folder.name}/{path.name}")
        return data.getvalue()


def call(session, name, *args):
    """Runs one step for the page. An expected problem comes back as words, never as a crash."""
    try:
        return json.dumps({"ok": getattr(session, name)(*args)}, ensure_ascii=False)
    except (cli.UnreadableStatement, cli.MissingRate, ValueError, OSError) as err:
        return json.dumps({"error": report.on_the_page(str(err))}, ensure_ascii=False)
    except Exception as err:                                          # a file may hold something no reader expects
        return json.dumps({"error": f"The app could not finish this step ({type(err).__name__}: {err})"}, ensure_ascii=False)


__all__ = ["Session", "about", "call"]
