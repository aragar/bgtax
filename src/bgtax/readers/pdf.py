"""Shared helpers for reading text statements."""
import re
from decimal import Decimal
from pathlib import Path

from . import ocr


class UnreadableStatement(Exception):
    pass


def docx_text(path):
    """The text of a Word file, one line per paragraph or table row."""
    import zipfile
    import zlib
    from xml.etree import ElementTree
    name = lambda node: node.tag.rpartition("}")[2]              # Word has two sets of names for the same parts

    def words(node):
        """The text as it is shown. A break inside it stays a break, so that two figures never become one."""
        out = []
        for child in node:
            kind = name(child)
            if kind == "t":
                out.append(child.text or "")
            elif kind == "noBreakHyphen":
                out.append("-")
            elif kind in ("br", "cr", "tab"):
                out.append("\n")
            elif kind not in ("moveFrom", "del", "tbl"):
                out.append(words(child) + ("\n" if kind == "p" else ""))
        return "".join(out)

    def lines(node):
        for child in node:
            if name(child) == "p":
                yield from words(child).splitlines()
            elif name(child) == "tbl":
                for row in (r for r in child if name(r) == "tr"):
                    cells = [" | ".join(filter(str.strip, words(c).splitlines())) for c in row if name(c) == "tc"]
                    yield re.sub(r"(\d)\t(?=[\d.,])", r"\1 | ", "\t".join(filter(str.strip, cells)))
                    yield from (x for c in row for t in c if name(t) == "tbl" for x in lines([t]))
            elif name(child) in ("sdt", "sdtContent"):
                yield from lines(child)

    try:
        with zipfile.ZipFile(path) as z:
            body = next(x for x in ElementTree.fromstring(z.read("word/document.xml")) if name(x) == "body")
    except (zipfile.BadZipFile, KeyError, StopIteration, ElementTree.ParseError, zlib.error):
        raise UnreadableStatement(f"{Path(path).name} is not a Word file the app can read") from None
    return "\n".join(" ".join(x.split()) for x in lines(body))


def text_of(path, pictures=None, recognise=False, rows=None):
    """The text of a PDF. Page numbers that hold only a picture, and could not be read, are added to `pictures`.
    `rows` can read tables from the position of the words. Its lines go to the end of the text."""
    if Path(path).read_bytes()[:2] == b"PK":
        return docx_text(path)
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        pages = [page.extract_text() or "" for page in pdf.pages]
        tables = rows([page.extract_words() for page in pdf.pages]) if rows else []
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
    text = "\n".join(pages)
    if len(text.strip()) < 50:
        raise UnreadableStatement(f"{Path(path).name} has no readable text. It is probably a picture.")
    return text + ("\nCash rows\n" + "\n".join(tables) if tables else "")


def number(text):
    """1234.5, 1,234.5 or 1 234.5. Anything else, such as a decimal comma, is refused, because guessing could change the amount."""
    text = " ".join(text.replace("€", "").split())
    if not re.fullmatch(r"-?(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,3}(?: \d{3})+)?(?:\.\d+)?(?:E-?\d+)?", text) or not re.search(r"\d", text):
        raise UnreadableStatement(f"The amount {text!r} is not in a form the app can read")
    return Decimal(text.replace(",", "").replace(" ", ""))


def one(pattern, text, what):
    """The single value for a pattern. Missing or conflicting values are errors, never zero."""
    values = {number(v) for v in re.findall(pattern, text, re.M)}
    if len(values) != 1:
        raise UnreadableStatement(f"Expected one value for {what}, found {len(values)}")
    return values.pop()
