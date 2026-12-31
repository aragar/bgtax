"""The page's texts in Bulgarian. Python writes everything in English, and the page looks up each text that it shows.

`data/bg.json` has the pairs. A text can have places for values: {n} for a number, {cur} for a currency, {d} for a day like
2026-05-04, {day} for one like 4 May 2026 and {t} for another text, which are looked up too, {file} and {q} for a file or words
that somebody wrote, {who} for one or more names, and any other name, such as {a}, for a name that stays as it is. A digit tells two of a kind apart: {n}, {n1}. A value never goes past the end of a sentence.
`values` are pairs for what stands only in such a place, like "{t} and {t1}", because on its own such a pair would fit
nearly every sentence. `names` are the same for {who}. web/words.js does the same in the browser.
A text without a pair stays in English as a whole, so no sentence is half in one language.
"""
import json
import re
from functools import cache
from pathlib import Path

HOLE = re.compile(r"\{(\w+)\}")
KINDS = {"n": r"([+−-]?\d[\d.,]*%?)", "cur": "([A-Z]{3})", "d": r"(\d{4}-\d\d-\d\d|\d\d\.\d\d\.\d{4})", "day": r"(\d{1,2} [A-Z][a-z]{2,3}(?: \d{4})?)"}
ANY = r"((?:(?:Inc|Ltd|Corp|Co|No)\. |(?![.?!] )[\s\S])+?)"
PROSE = re.compile(r"\b[a-z]{2,} [a-z]{2,}\b", re.ASCII)          # two small words in a row
SENTENCES = re.compile(r"(?<=[.?!]) (?=[^a-zа-я\s])")


@cache
def pairs():
    return json.loads((Path(__file__).parent / "data" / "bg.json").read_text("utf-8"))


@cache
def patterns(part):
    """[(pattern, names, the other text)], the one with the most words of its own first."""
    found = []
    for text, other in pairs()[part].items():
        if names := HOLE.findall(text):
            own = HOLE.split(text)
            made = "".join(KINDS.get(x.rstrip("0123456789"), ANY) if i % 2 else re.escape(x) for i, x in enumerate(own))
            found.append((re.compile(made, re.ASCII), names, other, len("".join(own[::2]))))
    return [x[:3] for x in sorted(found, key=lambda x: -x[3])]


def _one(text, part):
    """The pair of one text. A list or a sentence can write the same words with a small or a capital letter first, and with or without a full stop."""
    swapped = lambda x: (x[0].lower() if x[0].isupper() else x[0].upper()) + x[1:]
    if said := _exactly(text, part):
        return said
    if said := _exactly(swapped(text), part):
        return swapped(said)
    if len(text) > 1 and text[-1] == "." and text[-2] != "." and (said := _exactly(text[:-1], part) or _exactly(swapped(text[:-1]), part)):
        return (said if _exactly(text[:-1], part) else swapped(said)) + "."
    return None


def _exactly(text, part):
    if text in pairs()[part]:
        return pairs()[part][text]
    for pattern, names, other in patterns(part):
        if m := pattern.fullmatch(text):
            said = {name: _held(name.rstrip("0123456789"), value) for name, value in zip(names, m.groups())}
            if None in said.values():
                continue
            return HOLE.sub(lambda x: said[x[1]], other)
    return None


def _held(kind, text):
    """What stands in a place. Words of the app that have no pair give None, so that the whole text stays in English."""
    if kind in ("file", "q"):
        return text
    if kind == "who":                    # only how names are joined, because a name can be one of the page's words
        return _one(text, "names") or (None if PROSE.search(text) else text)
    return kind in ("t", "day") and (_one(text, "texts") or _one(text, "values")) or (None if PROSE.search(text) else text)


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
