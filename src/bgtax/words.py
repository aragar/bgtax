"""The page's texts in Bulgarian. Python writes everything in English, and the page looks up each text that it shows.

`data/bg.json` has the pairs. A text can have places for values: {n} for a number, {cur} for a currency, {d} for a day like
2026-05-04, {day} for one like 4 May 2026 and {t} for another text, which are looked up too, {file} and {q} for a file or words
that somebody wrote, {who} for one or more names, {s} for one or more sentences that must have a pair of their own, and any other name, such as {a}, for a name that stays as it is. A digit tells two of a kind apart: {n}, {n1}. A value never goes past the end of a sentence.
`values` are pairs for what stands only in such a place, like "{t} and {t1}", because on its own such a pair would fit
nearly every sentence. `names` are the same for {who}. web/words.js does the same in the browser.
A text without a pair stays in English as a whole, so no sentence is half in one language.
"""
import json
import re
from functools import cache
from pathlib import Path

HOLE = re.compile(r"\{(\w+)\}")
KINDS = {"n": r"([+−-]?\d(?:[\d.,]*\d)?%?)", "cur": "([A-Z]{3})", "d": r"(\d{4}-\d\d-\d\d|\d\d\.\d\d\.\d{4})", "day": r"(\d{1,2} [A-Z][a-z]{2,3}(?: \d{4})?)", "s": r"([\s\S]+)"}
ANY = r"((?:(?:Inc|Ltd|Corp|Co|No)\. |(?![.?!] )[\s\S])+?)"
TYPED = ("entered by you", "Payouts that you entered")          # what stands for a file if you typed it in
FILE = re.compile(rf"(?!.*(?:: |\d{{4}}-\d\d-\d\d in )).*\.[A-Za-z]{{3,5}}(?:, (?:page|row|sheet) \S+)*(?:(?:, | and )(?:{'|'.join(TYPED)}))*(?:, (?!.*\b[a-z]{{2,}} [a-z]{{2,}}\b)[^;]+)?", re.S | re.ASCII)          # one or more names of files, and at most a name from the last one after them
NOT_NAME = re.compile(r"(?:^|: )(?:[Ii]t|[Tt]hey|(?:[Tt]he|[Tt]his|[Yy]our) [a-z][\s\S]*)$|; |\.(?:pdf|csv|xlsx|docx)\b", re.ASCII)          # what stands for a file or a share, a list and a file are no name of a share or a platform
PROSE = re.compile(r"\b[a-z]{2,} (?:[a-z]{2,}\b|\d{4}-\d\d-\d\d)|\d{4}-\d\d-\d\d [a-z]{2,}\b", re.ASCII)          # two small words in a row, or one beside a day
SENTENCES = re.compile(r"(?<=[.?!]) (?=[^a-zа-я\s]|[^\s.?!]+\.(?:pdf|csv|xlsx|docx)\b)")          # a sentence can start with the name of a file


@cache
def pairs():
    return json.loads((Path(__file__).parent / "data" / "bg.json").read_text("utf-8"))


@cache
def patterns(part):
    """[(pattern, its own words, names, the other text)], the one with the most words of its own first."""
    found = []
    for text, other in pairs()[part].items():
        if names := HOLE.findall(text):
            own = HOLE.split(text)
            made = "".join(KINDS.get(x.rstrip("0123456789"), ANY) if i % 2 else re.escape(x) for i, x in enumerate(own))
            found.append((re.compile(made, re.ASCII), own[::2], names, other))
    return sorted(found, key=lambda x: -len("".join(x[1])))


@cache
def _one(text, part):
    """The pair of one text. A list or a sentence can write the same words with a small or a capital letter first, and with or without a full stop. Of all pairs that fit, the one with the most words of its own counts."""
    swapped = lambda x: (x[0].lower() if x[0].isupper() else x[0].upper()) + x[1:]
    either = lambda x: _exactly(x, part) or ((found := _exactly(swapped(x), part)) and (found[0], swapped(found[1]))) or (0, None)
    size, said = either(text)
    if text.endswith("."):
        if len(text) > 1 and text[-2] != "." and (other := either(text[:-1]))[0] >= size and other[1]:
            return other[1] + "." * (not other[1].endswith("."))
    elif (other := either(text + "."))[0] > size + 1:
        return other[1].removesuffix(".") + "." * other[1].endswith("г.")          # „г.“ keeps the full stop, because it is short for a word
    return said


def _exactly(text, part):
    """(how many letters of its own the pair has, the other text)"""
    if text in pairs()[part]:
        return len(text), pairs()[part][text]
    for pattern, own, names, other in patterns(part):
        if text.startswith(own[0]) and text.endswith(own[-1]) and all(x in text for x in own) and (m := pattern.fullmatch(text)):          # its own words first, because that is much faster
            if part == "values" and any("; " in x for x in m.groups()):          # a list, which `_held` takes apart
                continue
            said = {name: _held(name.rstrip("0123456789"), value) for name, value in zip(names, m.groups(), strict=True)}
            if None not in said.values():
                made = HOLE.sub(lambda x: said[x[1]], other).replace("г..", "г.").replace(" в въвед", " във въвед")
                return len("".join(own)), made[0].upper() + made[1:] if text.startswith(TYPED) else made
    return None


def _held(kind, text):
    """What stands in a place. Words of the app that have no pair give None, so that the whole text stays in English."""
    if kind == "q":
        return text
    if kind == "file":
        said = re.sub("|".join(TYPED), lambda m: pairs()["names"][m[0]], text)
        return said if FILE.fullmatch(text) or text in TYPED else None
    if kind == "s":
        return bulgarian(text)
    if kind in ("t", "day"):
        items = re.split("; (?:and )?", text)
        said = [_one(x, "texts") or _one(x, "values") or (None if PROSE.search(x) else x) for x in items]
        return None if None in said else "; ".join(said)
    if NOT_NAME.search(text):
        return None
    return kind == "who" and _one(text, "names") or (None if PROSE.search(text) else text)          # in `names` there is only how names are joined, because a name can be one of the page's words


def bulgarian(text):
    """The text in Bulgarian, or None if it has no pair. Several sentences are looked up together first, then in the longest parts that have a pair."""
    if not text:
        return None
    parts, said, at = SENTENCES.split(text), [], 0
    while at < len(parts):
        for end in range(len(parts), at, -1):
            if found := _one(" ".join(parts[at:end]), "texts"):
                break
        else:
            return None
        said.append(found)
        at = end
    return " ".join(said)
