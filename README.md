# bgtax

Prepares a draft of the Bulgarian annual personal tax return (ГДД, чл. 50 ЗДДФЛ) from your statements.

- It runs on your own computer. It uploads nothing and does not use AI.
- It only reads your documents. Results go to a separate folder, and existing files are never overwritten unless you ask.
- Every figure shows its source document, a short reason and a quote from the law.
- It never guesses. Anything it can't prove becomes a question. An unproven exemption counts as taxable, and the draft shows the total both ways.

**Status: early version.** Check the result against the official form before you file. This is not tax advice.

## As a web page

The same app also runs inside a browser, on a computer or a phone. You tick what you used, add your PDFs and download the year folder. Python runs in the page itself, so your files stay on the device, and the browser blocks the page from connecting to any other site. Pictures can't be read there.

```
python tools/build_page.py site        # needs npm
python -m http.server -d site          # any web host for plain files works
```

## Review screen

```
bgtax "path/to/statements" --out "path/to/results" --review
```

This opens the draft in your browser. You can settle each question with a note, confirm market segments and change the open points, and the tax is worked out again right away. Settling a question only records your note. It doesn't change any figure. Your answers are kept in `review.json` next to `profile.toml`. If a figure in a settled question changes, the question opens again. Only your own computer can open the page.

## Points the law leaves open

Some points, such as whether a sale is converted at the trade date or the settlement date, are not settled by the law. The draft lists each one with the choice it used, the alternative and the difference in tax. The defaults are the cautious reading. Set `policy = "alternative"` for the other common reading, or override one point under `[choices]`.

## What it reads

Interactive Brokers (Trade Confirmation Report and Activity Statement for the whole year, in English; the Activity Statement can be a PDF or a CSV, and the CSV can cover several accounts together), iuvo, Robocash (PDF or Word), Lendermarket, PeerBerry, Crowdestor, Bondora Go & Grow, Revolut Flexible Cash, Revolut Securities (own trades and the robo-advisor), Mintos, and Amundi employee plan subscriptions. Amundi pages saved as pictures are read on your computer with text recognition, if you install it with `pip install ".[pictures]"`. A picture that fails the checks on its amounts and quantities is refused. Other income can be entered by hand.

## Use

```
pip install .
bgtax "path/to/statements" --out "path/to/results"
```

This creates `<filing year>/` in the results folder with renamed copies of the statements, the draft, and four workbooks: dividends, sales, holdings and platform income. Their formulas show how each figure was calculated. If the computer has Chrome or Edge, the draft is also saved as a PDF to read on a phone. `--replace` writes the draft and the workbooks again, but never the statements.

Put a `profile.toml` next to the statements:

```toml
year = 2026
rates = "rates.csv"                  # optional, instead of the rates in the app: date,base,quote,units,rate
opening_purchases = "purchases.csv"  # symbol,acquired,quantity,cost,currency,source

compare = ["portfolio.xml"]          # optional, a Portfolio Performance file. Only a cross-check: no figure comes from it

[[documents]]
type = "ibkr-trades"                 # ibkr-activity, ibkr-csv, iuvo, mintos, bondora, robocash, lendermarket, peerberry, crowdestor, revolut-flexible-cash
file = "trades.pdf"

[[market_segments]]                  # the only segment of that market in ESMA's register for this ISIN
isin = "DE000TEST001"
venue = "IBIS"
segment = "XETA"

[[manual_income]]
platform = "Example"
code = 603
amount = "12.34"
currency = "EUR"
source = "where the figure comes from"

[isins]                              # when a statement doesn't print them
TST = "DE000TEST001"

[choices]                            # optional
rate_date = "trade"                  # trade or settled
lots = "average"                     # average or fifo

[employment]                         # from your employer's certificate
taxable = "0"
tax_withheld = "0"
```

## Exchange rates

The app comes with the European Central Bank's reference rates (`src/bgtax/data/rates.csv`). Since 2026 the BNB publishes the same ones. Until 2025 it published leva, worked out from them. A day after the last rate in the app stops with a message instead of a guess.

## Licence

[MIT](LICENSE): free to use, change and share, without any warranty.

## Work on it

```
pip install -e ".[dev]"
git config core.hooksPath .githooks   # blocks tax documents and personal data before each commit and push
pytest
python tools/check_private.py --history
python tools/check_quotes.py law.txt  # law.txt is a saved copy of the law
```

Use invented data only in code, tests, commit messages and issues. That means invented amounts, dates and securities, not real ones with the names changed. If you keep real statements on the same computer, let the hooks compare every commit with them:

```
git config bgtax.terms   "path/to/private-terms.txt"   # your name, address, employer, one per line
git config bgtax.records "path/to/your/statements"     # needs pip install -e ".[dev]"
python tools/check_private.py --text < issue.md        # the same check for an issue before you post it
```
