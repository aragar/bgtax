"""Which statement a file is, from the words on its first page."""
import re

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
    "crowdestor": r"received the following income in the period from[\s\S]*CROWDESTOR platform",
    "revolut-flexible-cash": r"Flexible Cash Funds Statement",
    "revolut-securities": r"Account Statement[\s\S]*(?:Portfolio breakdown|Revolut Securities)",
    "amundi": r"SUBSCRIPTION[\s\S]*Reference number of this transaction",
}


def other(text):
    """The title of a CSV from Interactive Brokers that the app can't use, or nothing."""
    found = None if kind(text) else re.search(r"^\ufeff?Statement,Header,Field Name[\s\S]*?\nStatement,Data,Title,\"?([^\",\r\n]+)", text)
    return found[1] if found else ""


def kind(text):
    """The type, or None when no type fits or more than one does."""
    found = [k for k, sign in SIGNS.items() if re.search(sign, text)]
    return found[0] if len(found) == 1 else None
