"""On which segments of a market a share was listed on the day of a sale, by ESMA's register of financial instruments (FIRDS).

The app never asks the register itself. It makes a link, you open it, and you paste here what the register shows.
"""
import json
import re
from datetime import date, datetime, timedelta
from urllib.parse import quote

ADDRESS = "https://registers.esma.europa.eu/solr/esma_registers_firds/select"
FIELDS = "isin,mic,gnr_cfi_code,mrkt_trdng_start_date,mrkt_trdng_trmination_date,status_label,valid_from_date,valid_to_date"
ONLY = "{!terms f=mic method=docValuesTermsFilterPerSegment cost=101 cache=false}"        # looks at the segments of these shares only. A plain filter goes through millions of records, and the register gives up
AT_ONCE = 50            # shares in one link. With more, the register can take too long
WAIT = timedelta(7)     # what changes on a market is usually in the register a day or two later
WRONG = "That isn't a complete answer of ESMA's register. Open the link again, copy the whole page and paste it here"


def link(shares, today):
    """The address that shows where these shares are listed. `shares` maps an ISIN to the segments to ask about. The register repeats the day in its answer."""
    isins = sorted(shares)[:AT_ONCE]
    mics = sorted({mic.lower() for isin in isins for mic in shares[isin]})
    return f"{ADDRESS}?q=isin:({'+OR+'.join(isins)})&fq={quote(ONLY)}{','.join(mics)}&fl={FIELDS}&rows=10000&wt=json&indent=off&day={today}"


def read(text, today):
    """What you pasted, as {isin: {"read": day of the link, "asked": segments, "found": [[segment, first day, last day or ""], ...], "kinds": what it is}}, with the newest record of a segment first.

    `kinds`: the first two letters of its codes by ISO 10962, such as ES for a common share. An old record can have none."""
    try:
        got = json.loads(text[text.index("{"):text.rindex("}") + 1])
        head, records = got["responseHeader"], got["response"]["docs"]
        asked = head["params"]
        isins, mics = re.fullmatch(r"isin:\((.+)\)", asked["q"])[1].split(" OR "), re.fullmatch(r"\{[^}]*f=mic [^}]*\}(.+)", asked["fq"])[1].upper().split(",")
        day = min(date.fromisoformat(asked["day"]), today)
        if got["response"]["numFound"] != len(records) or head["status"] != 0 or head.get("partialResults"):
            raise ValueError
        out, newest = {isin: {"read": str(day), "asked": mics, "found": [], "kinds": sorted({x["gnr_cfi_code"][:2] for x in records if x["isin"] == isin and x.get("gnr_cfi_code")})} for isin in isins}, {}
        for x in sorted(records, key=lambda x: (not x.get("valid_to_date"), x["valid_from_date"]), reverse=True):
            its = newest.setdefault((x["isin"], x["mic"]), x)
            if (its is x) == bool(x.get("valid_to_date")):         # each has one record that is still valid, and the others say until when they were
                raise ValueError
            if "Cancelled" not in (its["status_label"], x["status_label"]):         # cancelled: reported by mistake, so it was never listed there
                # The times are in UTC. A listing that begins at midnight in Germany has 22:00 or 23:00 of the day before
                first, last = datetime.fromisoformat(x["mrkt_trdng_start_date"]) + timedelta(hours=2), x.get("mrkt_trdng_trmination_date")
                out[x["isin"]]["found"].append([x["mic"], str(first.date()), str(date.fromisoformat(last[:10])) if last else ""])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError(WRONG) from None
    return out


def on(register, isin, segments, day):
    """Those of `segments` that listed it on that day, each with True, or with False if its records contradict each other. None if the register wasn't asked, or too soon after that day."""
    seen = register.get(isin)
    if not segments or not seen or not {*segments} <= {*seen["asked"]} or str(day + WAIT) > seen["read"]:
        return None
    out = {}
    for mic in segments:
        newer = ""
        for _, first, last in (x for x in seen["found"] if x[0] == mic):
            if first <= str(day):           # the newest record that had begun by that day decides
                if not last or str(day) <= last:
                    out[mic] = not newer or "" < last < newer         # an older one only if it ended before every newer one began
                break
            newer = min(newer or first, first)
    return out
