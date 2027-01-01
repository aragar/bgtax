# How to use bgtax

The short start is in the [README](../README.md). This page has every setting.

## Use

```
pip install .
bgtax "path/to/statements" --out "path/to/results"
```

This creates `<filing year>/` in the results folder with renamed copies of the statements, the draft, and four workbooks: dividends, sales, holdings and platform income. Their formulas show how each figure was calculated. If the computer has Chrome or Edge, the draft is also saved as a PDF to read on a phone. For 2025 and 2026 there is also [NAP's form with your figures in it](#fill-in-naps-form), and [your list of shares as a file for NAP's site](#the-list-of-shares). `--replace` writes the draft and the workbooks again, but never the statements. Without it, existing files are never overwritten.

Until the year is over in Bulgaria, the draft is preliminary: the folder, the files and the draft itself say so. Make it again in January, with statements up to 31 December.

Put a `profile.toml` next to the statements:

```toml
year = 2026
rates = "rates.csv"                  # optional, instead of the rates in the app: date,base,quote,units,rate
earlier = ["../2026"]                # optional, folders of earlier years, such as the one with the return that you filed in 2026. See "Shares bought in earlier years"
opening_purchases = "purchases.csv"  # optional, purchases that you type in: symbol,acquired,quantity,cost,currency,source,broker. For a bond also interest: what you paid with its price for the time since the last coupon

same_share = [["TST at Revolut", "DE000TEST001"]]       # optional, two names of one share, or different_shares. See "One ticker, two companies"
compare = ["portfolio.xml"]          # optional, a Portfolio Performance file. Only a cross-check: no figure comes from it

[[documents]]
type = "ibkr-trades"                 # ibkr-activity, ibkr-csv, iuvo, mintos, bondora, robocash, lendermarket, peerberry, crowdestor, debitum, revolut-flexible-cash, revolut-securities, revolut-excel, revolut-profit-loss, revolut-crypto, trading212, etoro, mintos-csv, amundi, certificate
file = "trades.pdf"

[[market_segments]]                  # only if you know where the share was sold. The review screen looks it up in ESMA's register, see "Sales on European markets"
isin = "DE000TEST001"
venue = "IBIS"
segment = "XETA"                     # a segment of another market is refused

[[sold_on]]                          # only if the statement doesn't show where you sold the share, and you know it. See "If the statement doesn't show the market"
isin = "DE000TEST001"
platform = "Trading 212"
market = "Xetra"                     # one of the names on the review screen, or "Outside a market"

[[manual_income]]
platform = "Example"
code = 603                           # interest. Or 606 for other income, and 601 for penalties
amount = "12.34"
currency = "EUR"
source = "where the figure comes from"
tax = "0.62"                         # optional, tax withheld abroad on interest (603). The amount is then the one before this tax
country = "IE"                       # and the code of the country that withheld it

[[payouts]]                          # units of an Amundi employee plan that were paid out, also in earlier years
date = 2026-06-10
units = "10"
amount = "650.00"                    # before any tax that was taken off
currency = "EUR"
payslip = false                      # true: your employer taxed the gain with your salary. The amount can then be left out
plan = "PLAN A 2021"                 # only if you had several plans and the app can't tell which one it was

[[tax_free]]                         # a sale that is tax-free for a reason that no statement shows. See "Sales that are tax-free for another reason"
sale = "TST"                         # the symbol or the ISIN. The mark covers all sales of this share on that day
day = 2026-06-10
why = "fund_buyback"                 # fund_buyback, tender_offer, rights, government_bond or inherited
proof = "letter of the fund"         # what proves it. Without it the draft keeps saying that a proof is missing

[isins]                              # when a statement doesn't print them
TST = "DE000TEST001"

[countries]                          # where a company is registered, if the draft asks or has a wrong one. The symbol or the ISIN, and two letters for the country
TST = "JP"

[foreign_tax]                        # on dividends that Revolut shows after foreign tax, if you don't have its profit and loss statement, or for which Trading 212 shows no tax. The symbol, as in the statement
TST = "10%"                          # a rate, the amount for each dividend such as "1.50 + 2.10 USD", or "0" if there was none. Check it when you copy this file for another year

[choices]                            # optional
rate_date = "trade"                  # trade, settled or bulgaria: the day as the statement prints it, the settlement date, or the day in Bulgaria at the time in the statement
lots = "average"                     # average or fifo
shares_left = "oldest"               # oldest or spread: the list of shares after a partial sale
same_day = "time"                    # time or date: if shares that you bought later on the day of a sale count in its average price
interest_credit = "full"             # full or treaty: how much foreign tax on interest is subtracted
own_health_credit = "abroad"         # abroad or share: which interest your own health contributions belong to, if tax was paid abroad on some of it
dividend_limit = "company"           # company or country: if foreign tax above the 5% of one company covers others from its country
used_option = "no_loss"              # no_loss, loss or price: the premium of an option that was used, see "Points the law leaves open"
short_sale_year = "sold"             # sold or closed: the year of a short sale that is open when the year ends

[employment]                         # only if the app can't read your employer's certificate, see "Salary"
taxable = "0"                        # the yearly base before reliefs
tax_withheld = "0"

[reliefs]                            # also those your employer already counted
amount = "0"                         # their sum, 0 if you use none
paid_without_cash = false            # true: 1% off the tax, see below

[own_health]                         # only if you pay your own health insurance, see "Your own health contributions"
sales_advance = "0"                  # on income from sales: paid in advance during the year
sales_final = "0"                    # and at the yearly settlement
income_advance = "0"                 # the same on interest and other income
income_final = "0"
```

## Two statements of one platform

Two files that show the same count once, and the draft says so. Two accounts both count: the app tells them apart by the account number in the statement. If there is none and the files show some of the same rows or only totals, the app counts both and asks.

Two different statements of one account and year are refused, because one of them is out of date or doesn't cover the whole year.

## A statement that ends early

Most statements that end before 31 December count only if you say so. The page asks with "Count it anyway". In the installed app, add `partial = true` to that document in `profile.toml`. The CSV of Interactive Brokers and the report of Mintos count without it. For Trading 212, the Excel files of Revolut and the CSV of Mintos the app can't tell when they end, so check that yourself.

The draft then takes the statement as far as it goes and names the missing days. It doesn't know what you bought or sold after that, so the list of shares isn't the one of 31 December. Once the year is over, the file with your purchases for the next year has the day in its name, such as `Покупки за 2027 до 2026-11-30.csv`. If the installed app reads it for the next year, it says that the file can be wrong. Statements of earlier years have to cover the whole year.

A missing file doesn't stop the draft. On the page, "Go on without it" settles the question. Nothing from that file is in the tax then.

## One ticker, two companies

Two companies can have the same ticker, at two brokers or one after the other. What you paid for one must not lower the tax on the other. So the app joins two shares only in these cases:

- They have the same ISIN.
- A statement shows the split or the exchange that turned one into the other.
- They have the same ticker at the same broker, and only one ISIN is known there, also from the list that the app saved last year.

Otherwise it keeps them apart and asks if they are the same share. Answer on the review screen, or with `same_share` and `different_shares` in `profile.toml`, by the names that the question shows. The app can ask again next year.

If a share changed both its ticker and its ISIN and no statement shows it, no question comes up, but a purchase is missing. Join the two under "Same share or not" on the review screen, where you can also undo an answer.

In your own list of purchases, the ticker is enough while only one share has it. If two have it, write the ISIN in the column `symbol` or `isin`, or a name such as `TST at Revolut` in the column `symbol`. The file `Покупки за <year>.csv` says in the column `platform` where each share was, because a statement can leave out the ISIN of a share that you have sold. If that column is missing or empty, the app can ask where it wouldn't have to.

If you had shares at several brokers, the oldest first means the oldest shares of the broker who sold them, for the list of shares left and for `lots = "fifo"`. Statements show where a share was bought. For a purchase that you type in, write it in the column `broker`: `Interactive Brokers`, `Revolut` or any other name. If it's missing and changes the tax, the app asks. If it only changes the list of shares left, the app takes the purchase as made where the sale was. The average price covers the shares at all brokers.

If Interactive Brokers sold all your shares and more in one sale, the rest is a short sale. The statement doesn't print how many shares you had there, so the app counts them and asks you to check the number. For this it needs the `broker` of older purchases with the average price too. The list that the app saves says in the column `now_at` how many shares were at each broker when the year ended, in the order in which you bought them. A `?` stands for an unknown broker: write its name there, in each line of that share. If your list doesn't have the column, or you changed the number of shares in a line, make that return again.

## Shares bought in earlier years

The tax on a sale depends on what you paid, also if that was years ago. If a purchase is missing, its cost counts as zero. The draft then says so next to the tax, with the number of shares and the years to look in. There are four ways to add older purchases:

- **The folder that the app made last year.** Name it under `earlier`. Its file `Покупки за <year>.csv` lists the shares you still owned, what you paid, and how much of that later sales may still deduct.
- **The statements of an earlier year**, if they are in a folder with their own `profile.toml`. Name that folder under `earlier`.
- **The return that you filed last year**, if you have nothing else. Name the PDF from NAP's site as an earlier document with `type = "return"`. See "The return that you filed last year".
- **Single statements:**

```toml
[[earlier_documents]]
year = 2025
type = "ibkr-trades"                 # also ibkr-csv, ibkr-activity (for splits), revolut-securities, revolut-excel, trading212, etoro and amundi
file = "2025/trades.pdf"
```

On the web page, add these files to the others. The page sees that a statement is from an earlier year, and shows it under "From earlier years". The list `Покупки за <year>.csv` goes there too.

Only purchases, sales and splits of shares are taken from the statements. Their income and their sales stay in the returns of their own years. Add every year since the purchase, because a sale in between lowers what is left. If you use your own `rates`, the days of these purchases have to be in it.

A purchase that two sources show counts once. If they disagree, the app asks. Type in a purchase as it was made, with the day of the trade: the sales in the earlier statements are taken off, and a later split is applied. If the number of shares fits only after the split, the app takes it like that and says so. A typed purchase that has to count next to one that a statement shows needs `yes` in a column named `separate`. A purchase from after the year of the return can stay in your list: the draft leaves it out and asks you to check its day.

A split covers your shares at every broker, also if only one statement shows it. Revolut prints only how many shares were added, so the app works out the ratio from the shares at the end of the statement. The app then asks you to check the number, or the ratio if it isn't a simple one such as 2 for 1. If files give another ratio for one split, the app uses the one that a file prints, as Interactive Brokers does, for all shares. If none prints it, the one closest to 1 counts, because a split looks bigger than it was in a file that lacks an older purchase. A bigger ratio counts if it is simpler and the difference is a part of a share that was paid in cash. The app says which one it uses and why, and you check it. If you have two accounts and bought or sold a share on the morning of the split in one of them, before it, the split still counts once. The app then counts that trade in new shares and says so. If a file has a trade on the day of the split but doesn't show the split, the app can't tell which of the two came first. It says what it took and asks you to check the price.

The app's folder of last year is complete for the time before it, so older lines that you typed in don't count next to it. Delete them. If you find an old purchase that was missing, add what was left of it to `Покупки за <year>.csv` in that folder. Leave `deductible` empty there. A mistake in an older line has to be corrected in that file too. If you make the return of that year again with `--replace`, the app writes the file anew without your changes.

### Shares from your employer

No statement shows what shares from your employer cost you for the tax. Type them in as purchases, with the day you got them, also the ones you got during the year of the return.

| How you got them | What to enter as the price |
|---|---|
| For free, and the tax was taken with your salary | What they were worth on the day you got them |
| You paid for them, also with a discount | What you paid |
| For free, and nobody took tax | Ask your employer first. It should tax them and show them in its certificate |

Shares that the plan kept back for the tax and that never reached your account don't count. Shares that were sold for you to pay the tax do count: they are a sale, and they belong in the purchases too.

The app can't read the files of plan sites such as E\*Trade, Morgan Stanley or Schwab. Work out a sale there yourself and add it to Appendix 5. If you moved the shares to a broker that the app reads, it finds the sales itself. What NAP says about such shares is in [the notes on the law](law/notes.md).

### The return that you filed last year

Its Appendix 8 lists the shares you owned, but only with the country, the number, a day and the price. So the app works out from this year's statements how many shares of each kind you had when the year began, and suggests which share each line is. You confirm it on the review screen, where all lines are in one form, or in `profile.toml`:

```toml
filed_lines = {"Акции 1" = "TST", "Акции 2" = "DE000TEST001", "Дялове 1" = "none"}     # the line as in the return, and the ticker, the ISIN or none
```

- The app uses no line before you confirm it. It picks a share for you only if the country and the number fit no other share. If each share has a line with its number, it doesn't look further. If the lines can be split over the shares in several ways, or the country is another one or unknown, it shows what fits and you choose.
- The day doesn't matter, because many people add several purchases into one line and write the day of the last one, or the last day of the year.
- If one line is about several shares, such as all of one country, it has only one price for all of them. Add the statements from when you bought them, and the app takes each purchase from there. Or type in what you paid for each.
- For each such country the app compares the number and the price in the return with your documents, and names the shares whose purchases are still missing. The price is the one of the purchases that the documents leave after earlier sales. It compares shares (Акции) and units of funds (Дялове) apart, and it notices a line that has what is from another country by its ISIN, such as a fund that owns shares of the line's country.
- The app takes the price in leva as what later sales may still deduct. If you had sold some of these shares before, the line can have more than that, and the same money would be deducted twice. So the app asks. In that case use the older statements.
- With `lots = "fifo"` each purchase needs its own price, so type in what a line adds together.
- Keep the documents of the purchases too. By law a price counts only if documents prove it (чл. 33, ал. 6, т. 3), otherwise it is zero.
- If you also add the folder of last year, or the list that the app saved in it, the draft takes the purchases from there and only compares the lines with them. A list from an earlier year than the return doesn't go with it: keep one of the two. If you add older statements or purchases too, and they show everything that you owned of a share, they count and its lines aren't needed. If something is missing in them, the lines count instead, but only if they add up to what you owned when the year began. The app never adds up both, because one line can have a purchase in it that is on file too.

## Payouts of an employee plan

Amundi's subscription reports show what you subscribed, not what was paid out. Its yearly account statement lists the units of each plan on 31 December. Add it next to the reports, also with `type = "amundi"`. The app then compares the two. If they agree, there is nothing to type in. If units are gone, it takes them off the list and asks only if your employer taxed the gain with your salary. If you answer Yes, you're done, unless you also bought units of that plan in the same year. Then it asks for the day too, because the average price of the others depends on it. If No, enter that payout under `[[payouts]]`, or on the page under "Employee plan payouts". With the statement of the year before under `earlier_documents`, or among your files on the page, the app knows in which year the units went.

Without a yearly statement, the units stay on the list of shares until you enter each payout, also one from a year before. The gain of such an older payout belongs in the return of its own year, so this draft leaves it out and says so. The draft then shows the units of each subscription and asks.

Each plan counts as a security of its own, because each has its own price per unit. So a payout is set against what the units of that plan cost. The app takes the name of the plan from the reports. If you type in a purchase, write the name after `AMUNDI`, such as `AMUNDI PLAN A 2021`. For a payout of units whose purchase you typed in as `AMUNDI` alone, `plan` is `AMUNDI` too.

A fund can also change the number of units without paying anything. The app can't see the difference, so check a small change before you count it as a payout.

If you got shares instead of money, the amount is what they were worth on that day. That is also what you paid for these shares, if you sell them later.

**Was it taxed with your salary?** Some employers get the money from the fund, pay it with your salary and tax the gain there. Look for it in your payslips. With `payslip = true`, or "Yes" on the page, the units leave the list of shares and nothing is taxed again. With `payslip = false` the payout is a sale. As long as you don't say it, the draft counts it as a sale, shows the tax both ways and asks.

For a payout that you got yourself: the fund takes back the units and pays for them, so it is a sale: code 508, less the purchase price, and since 2024 less 10% of the gain for costs. If tax was taken off abroad, enter the amount before it. The app gives no credit for that tax. The exemption for funds covers only those that are offered to the public, and an employee fund isn't. The points under `[choices]`, such as `lots`, apply to it like to any other sale. The file `Покупки за <year>.csv` then lists what is left.

## Sales that are tax-free for another reason

A few sales are tax-free by law, but no statement says so. Mark them on the review screen, on the page under "Tax-free for another reason", or under `[[tax_free]]` in `profile.toml`:

| `why` | What it is | What can prove it |
|---|---|---|
| `fund_buyback` | A fund that is offered to the public in the EU or the EEA took its own units back | The confirmation of the fund, and its prospectus |
| `tender_offer` | A sale in a tender offer in the EU or the EEA | The offer, and the confirmation of your broker |
| `rights` | Rights to buy new shares, sold on a regulated or growth market in the EU or the EEA | The confirmation of the sale, with its market |
| `government_bond` | A government bond, sold on a regulated market or a growth market in the EU or the EEA | The terms of the bond, and the confirmation of the sale with its market |
| `inherited` | You inherited all of what was sold | The certificate of heirs or the will |

- Write down what proves it. The app can't check that, so the mark is your decision. It also counts without a proof, but then the review screen, the draft, NAP's form with your figures and the workbook of your sales all say that one is missing. The first three also show the tax without the mark.
- A tax-free sale with a loss doesn't lower the tax on your other sales.
- If the statement contradicts a mark, for example because the fund units were sold on a market, the mark changes nothing and the draft says so.
- If you both inherited and bought a share, the draft leaves the purchases in your statements to your other sales and asks you to check that. You can prove which ones you sold if, for example, they were at different brokers. If another sale in the year already used purchases that you entered yourself, the app can't tell which of them are the inherited ones. Then the mark changes nothing, and you work out the sale by hand. In `profile.toml` you can also mark a sale of inherited shares from the statements of an earlier year. It doesn't change that year, only which purchases are left.

## Salary

Ask your employer for the certificate under чл. 45, ал. 1 (служебна бележка за облагаеми доходи), and add it as a document with `type = "certificate"`. The app reads a PDF or a Word file in NAP's form. The form asks for many sums, such as row 2 from the columns above it. If one of them isn't what the app works out from what it read, it doesn't use the file and says which.

- Several employers: add each certificate. If your main employer already lists another one in rows 1.2 or 1.3, that one counts once: by the number of the employer (ЕИК), or by the same sums if the app can't see the number. Then it also asks.
- Reliefs that your employers already counted come off too. A relief for a disability or for children is one amount for the year, so it counts once if your main employer has it. If you use others as well, enter the sum of all under "Tax reliefs".
- If the reliefs are above the salary, the form's sums can't show whether the app read them right. It then shows each one and asks.
- It doesn't read pictures, or income with the codes 102 and 103.
- An employer can also give a certificate of tax-free income (образец № 1а, „за необлагаеми доходи“). Nothing in it counts for the tax, so you don't need it here. If you add it, the app says so.

**By hand.** If the app can't read the certificate, enter the sum of all your employers. The certificate has two yearly bases, one before and one after reliefs. Take the one **before** reliefs, because the draft takes off the reliefs. In NAP's form for 2026 these are:

- `taxable`: row 6, "Годишна данъчна основа по чл. 49, ал. 1". It's empty if this wasn't your main employer on 31 December. Then take the income in column 5 less the contributions in columns 6 and 8.
- `tax_withheld`: row 20, "Общ размер на удържания данък", the last one.
- The certificate of your main employer can already have the others in rows 1.2 and 1.3. Don't count those twice.

## Tax reliefs

Children, a disability, voluntary insurance or donations, for example, make the sum that is taxed smaller. Enter the sum of all your reliefs as `amount` under `[reliefs]`, or on the web page under "Tax reliefs". If you enter nothing, the draft counts none and asks.

- [NAP's list](https://nra.bg/wps/portal/nra/taxes/godishen-danak-varhu-dohdite/danachni-oblekcheniya) says what each relief is, how much it takes off, and which papers you need. The app takes the sum as you enter it and doesn't check who may use it. In the form it comes from Appendix 10.
- Also count a relief that your employer already counted, if the app didn't read it from the certificate. Less tax was withheld then, so without it the draft would ask for the difference. The employer's certificate shows these reliefs, in the form for 2026 in rows 7 to 14.
- For the relief for paying without cash, all your income taxed with 10% must have come by bank, and what you paid without cash must be at least 80% of it. Set `paid_without_cash = true`, and the app takes 1% off the tax, up to 500 leva (255.65 euro). It isn't part of `amount`.
- You can use reliefs only if you have no overdue public debts on the day you file.

## Your own health contributions

If nobody else insures you, for example an employer, and you pay your own health insurance under чл. 40, ал. 5 of the health insurance act (ЗЗО), then the contributions that you owe on income from sales and interest come off that income (ЗДДФЛ чл. 34 and 36). Enter them under `[own_health]`, or on the web page under "Your own health insurance", in the four sums that the form asks for: Appendix 5, part II, rows 2 and 3, and Appendix 6, part II, rows 3 and 4. The app doesn't work out what you owe. If you also enter a salary, it asks if you really owed them, because an employer insures you.

If tax was withheld abroad from some of your interest, it's subtracted only up to the Bulgarian tax on that interest, and your contributions lower that tax. The law doesn't say which part of them belongs to it. The app starts with all of them, which is the cautious way. `own_health_credit = "share"` takes the same part off all your interest and other income. Fill in columns 5 to 7 of Appendix 9, part II, yourself.

## Review screen

```
bgtax "path/to/statements" --out "path/to/results" --review
```

This opens the draft in your browser. You can settle each question with a note, confirm market segments and change the open points, and the tax is worked out again right away. Settling a question only records your note. It doesn't change any figure. Your answers are kept in `review.json` next to `profile.toml`. If a figure in a settled question changes, the question opens again. Only your own computer can open the page.

## Sales on European markets

A sale is tax-free only on a regulated market or a growth market, and most exchanges also have segments that are neither. The statement shows the exchange, not the segment. ESMA, the EU's market supervisor, keeps a public register of where each share is listed, and since when.

On the review screen, "Markets to confirm" has one link to that register for all shares that wait. Open it, copy the whole page and paste it back. The app then looks up each sale by its own day, from 7 days after it, because a change on a market usually reaches the register a day or two later:

- All segments that listed the share that day are tax-free: the sale is tax-free. All are taxed: it's taxed, and there is nothing left to answer.
- Both kinds listed it, or none that the app knows: it stays taxed, with a question. If you know where it was sold, for example from your broker's confirmation, pick the segment under "Markets of your sales" or enter it under `market_segments`.

A few listings reach the register only weeks after they began, and the app can't see those before that.

The app doesn't open the register itself. The link holds the ISINs of these shares and today's date, so ESMA's site sees them when you click it, and nothing else about your return. If the site is slow and shows an error, open the link again. In Firefox, click Raw Data before you copy.

To pick a segment without the link, find the ISIN in the register (FIRDS) and compare all of the exchange's segments in it. Pick one only if all that list the share on the day of the sale are tax-free, or all are taxed. Your answer counts for every sale of the share on that market, so pick none if that changed between two sales.

### If the statement doesn't show the market

Some statements don't show where a share was sold, or only a code that names no market, such as EUDARK at Interactive Brokers. The draft then taxes these sales and asks. Brokers in the EU have to name the place in their confirmation of each sale, so look there, or ask your broker. Pick the market next to the share on the review screen, or enter it under `sold_on`. ESMA's register then decides, as for the other sales. It also shows if it is a share or a fund, where the statement doesn't say so.

If the place was the broker itself, or a trading facility that is no regulated or growth market, pick "Outside a market". The sale then stays taxed, without a question.

Your answer counts for every sale of the share at that platform whose market isn't shown. If they weren't all on the same market, leave it open.

## Fill in NAP's form

`Формуляр <year>.html` in the year folder shows the pages of the form that you need, one at a time, with NAP's own tables. Open it in a browser, on the computer where you fill in the return. It works without the app.

- Green figures are for you to type, and one click copies them. The others are sums, so you can compare them with what NAP's site shows.
- "Not ready" means that an open question can still change the figure. Answer it first, then save the draft again.
- "Still yours" is what the app doesn't know, such as the documents you attach.
- "Done" ticks a page off. The browser remembers that, but not the figures. If a figure on the page changes, it has to be done again. A page that isn't ready can't be ticked off.

### Funds that aren't companies

The law asks for „притежаваните акции и дялови участия в дружества“, and NAP says that units of a fund that isn't a company don't have to be listed. A statement doesn't say what a fund is, so the draft lists it. Its prospectus says it: a SICAV or a plc is a company, a French FCP or FCPE isn't. For an employee plan, look at the plan's documents.

To take such a fund off the list, use "Funds that aren't companies" under Details, on the page or on the review screen. It has the funds that a statement shows as one: an employee plan of Amundi, the types ETF and FUND at Interactive Brokers, and ETF or UCITS in the name at Revolut. Your tax stays the same. The purchases saved for next year keep its units. If you still have some then, take it off again.

### The country of a company

Appendix 8 asks for the country where a company is registered. Mostly an ISIN starts with it. But an ADR or a GDR is issued by a bank, and its ISIN has the country of that bank. So the American ISIN of an ADR says nothing about the company, and the draft asks. It knows one by its type or its name in the statement. It also asks if the statement names another country: as the one that took the tax on a dividend with an American ISIN at Interactive Brokers, or in Revolut's profit and loss statement. And it asks about an American ISIN if the company looks like one from elsewhere: a letter follows the US (`USN…`), the name has PLC, N.V. or A/S, no American tax was taken from its dividends, or Trading 212 shows a fee for an ADR or a dividend from a foreign corporation. That can be an American company after all. Then choose the USA.

Choose the country on the page or on the review screen, or write it under `[countries]` in `profile.toml`. The draft then says that you entered it. The link beside each company opens the [public register of companies](https://search.gleif.org), which finds it by its ISIN and shows the country. The link holds only the ISIN, and the app itself opens nothing. The annual report of the company says it too, in the USA on the first page of its Form 20-F. It can also change the tax: dividends of a Japanese or an Indonesian company are tax-free here.

If nothing in the statement shows any of this, the app can't know. So check the country of each foreign company that you bought in the USA, and enter the right one in "Countries you entered", under Details.

A company that is registered in Bulgaria isn't in Appendix 8 at all. It withholds the tax on its dividends itself.

### The list of shares

For the return for 2025, people filled in the list of shares (Appendix 8, Part I) on NAP's site from an Excel file. The year folder has one too: `Приложение 8 за НАП <year>.xlsx`, with the same rows as the guide. It isn't there while a question about your shares is open, or if the app knows that the list lacks some, for example because you went on without a statement. Fund units of Revolut Flexible Cash are never in it. Settle the question about them to get the file, then use it first and add them after it, because it could replace what is already there.

NAP doesn't describe this, and nobody has tried the app's file there yet, so it may not work. The layout is the one that people used for 2025, only with euro instead of leva for 2026. So if you use it, compare every row with the guide before you file: the number of rows, both sums, the country, and shares (Акции) or fund units (Дялове).

### Before you file

Nobody has tried any of this on NAP's site yet. If the site shows another figure, stop and compare. The web page has the same as its last step, and forgets what is done when you close it.

## As a web page

The same app also runs inside a browser, on a computer or a phone. You add your files, the app sees what each one is, and you download the year folder. Python runs in the page itself, so your files stay on the device, and the browser blocks the page from connecting to any other site (built as below). Pictures can't be read there. For most files it says where the platform keeps them, from the platform's own help pages (`GUIDES` in `web.py`). The page shows what it read from each file before the tax. If it can't read a file, "Report this file" makes a copy with invented names, numbers and dates. You read it, and the page copies it and opens a new report where you paste and send it.

```
python tools/build_page.py site        # needs npm
python -m http.server -d site          # any web host for plain files works
```

## Exchange rates

The app comes with the European Central Bank's reference rates (`src/bgtax/data/rates.csv`). Since 2026 the BNB publishes the same ones. Until 2025 it published leva, worked out from them. A row is empty when the BNB published nothing, mostly on Bulgarian holidays: the last rate before that day counts. For a day after the end of the table the app stops with a message instead of a guess.

If you use a file of your own (`rates` in `profile.toml`), it can leave out the days when nothing was published. If it has no rate for a day on which the BNB published one, the app stops and names the day. It also stops where it can't know that: for a weekday before 2015 or after the end of its own table, and for a currency that isn't in it. Add a row for that day then, with the rate of the day before if nothing was published.

## Points the law leaves open

Some points, such as whether a sale is converted at the trade date or the settlement date, are not settled by the law. The draft lists each one with the choice it used, the alternative and the difference in tax. A trade that was settled in the next year always counts on its own day, for the year and for the exchange rate. The draft asks about such a sale and about a purchase that closed a short position, and with the settlement date also about a purchase that you still own at the end of the year. Statements print their times in UTC or in the time of New York, so a trade or a payment late in the evening can be on the next day in Bulgaria. With `rate_date = "bulgaria"` that day decides the exchange rate. If it is already in the next year, the draft counts it on the printed day and asks. A tax exemption that isn't proven counts as taxable, and the draft shows the total both ways. The defaults are the cautious reading, with three exceptions: foreign tax on interest, interest that was added but not withdrawn, and gains from sold loans, where the sources support code 508 better than 606. For shares bought later on the day of a sale neither reading is always the cautious one. Set `policy = "alternative"` for the other reading of every point, or override one point under `[choices]`.

**Shares bought later on the day of a sale.** The average price covers the shares that you own „към датата на продажбата“, on the date of the sale. The law doesn't say if a purchase later that day belongs to them. The app starts with the time: a share that you bought after the sale doesn't count. `same_day = "date"` counts everything that you bought that day. Neither way always costs more: it depends on whether the later price was higher or lower, and the draft shows the difference. What a sale doesn't deduct stays for the next one, so use the same way every year, or part of a price can count twice. If your documents don't show which came first, for example at two brokers or for a purchase that you typed in, the draft counts the purchase first and asks.

**Short sales and options.** Two points, each with its own choice.

- *A short sale, or an option that you wrote, that is still open on 31 December.* The app counts it in the year in which you sold, with a purchase price of zero. `short_sale_year = "closed"` counts it in the year in which you close it. Then add this year's statements to your next return as earlier documents, because the sale is only in them. Use the same way every year, or a sale counts twice or not at all. The draft asks about each one.
- *An option that was used,* by you or by the other side. What you paid for it isn't deducted, and what you got for it is a gain. `used_option = "loss"` deducts it as a loss of its own. `used_option = "price"` makes it a part of the price of the shares that you bought or sold with it. For that the app needs the trade in the shares, which Interactive Brokers prints on the same day at the price of the option. If it isn't there, the draft asks. Use the same way every year here too: the list that the app saves for next year says what your shares cost with the premium or without it.

**Foreign tax on interest.** What another country withheld from your interest is subtracted from the Bulgarian tax on it. For income that you type in, enter the amount before this tax, the tax and the country: on the web page under "Other income", or under `[[manual_income]]` in `profile.toml`. A tax treaty limits what that country may take, often to 5% or 10%. If it took more, the app starts with the full credit: all of it counts, up to the Bulgarian tax. That is not the advisable way, because NAP can refuse the part above the treaty rate. The draft says so next to the tax, with a link to NAP's letter and the tax under the other reading. Switch with `interest_credit = "treaty"`, or on the review screen. `policy = "cautious"` uses the cautious reading for every point, these two included.

**Foreign tax on dividends.** It is subtracted up to the Bulgarian 5%. If one company's country took more and another company from there took less than 5%, such as an Irish company and an Irish fund, the law can be read in two ways. The app starts with a limit for each company, like the rows of the form. The words of the law and of the tax treaties point to one limit for the country, so the draft also shows the tax with that reading. It doesn't use it for American shares, because an American ISIN can also belong to a foreign company. Switch with `dividend_limit = "country"`, or on the review screen.

**Interest added but not withdrawn.** Bondora adds interest to Go & Grow every day, and you withdraw it later. The app starts with what was paid out: the column “Profit realized” in Bondora's report. The draft lists what was only added under “Left out of the draft”, and it's taxed in the year when it's paid out. NAP said about bank accounts that interest isn't taxed before it's paid. It hasn't said this about a platform where you can withdraw it any day, so the cautious way is to count it when it's added: `accrued_interest = "include"`, or switch on the review screen. Then what was paid out isn't counted again. Use the same way every year. Otherwise a part is taxed twice or left out.

**Revolut Flexible Cash.** Your money is in shares of a fund, so what it pays fits the law's words for a dividend, taxed with 5%. Revolut calls it interest, which would be 10%, and NAP hasn't confirmed either. The app starts with a dividend and shows how much more tax it would be as interest. Appendix 8 asks for the name of the fund, and the statement doesn't show it, so you write it there yourself. Switch with `fund_income = "603"`, or on the review screen.

**Interest on Notes.** Interest on bonds from the EU is tax-free. The law doesn't say if a Note of Mintos is such a bond. The app starts with taxing it as interest, and shows how much less tax it would be otherwise. Switch with `note_interest = "exempt"`, or on the review screen.

**Bonds.** The app reads them only from Interactive Brokers, and their coupons also from Revolut's Excel file or CSV. It counts a sale as taxed, because a statement doesn't say if a government issued the bond. If one did, and you sold it on a regulated market or a growth market in the EU or the EEA, you can mark the sale. The law doesn't say if that also covers the bonds of other governments than the Bulgarian one. Treasury Bills count as bonds too. They have no coupons, so what you get above their price at the end is the interest. Tax that the statement shows for a coupon is subtracted like other foreign tax on interest, and if it isn't clear to which coupon it belongs, the app asks. Bonds are not in the list of what you own. Three points are your choice, in `profile.toml` or on the review screen:

- `bond_interest`: interest on a bond is tax-free if it was issued under the law of a country in the EU or the EEA. The app starts with taxing all of it. With `"exempt"` it leaves out the bonds whose ISIN starts with the letters of such a country. Check the law in the terms of each one first.
- `bond_accrued`: when you buy or sell a bond between two coupons, the price comes with the interest since the last one. The app starts with taxing what you got as interest, and doesn't deduct what you paid. With `"price"` both are a part of the price. The file `Покупки за <year>.csv` has what you paid in columns of their own: `interest`, in the currency of `cost`, and how much of it later sales may still deduct, `deductible_interest`, in `deductible_currency`. So the next return can choose again. A line of your own purchases can have `interest` too.
- `bond_repaid`: the app starts with counting what a bond brings at its end above its price as interest, worked out in the currency of the bond, and doesn't deduct a loss. With `"sale"` it counts as a sale.

**Crypto.** A sale is taxed together with the sales of shares, so a loss on one lowers a gain on the other. In Appendix 5 it has a row of its own, with code 5082. No market makes it tax-free, fees aren't deducted, and coins that you still own aren't listed in the return. Trading as your main business is taxed in another way, which the app doesn't do. Three points are your choice, in `profile.toml` or on the review screen:

- `staking`: coins that you get for staking are income on that day, at their market price. The app starts with other income, 606. With `"603"` they are interest. The tax is the same.
- `free_coins`: coins for nothing, such as those for a lesson, count as other income too, 606. With `"sale"` they are taxed only when you sell them, and all that you get for them is then a gain.
- `reward_price`: when you sell coins that were a reward, the app starts with a purchase price of zero, so their value is taxed twice. With `"value"` the value that was taxed is their price. Use the same way every year.

**Loans you gave.** Above certain sums, the return has a list for them, Appendix 11. NAP counts money on lending platforms as a loan, but not a claim that you bought from a lender. The app doesn't fill in that list. If you have a statement of such a platform, it tells you the sums and asks you to check.

**Gains from sold loans.** The app starts with code 508, a sale of a financial asset: losses count, and since 2024 10% comes off for costs. Under 606, other income, the gains are taxed in full. Platforms print only the gains and losses, but the form asks for the total sale price and purchase price of the loans, so the draft tells you to take those from the platform's list of transactions. Switch with `p2p_gains = "606"`.

## What it reads

Interactive Brokers (Trade Confirmation Report and Activity Statement for the whole year, in English), iuvo, Robocash (PDF or Word), Lendermarket, PeerBerry, Crowdestor, Debitum, Bondora Go & Grow, Revolut Flexible Cash, Revolut Securities (own trades and the robo-advisor), Revolut's crypto, Trading 212, eToro, Mintos, and Amundi employee plans (the subscription reports and the yearly account statement, in English). Amundi pages saved as pictures are read on your computer with text recognition, if you install it with `pip install ".[pictures]"`. A picture that fails the checks on its amounts and quantities is refused. The return that you filed last year is read for its list of shares, as the PDF from NAP's site. An employer's certificate (служебна бележка) is read for your salary, as a PDF or a Word file. Other income can be entered by hand.

The Activity Statement of Interactive Brokers can be a CSV instead of a PDF (`ibkr-csv`), also one for several accounts together. It has the trades too, but not the market of each sale. If you sold shares on a market in the EU, add the Trade Confirmation Report for the same accounts and days. The app checks that both show the same trades, and counts them once. A CSV that you opened and saved in Excel can't be read. Download it again.

Debitum's account statement is a PDF with yearly totals (`debitum`). Open My Balance, All Transactions, select Tax, choose 1 January to 31 December and PDF, and press Download selected statement ([Debitum's article](https://debitum.investments/blog/debitum-taxes-explained-10-common-questions-investors-ask/)). The app counts the interest and the penalties that were paid, not what was only added, and the tax that Debitum withheld. If there were both, the statement doesn't say how much tax was taken from each, so the draft divides it by their size. Other increases go under code 606, other decreases aren't deducted, and the app asks about both. It refuses a statement whose parts don't add up to the balance. The app knows this file only from public descriptions, and nobody has tried a real one yet.

Mintos makes its yearly tax report only in spring, [usually from March](https://help.mintos.com/hc/en-us/articles/43210112798225-When-will-my-2025-tax-report-be-available). Until then the app can read the account statement as a CSV (`mintos-csv`): click the profile icon, choose Statement ([Mintos's help](https://help.mintos.com/hc/en-us/articles/33872886368401-How-can-I-access-my-account-statement)), set the site to English and choose 1 January to 31 December, with all kinds of payments. The app counts interest on Notes and on claims, late fees and bonuses, the tax that was withheld, and gains and losses from loans that you sold. Fees aren't deducted. A kind of payment that the app doesn't know stops the reading, and so do payments that don't add up to the balance. The app knows this file only from public descriptions, and nobody has tried a real one yet. So add the tax report too, once it's there. The draft then counts only the report, and says if the two don't agree.

Revolut's account statement shows dividends after foreign tax. That tax is in its profit and loss statement, so add this one too, as a CSV (`revolut-profit-loss`). Both are in the Revolut app under Invest, More, Documents, Stocks ([Revolut's help](https://help.revolut.com/help/wealth/stocks/getting-started-with-trading/managing-your-trading-account/trading-statements/accessing-my-trading-statements-and-reports/)). The dividends still come from the account statement, and only their tax from the other file. If that file is in another currency than the dividend, the app uses only the share of the tax in the full amount, and compares what was left at the exchange rate of that day. If the two files don't show the same dividend, or this one shows no tax, the app asks, and you enter the tax by hand. The app knows this file only from public examples, and nobody has tried a real one yet. So compare one tax with the details of the dividend in the Revolut app.

Revolut gives the account statement as an Excel file too, and the same table can be a CSV (`revolut-excel`). The PDF is better, because the other one has no ISINs, no list of the shares that you own, and only one amount for each trade with Revolut's costs in it. The app takes these costs out if the total differs from shares x price by more than the price can be rounded. A smaller amount stays in the price. If you only have this file, download it for all time: it shows how many shares a split added, but not how many you had, so the app counts them from your first purchase and asks you to check. Coupons of bonds count as interest. Purchases and sales of bonds, mergers, spin-offs and money that a company gave back are not in the draft. Each such row becomes a question. If you add both files of an account, the app compares them and uses the PDF. The app knows this file only from public descriptions, and nobody has tried a real one yet, so it asks you to compare a few figures.

Revolut has an account statement for crypto as an Excel file (`revolut-crypto`). Set the Revolut app to English, open Crypto, More, Documents, and choose Account statement, Excel and all time ([Revolut's help](https://help.revolut.com/en-BG/help/profile-and-plan/managing-my-account/cryptocurrency-statement/)). Trades on Revolut X are in the same file, by public descriptions. Use the file for all time every year, because the price of a sale depends on every purchase before it, and the list that the app saves has no coins. The app counts purchases, sales, and rewards for staking and lessons. It asks about what the file doesn't show: what coins had cost that came from somewhere else, where the coins went that you sent away, what a reward without a price was worth, and in which year a sale around New Year belongs. Enter a purchase from elsewhere like one of a share, with the symbol of the coin and `(crypto)` after it, such as `ABC (crypto)`. A kind of row that the descriptions don't have stops the reading. The app works this out from 2025 on. It knows the file only from public descriptions, and nobody has tried a real one yet, so it asks you to compare a few figures.

Trading 212 gives its history as a CSV (`trading212`): in its app, open the menu, then History, and the export button ([Trading 212's help](https://helpcentre.trading212.com/hc/en-us/articles/360016898917-Can-I-export-the-trading-data-from-my-account)). Choose 1 January to 31 December and all kinds of data. The app counts the price of the shares without fees, dividends before their foreign tax, and interest. Its days are in UTC. The file doesn't show on which market a share was sold, so the app asks if that could make a sale tax-free. It doesn't ask about American shares sold in dollars. The same goes for Revolut's account statement and for the CSV of Interactive Brokers. It has no list of the shares that you own either, so the draft's list for Appendix 8, part I leaves them out. Compare them with the confirmation of holdings that Trading 212 has under Documents. The app knows this file only from public descriptions, and nobody has tried a real one yet, so it asks you to compare a few figures. A row that these descriptions name but don't explain, such as a spin-off, becomes a question. One that they don't have stops the reading. The history of a CFD account can't be read. The file has no account number. So if two files have a row in common, with the same second, shares and amount, the app takes them for one account. If they don't show the same, it asks you to keep only one. It does that too if two accounts of yours have such a row, for example a split of the same number of shares. The app can't use both then.

eToro gives its account statement as an Excel file with several sheets (`etoro`). By public descriptions it is under Portfolio, History, the settings icon, Account Statement. Set eToro to English first, and choose the time from the day you opened the account to 31 December. If the file starts later, it shows what you paid for the shares that you sold since then, but not for the others, and these can change the average price. Then add your older files too. A purchase that one file shows whole and another only in part counts once. The app reads purchases, sales, dividends with their foreign tax, and interest, all in US dollars at the official exchange rate. It doesn't use eToro's own amounts in euro. Each sale is in two sheets, and the app refuses the file if they don't agree. CFDs, crypto, and every short or leveraged position are not shares: the draft leaves them out, names them and says where they go in the form. So it does with staking, adjustments and spin-offs. The file shows no market and no list of the shares that you own. For a split, a sale after it shows if the file writes the older purchases in old or in new shares. If there is no such sale, the draft takes them as old ones and asks you to compare. The app knows this file only from public descriptions, and nobody has tried a real one yet, so it asks you to compare a few figures. A kind of row or a column that these descriptions don't have stops the reading. An account in another currency than US dollars can't be read.
