"""Shared helpers for reading text statements."""
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from ..recognise import BOOK, SHEET, is_csv
from ..recognise import other as unusable
from . import ocr


class UnreadableStatement(Exception):
    pass


def covers(first, last, year, partial=False):
    """If a statement from the first to the last day can stand for this year. It starts with the year and ends with it.
    partial: the person agreed that this file counts although it ends earlier in the year."""
    return first == date(year, 1, 1) and last is not None and (first <= last <= date(year, 12, 31) if partial else last == date(year, 12, 31))


MONEY = re.compile(r"(?:\b(?:EUR|USD|GBP|BGN)|[€$£]) ?-?\d|\d ?(?:(?:EUR|USD|GBP|BGN)\b|[€$£])|(?<![\d.,/])\d[\d ,]*\.\d\d(?![\d.,/])")


def _hidden_styles(tree, name):
    """The styles of a Word file whose text isn't shown. A style takes over what the one that it's based on says."""
    value = lambda node: next((v for k, v in node.attrib.items() if k.endswith("}val")), "on")
    said, based = {}, {}
    for style in (x for x in tree if name(x) == "style"):
        key = next((v for k, v in style.attrib.items() if k.endswith("}styleId")), None)
        for x in style:
            if name(x) == "basedOn":
                based[key] = value(x)
            said.update((key, value(v) not in ("0", "false", "off")) for v in x if name(x) == "rPr" and name(v) == "vanish")

    def hides(key, seen=()):
        return said[key] if key in said else key in based and key not in seen and hides(based[key], (*seen, key))
    return {key for key in {*said, *based} if hides(key)}


def docx_text(path):
    """The text of a Word file, one line per paragraph or table row."""
    import zipfile
    import zlib
    from xml.etree import ElementTree
    name = lambda node: node.tag.rpartition("}")[2]              # Word has two sets of names for the same parts

    def parts(node):
        """The children, also those inside a wrapper that Word does not show."""
        for child in node:
            if name(child) in ("sdt", "sdtContent", "customXml", "ins", "moveTo"):
                yield from parts(child)
            elif name(child) == "AlternateContent":             # the same content twice, for newer and older programs
                yield from parts(next(iter(child), child))
            else:
                yield child

    def setting(node, what, where="rPr"):
        found = next((x for p in node if name(p) == where for x in p if name(x) == what), None)
        return None if found is None else next((v for k, v in found.attrib.items() if k.endswith("}val")), "on")

    def words(node, unseen=False):
        """The text as it is shown. A break inside it stays a break, so that two figures never become one. unseen: the style of its paragraph hides it."""
        out, unseen = [], unseen or setting(node, "pStyle", "pPr") in hidden
        for child in node:
            kind = name(child)
            if kind == "r" and ((own := setting(child, "vanish")) not in (None, "0", "false", "off") or own is None and (setting(child, "rStyle") in hidden or unseen)):
                continue
            if kind == "r" and setting(child, "vertAlign") in ("superscript", "subscript"):     # a footnote mark is not part of a figure
                out.append("\n" + words(child) + "\n")
                continue
            if kind == "t":
                out.append(child.text or "")
            elif kind == "noBreakHyphen":
                out.append("-")
            elif kind == "sym":
                out.append("?")             # a sign from a symbol font, which can be a minus
            elif kind in ("br", "cr", "tab", "ptab"):
                out.append("\n")
            elif kind == "AlternateContent":
                out.append(words(child[:1]))
            elif kind in ("p", "tbl", "txbxContent"):
                out.append("\n" + words(child) + "\n")
            elif kind not in ("moveFrom", "del"):
                out.append(words(child, unseen))
        return "".join(out)

    def lines(node):
        for child in parts(node):
            if name(child) == "p":
                yield from words(child).splitlines()
            elif name(child) == "tbl":
                for row in (r for r in parts(child) if name(r) == "tr"):
                    cells = [" | ".join(filter(None, map(str.strip, words([x for x in parts(c) if name(x) != "tbl"]).splitlines()))) for c in parts(row) if name(c) == "tc"]
                    yield re.sub(r"(\d)\t(?=[\d.,])", r"\1 | ", "\t".join(filter(None, cells)))
                    yield from (x for c in parts(row) for t in parts(c) if name(t) == "tbl" for x in lines([t]))
            else:
                yield from words([child]).splitlines()

    try:
        with zipfile.ZipFile(path) as z:
            tree = lambda part: ElementTree.fromstring(z.read(part))
            hidden = _hidden_styles(tree("word/styles.xml"), name) if "word/styles.xml" in z.namelist() else set()
            body = next(x for x in tree("word/document.xml") if name(x) == "body")
            if any(MONEY.search(words(tree(part))) for part in z.namelist() if re.fullmatch(r"word/(?:header|footer|footnotes|endnotes)\d*\.xml", part)):
                raise UnreadableStatement(f"{Path(path).name} has an amount in a header, a footer or a note, and the app doesn't read those in a Word file. Save it as a PDF")
        return "\n".join(" ".join(x.split()) for x in lines(body))
    except (zipfile.BadZipFile, KeyError, StopIteration, ElementTree.ParseError, zlib.error, RuntimeError):     # also a password or endless nesting
        raise UnreadableStatement(f"{Path(path).name} is not a Word file the app can read") from None


