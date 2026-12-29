"""Reads a year folder and writes a draft return. Input files are never changed.

The folder holds the statements and a profile.toml that says what each file is.
See docs/usage.md for an example.
"""
import argparse
import csv
import json
import sys
import tomllib
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from . import compare, phone, report, screen, workbooks
from .engine import Engine, country_of, load_rules
from .model import Income, Lot, Question, Records
from .rates import MissingRate, Rates
from .readers import amundi, ibkr, loans, p2p, revolut
from .readers.pdf import UnreadableStatement, text_of

READERS = {"ibkr-trades": ibkr.trades, "ibkr-activity": ibkr.activity, "iuvo": p2p.iuvo, "mintos": p2p.mintos,
           "bondora": p2p.bondora, "robocash": p2p.robocash, "lendermarket": loans.lendermarket,
           "peerberry": loans.peerberry, "crowdestor": loans.crowdestor, "revolut-flexible-cash": p2p.revolut_flexible_cash,
           "revolut-securities": revolut.statement, "amundi": amundi.transactions}


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def load(folder, profile_path):
    """Everything that is read from files, once. `Case.draft` can then be repeated quickly."""
    profile = tomllib.loads(profile_path.read_text("utf-8"))
    rules, records, documents = load_rules(profile["year"]), Records(), []
    for doc in profile.get("documents", []):
        if doc["type"] not in READERS:
            raise ValueError(f"Unknown document type {doc['type']}. Known types: {', '.join(READERS)}")
        path, pictures, label = folder / doc["file"], [], None
        text = text_of(path, pictures, recognise=doc["type"] == "amundi",
                       rows=ibkr.cash_rows if doc["type"] == "ibkr-activity" else None)
        if text:
            found = READERS[doc["type"]](text, profile["year"], doc["file"])
        elif doc["type"] == "amundi":
            found = Records()            # the purchases can be typed in, see the question below
        else:
            raise UnreadableStatement(f"{path.name} has no readable text. It is a picture.")
        if pictures:
            how = (f' Install the "pictures" part of the app to read it, or enter its purchases under '
                   f'opening_purchases with the symbol "{amundi.SYMBOL}".') if doc["type"] == "amundi" else ""
            found.questions.append(Question("picture", f"Not read, because it is a picture: page {', '.join(map(str, pictures))}.{how}", doc["file"]))
        if doc["type"] == "amundi":
            years = {x.acquired.year for x in found.lots}
            label = f"_{years.pop()}_transaction" if len(years) == 1 and not pictures else "" if text else None
        elif found.income:
            label = found.income[0].currency
        documents.append((doc["type"], path, label))
        records.add(found)
    if "employment" not in profile:
        records.questions.append(Question("employment", "No salary is entered. If you had one, add it under [employment] in profile.toml, from your employer's certificate."))
    base = profile_path.parent
    if name := profile.get("opening_purchases"):
        typed = rows(base / name)
        # The file saved last year already holds the older purchases of its securities, less what was sold.
        carried = {r["symbol"] for r in typed if r.get("deductible")}
        records.lots = [x for x in records.lots if x.symbol not in carried or x.acquired.year >= profile["year"]]
        records.lots += [Lot(r["symbol"], date.fromisoformat(r["acquired"]), Decimal(r["quantity"]), Decimal(r["cost"]),
                             r["currency"], r["source"], Decimal(r["deductible"]) if r.get("deductible") else None,
                             r.get("deductible_currency") or r["currency"], r.get("isin") or "") for r in typed]
    amundi.finish(records)
    isins = profile.get("isins", {})
    for items in (records.trades, records.dividends):
        items[:] = [replace(x, isin=isins[x.symbol]) if not x.isin and x.symbol in isins else x for x in items]
    records.questions = [q for q in records.questions if q.topic != "isin" or any(not x.isin for x in [*records.trades, *records.dividends] if x.source == q.source)]
    for m in profile.get("manual_income", []):
        records.income.append(Income(m["platform"], str(m["code"]), Decimal(str(m["amount"])), m["currency"], m["source"], m.get("date")))
    for name in profile.get("compare", []):
        records.questions += compare.differences(base / name, records, profile["year"])
    rates = Rates.load(base / profile["rates"]) if "rates" in profile else Rates()
    case = Case(profile, rules, records, rates, documents, base / "review.json")
    if case.saved.exists():
        case.review |= json.loads(case.saved.read_text("utf-8"))
    return case


@dataclass
class Case:
    """One person's year: what was read, and what was decided on the review screen (kept in review.json)."""
    profile: dict
    rules: dict
    records: Records
    rates: Rates
    documents: list
    saved: Path
    review: dict = field(default_factory=lambda: {"choices": {}, "segments": {}, "settled": {}})

    def draft(self):
        p = self.profile
        answers = {(v["isin"], v["venue"]): v["segment"] for v in p.get("market_segments", [])}
        answers |= {tuple(k.split("|")): v for k, v in self.review["segments"].items()}
        result = Engine(self.rules, self.rates, answers, p.get("employment"), p.get("policy", "cautious"),
                        p.get("choices", {}) | self.review["choices"]).run(self.records)
        result.settled = [(q, self.review["settled"][q.id]) for q in result.questions if q.id in self.review["settled"]]
        result.questions = [q for q in result.questions if q.id not in self.review["settled"]]
        return result

    def write(self, out, replace=False):
        result = self.draft()
        folder = workbooks.write_year(out, self.documents, result, self.records, self.rates, country_of, replace)
        (folder / f"Чернова {result.year}.html").write_text(report.as_html(result, self.rules), "utf-8")
        (folder / f"Чернова {result.year}.json").write_text(report.as_json(result, self.rules), "utf-8")
        phone.save_pdf(folder / f"Чернова {result.year}.html")
        return folder, result


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bgtax", description="Draft a Bulgarian personal tax return from statements.")
    ap.add_argument("folder", type=Path, help="folder with the statements of one year")
    ap.add_argument("--profile", type=Path, help="defaults to profile.toml in that folder")
    ap.add_argument("--out", type=Path, required=True, help="folder that gets the new year folder, for example your tax archive")
    ap.add_argument("--replace", action="store_true", help="write the summary workbooks and the draft again")
    ap.add_argument("--review", action="store_true", help="open the draft in your browser and settle its questions there")
    a = ap.parse_args(argv)
    if a.out.resolve() == a.folder.resolve():
        ap.error("--out must not be the statements folder")
    try:
        case = load(a.folder, a.profile or a.folder / "profile.toml")
        if a.review:
            screen.serve(case, a.out)
            return 0
        folder, result = case.write(a.out, a.replace)
    except (UnreadableStatement, MissingRate, ValueError, OSError) as err:
        print(f"Stopped: {err}", file=sys.stderr)
        return 1
    print(f"Draft written to {folder}. {len(result.questions)} questions to settle.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
