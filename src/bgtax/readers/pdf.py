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
    from xml.etree import ElementTree
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    words = lambda node: " ".join("".join(t.text or "" for t in node.iter(f"{w}t")).split())
    try:
        with zipfile.ZipFile(path) as z:
            body = ElementTree.fromstring(z.read("word/document.xml")).find(f"{w}body")
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError):
        raise UnreadableStatement(f"{Path(path).name} is not a Word file the app can read") from None
    lines = []
    for block in body:
        lines += [" ".join(filter(None, map(words, row.iter(f"{w}tc")))) for row in block.iter(f"{w}tr")] if block.tag == f"{w}tbl" else [words(block)]
    return "\n".join(lines)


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
    return Decimal(text.replace(",", "").replace("€", "").strip())


def one(pattern, text, what):
    """The single value for a pattern. Missing or conflicting values are errors, never zero."""
    values = {number(v) for v in re.findall(pattern, text, re.M)}
    if len(values) != 1:
        raise UnreadableStatement(f"Expected one value for {what}, found {len(values)}")
    return values.pop()