def _written(cell):
    """A cell of an Excel sheet as a CSV would write it. Excel shows a number with up to 15 digits, but its file can hold a trace of rounding after them.
    1.375 becomes 1.3750, because as a text it could also be 1375."""
    if isinstance(cell, float):
        text = f"{Decimal(f'{cell:.15g}'):f}"
        return text + "0" * (len(text.partition(".")[2]) == 3)
    return cell.isoformat() if hasattr(cell, "isoformat") else cell


def sheet_text(path):
    """The sheet of an Excel file as the text of a CSV. The account statement of eToro has several. There a row with its name stands before each one."""
    import csv
    import io

    from openpyxl import load_workbook          # it refuses a path with another ending, which a phone can give the file
    try:
        sheets = {sheet.title.strip(): [*sheet.values] for sheet in load_workbook(io.BytesIO(Path(path).read_bytes())).worksheets}
    except Exception:                       # a damaged or locked file can fail in many ways
        raise UnreadableStatement(f"{Path(path).name} is not an Excel file the app can read") from None
    filled = [rows for rows in sheets.values() if any(map(any, rows))]
    if len(filled) != 1 and not BOOK <= {*sheets}:
        raise UnreadableStatement(f"{Path(path).name} has {len(filled) or 'no'} sheets with something in them. The app reads only files with one, and the account statement of eToro in English")
    rows = [row for name, its in sheets.items() for row in ((SHEET, name), *its)] if BOOK <= {*sheets} else filled[0]
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(map(_written, row) for row in rows)
    return out.getvalue()


def office_text(path):
    """The text of a Word or Excel file."""
    return sheet_text(path) if is_sheet(path) else docx_text(path)


def is_sheet(path):
    """If a file is one of Excel. All files of Office are a zip, and only the names inside tell them apart."""
    import zipfile
    return zipfile.is_zipfile(path) and "xl/workbook.xml" in zipfile.ZipFile(path).namelist()


def text_of(path, pictures=None, recognise=False, rows=None):
    """The text of a PDF, a Word or Excel file or a CSV. Page numbers that hold only a picture, and could not be read, are added to `pictures`.
    `rows` can read tables from the position of the words. Its lines go to the end of the text."""
    data = Path(path).read_bytes()
    start = data[:4]
    if is_csv(data[:5000].decode("utf-8-sig", "ignore")):
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise UnreadableStatement(f"{Path(path).name} was saved by another program. Download it again, and don't open it in Excel first") from None
    if start != b"%PDF" and (other := unusable(data[:5000].decode("utf-8-sig", "ignore"))):
        raise UnreadableStatement(f"{Path(path).name} is {other}")
    if start == b"\xd0\xcf\x11\xe0":
        raise UnreadableStatement(f"{Path(path).name} is an old or password-protected Office file. Save it as a PDF")
    if start[:2] == b"PK":
        text = office_text(path)
        if len(text.strip()) < 50:
            raise UnreadableStatement(f"{Path(path).name} has no readable text")
        return text
    import pdfplumber
    from pdfplumber.utils.exceptions import PdfminerException
    try:
        opened = pdfplumber.open(path)
    except PdfminerException:
        raise UnreadableStatement(f"{Path(path).name} can't be opened. It is damaged, has a password or is not a PDF") from None
    pages = None
    try:
        with opened as pdf:
            pages, tables = [page.extract_text() or "" for page in pdf.pages], rows([page.extract_words() for page in pdf.pages]) if rows else []
            if pictures is not None:
                for n, page in enumerate(pdf.pages, 1):
                    if pages[n - 1].strip() or not page.images:
                        continue
                    if recognise and ocr.available():
                        pages[n - 1] = f"{ocr.MARK}\n{ocr.lines(page)}"
                    else:
                        pictures.append(n)
                if len(pictures) == len(pages):
                    return ""
    except Exception:                       # a damaged page can fail in many ways, and again when the file is closed
        if pages is None:
            raise UnreadableStatement(f"{Path(path).name} has a page that can't be read. It is damaged, so download it again") from None
        raise
    text = "\n".join(pages)
    if len(text.strip()) < 50:
        raise UnreadableStatement(f"{Path(path).name} has no readable text. It is probably a picture.")
    return text + ("\nCash rows\n" + "\n".join(tables) if tables else "")


def number(text):
    """1234.5, 1,234.5 or 1 234.5. Anything else, such as a decimal comma, is refused, because guessing could change the amount."""
    text = " ".join(text.replace("€", "").split())
    if not re.fullmatch(r"-?(?:(?:\d+|[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d{0,2}(?: \d{3})+)(?:\.\d+)?|\.\d+)(?:E-?\d+)?", text):
        raise UnreadableStatement(f"The amount {text!r} is not in a form the app can read")
    return Decimal(text.replace(",", "").replace(" ", ""))


def none_negative(amounts, source):
    if any(a is not None and a < 0 for a in amounts):
        raise UnreadableStatement(f"{source}: an income is negative, so it needs a look")


def one_statement(line, text, source):
    """Refuses a file with a line that stands once in a statement, and here more often. Two statements can belong to two accounts."""
    if len(re.findall(line, text, re.M)) > 1:
        raise UnreadableStatement(f"{source} has more than one statement in it. Save each one as a file of its own")


def one(pattern, text, what):
    """The single value for a pattern. Missing or conflicting values are errors, never zero."""
    values = {number(v) for v in re.findall(pattern, text, re.M)}
    if len(values) != 1:
        raise UnreadableStatement(f"Expected one value for {what}, found {len(values)}")
    return values.pop()
