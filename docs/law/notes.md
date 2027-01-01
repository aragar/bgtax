# Notes by subject

Each note ends with what it means for the app. "Open" means the law does not settle it.

## Sales of shares and funds

**Tax-free sales.** ЗДДФЛ § 1, т. 11 lists what counts for the exemption in чл. 13, ал. 1, т. 3:

- fund units, shares, rights and government securities, „извършени на регулиран пазар и/или на пазар за растеж“;
- units bought back by the fund itself, „сключени при условията и по реда на обратно изкупуване от колективни инвестиционни схеми, допуснати за публично предлагане“ in Bulgaria, the EU or the EEA. No market is needed;
- shares sold in a tender offer under Bulgarian law or a similar one in the EU or the EEA.

**Which markets.** ЗДДФЛ § 1, т. 65 and 66 point to ЗКПО § 1, т. 70 and 70а, and those to ЗПФИ чл. 152 and 122. A foreign market counts when it is licensed as such under Directive 2014/65/ЕС: „която е лицензирана и функционира като пазар за растеж в съответствие с изискванията на Директива 2014/65/ЕС“. The Directive also applies in the EEA. So the test is the licence, not the EU. [ESMA's register of trading venues](https://registers.esma.europa.eu/publication/searchRegister?core=esma_registers_upreg) shows it: a growth market is a multilateral trading facility with "SME Growth Market: Yes". On 2026-12-30 it had 32, also in Norway and Iceland, each with the day it was authorised. For XCAN in Bucharest it says No, with the comment that it was authorised as one on 2026-08-26, so the app leaves it out. UK markets have not counted since 2021 ([NAP № 20-28-1](https://bganaliz.com/nap/prilaganeto-na-zakona-za-danak-varhu-dohodite-na-fizicheskite-licza-zddfl-211/)). Growth markets counted until 2025 through § 80 of a transitional rule, and since 2026 directly. That rule names only ЗПФИ чл. 122, ал. 1, which says what such a market is, not where. ЗКПО т. 70а, with the markets abroad, is in force only since 2026. So for the years before, markets abroad count by the same NAP letter, from 2021: „съответно на пазар за растеж в страната или в държава – членка на ЕС, или в друга държава – страна по Споразумението за ЕИП“.

*App:* a sale on a growth market is tax-free from the day in the register, once the segment is known. That works for the markets in `venues.csv`. IBKR sells shares of Scale under the market IBIS, for example, and those of Euronext Growth Paris under SBF. Growth markets that aren't in `venues.csv`, such as Spotlight and those of Iceland, Athens, Zagreb and Sofia, are only in `mics.csv`.

**Which segments.** The codes of the markets are those in IBKR's own search for securities and on its page of [order types by exchange](https://www.interactivebrokers.co.uk/en/trading/order-type-exchanges.php?ot=lmt). IBKR says that the report prints [the exchange on which the trade was executed](https://www.ibkrguides.com/reportingreference/reportguide/tradestradeconfirm.htm). Each has the segments of its operator on which ESMA's register of instruments listed a share or a fund unit at any time since 2023, looked up on 2026-12-30. That is why XVAL in Valencia and XECO in Amsterdam aren't there: XVAL had none since 2022, and XECO is for commodity derivatives, by the [ISO list of market codes](https://www.iso20022.org/market-identifier-codes). XAMC and XPMC are for trading in other currencies.

**From when to when.** The register of instruments has a record for each share and segment: „Segment MIC for the trading venue or systematic internaliser, where available, otherwise operating MIC“ (Regulation 2017/585, table 3, field 6). Field 11 is the day of admission or of the first trade. Field 12 is the day „when the financial instrument ceases to be traded“, where there is one. If a record changes, the old version stays with the days on which it was the latest one, and a record that was reported by mistake is called cancelled (ESMA's specification, table 7). The times are in UTC, so a listing that begins at midnight in Germany shows 22:00 or 23:00 of the day before.

**How soon.** Trading venues send their data „by 21.00 CET on each day they are open for trading“, or a day later if a share is admitted after 18:00 (Regulation 2017/585, art. 2). For 13 large shares and funds, looked up on 2026-12-31, most changes of the last years were in the register within two days. Some came later: of those that began since 2022 a few took two to six weeks, and some are only in there since much later.

*App:* you open a link to this register and paste what it shows. A sale counts as made on the segments whose newest record that had begun by that day had not ended yet. If all of them are tax-free, or all are taxed, that settles it. Otherwise the sale stays taxed, with a question. The answer counts for sales at least 7 days before the link was made, a margin that the app chose. A segment that reaches the register later than that is missed. If the newest record began after the sale and an older one, with an earlier first day, hadn't ended by then, the two contradict each other, and that segment can't settle the sale.

- **Milan.** 47 of its 206 shares that day are also listed on MTAH, the evening market, which isn't regulated. It trades from 18:00 to 20:30, by its rules of [2023](https://www.borsaitaliana.it/borsaitaliana/regolamenti/trading-after-hours-market/regolamentotah-6112023.pdf), [2025](https://www.borsaitaliana.it/borsaitaliana/regolamenti/trading-after-hours-market/tahrules-03062025.en.pdf) and [2026](https://www.borsaitaliana.it/borsaitaliana/regolamenti/trading-after-hours-market/tahrules-20261019.en.pdf), so it can't be the segment of an earlier sale. IBKR's statements print the time in New York ("Trade execution times are displayed in Eastern Time.", in [its own sample](https://www.interactivebrokers.co.uk/images/common/Statements/sampletradeconfirm_ind.html)), which is six hours behind Milan, or five for a few weeks a year. An answer counts for every sale of the share on that market, so one evening sale is enough to leave it open.
- **First North** in Sweden, Finland and Denmark. The growth market is tax-free, but almost all of its shares are also listed on two facilities for hidden orders and auctions (such as DNSE and MNSE) that the register doesn't call growth markets. The statement doesn't say which one it was, so the sale stays taxed.
- **Tradegate** has a regulated market (XGRM) and an open one (XGAT), both by ESMA's register. IBKR's page and other lists give it different codes, so the app doesn't take it from a statement. You can name it yourself.
- **Not in the table:** London and Zurich, which are outside the EU and the EEA, and the trading facilities of Cboe, Turquoise and Aquis. Sales there are taxed, with a question unless they were in US dollars.

**If the statement shows no market.** An investment firm in the EU confirms each order, no later than the first business day after it, and the confirmation has "the venue identification" among the details that it includes where they apply ([Regulation 2017/565](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:02017R0565-20220802), art. 59, paragraphs 1 and 4 (f)). That place can also be a firm that trades with its clients itself (a systematic internaliser), which isn't a market.

*App:* it asks where the sale was made, and counts it as taxed until you say so. With the market that you name, ESMA's register decides about the segment, as above. If the statement doesn't say what the security is either, the register's code for it does (field 3, a code by ISO 10962): common and preferred shares (ES, EP), and standard funds and ETFs (CI, CE). Another code, such as EY for a structured product, leaves the sale taxed, with a question.

**Employee funds.** A payout from an employee share plan is a buy-back by the fund. In France such a plan uses a fund for employees (FCPE). The [model rules of the French regulator AMF](https://www.amf-france.org/sites/institutionnel/files/private/2026-07/11._doc-2011-21_annexe_xi_reglement-type_maj_indices_reference_bmr_23_juillet_2026_mu_0.pdf) are clear about who can join: « Ne peuvent adhérer au présent FCPE que les salariés » of the company or its group. The holder hands the units back to the fund, which pays in money or in kind (article 15). So the fund is not „допуснати за публично предлагане“, and a Bulgarian scheme is defined the same way, by money „набрани чрез публично предлагане“ (ЗДКИСДПКИ чл. 4, ал. 1). The exemption doesn't apply, and the gain is taxed under чл. 33, ал. 3.

**Paid with the salary.** An employer can also get the money from the fund and pay it with the salary. Income from employment is „трудовото възнаграждение и всички други плащания в пари и/или в натура от работодателя или за сметка на работодателя“ (чл. 24, ал. 1), and the employer takes the tax on it. NAP reads that broadly: public summaries of its rulings put [free shares of a foreign parent company](https://kik-info.com/stanovishta-na-nap/f457aa9d7e1b8944616279192b299503) and [a discount on such shares](https://kik-info.com/stanovishta-na-nap/fdff913e4e8796c471c1239af8c04bc4) under чл. 24, and a later sale of the shares under the general rules. The full texts are for subscribers. We found none about a payout of an employee fund that comes with the salary. So what the payslip shows decides, and the same gain isn't taxed a second time.

*App:* it asks if a payout that you enter was taxed with your salary. If it was, only the units leave the list. If it wasn't, or as long as you don't say it, it is a taxable sale. Shares received instead of money count as well, чл. 33, ал. 5: „включително възнаграждение, различно от пари“. If you can prove which units were paid out, their own price counts and not the average one (чл. 33, ал. 4), choice `lots`.

**Shares from an employer.** Shares that an employer gives count as salary in kind. They are valued „към датата на придобиването им по пазарна цена“ (чл. 10, ал. 4), and that date is the day they are received (чл. 11, ал. 1, т. 3). A [NAP letter on question 20-21-4 of 22 January 2021](https://bganaliz.com/nap/prilagane-na-normite-na-zakona-za-danaczite-varhu-dohodite-na-fizicheskite-licza-zddfl-4/) says what follows:

- The employer should tax them and show them in its certificate, so they aren't declared a second time.
- Their purchase price „ще бъде пазарната им цена към датата, на която са получени“. For shares that were bought, it is the price in the document about the purchase.
- Some of the shares were sold by the broker to pay the tax. That is a sale like any other: Appendix 5, if it's taxable, less that same value.
- The others go in the list of shares, Appendix 8.

Two points are open:

- **Shares bought at a discount.** The discount is salary too, see "Paid with the salary" above. We found no text that adds it to the purchase price. *App:* its user types in the price, and the manual says to enter what was paid. That gives the higher tax.
- **Shares that nobody taxed.** The letter only says that the employer should have done it. [TaxMonkey](https://www.taxmonkey.bg/akcii-rabotodatel/) counts a price of zero for them, and names no source. Чл. 33, ал. 6, т. 3 has zero for property without a documented price and for gifts. *App:* the manual says to ask the employer first.

**Several plans.** The average price in чл. 33, ал. 4 is for „финансови активи от един вид, издадени от едно лице“. A yearly statement can show each year of a plan with another price per unit on the same day. Such units stand for different assets, so they aren't of one kind, whether the plans are separate funds or parts of one. That is our reading. We found no text about employee funds.

*App:* each plan that the reports name is a security of its own.

**What is not on the list.** Options, bonds of companies and certificates are not in § 1, т. 11. "Rights" means only rights to subscribe for new shares. „Пазар за растеж на МСП“ is a special kind of trading venue, so an ordinary multilateral trading facility does not count.

**Inherited property.** Its sale is tax-free, чл. 13, ал. 1, т. 26: „имущество, придобито по наследство и завет“.

In a public summary, NAP confirms it for [inherited shares](https://kik-info.com/stanovishta-na-nap/52832b39b5839bc4da055578f17d141a): „доходът от продажба на наследени акции е необлагаем“. Shares received as a gift are different: they are taxed with a purchase price of zero, unless the sale was on a regulated market.

If you have both inherited and bought shares of one kind, чл. 33, ал. 4 takes the average price only if „не може да бъде доказано коя част се продава“. So it matters what you can prove.

**Marked sales.** No statement shows that a fund took back its own units, that a sale was a tender offer, or that shares were inherited. NAP has said that a [tender offer](https://kik-info.com/stanovishta-na-nap/7a501fa028cb15af6581f9a322a9d90b) is tax-free only if it is on the list in § 1, т. 11, and taxed with code 508 otherwise. For the units of a foreign fund that were bought back, a [summary](https://kik-info.com/stanovishta-na-nap/721a13a9a9772fbeacc84c16ce287635) speaks only of a sale on a regulated market, although letter „б“ needs none. The full texts are for subscribers.

*App:* you mark such a sale and write down what proves it. The app can't check the proof. Without one the sale is tax-free too, because you decided so, and the draft keeps saying that a proof is missing and what the tax would be without the mark. It refuses a mark that doesn't fit the statement or your other answers, and says why. For example, a sale on a market that the app knows can't be a buy-back by the fund, and a security that the statement calls a share can't be a right.

**Government bonds.** „Държавни ценни книжа“ in § 1, т. 11 doesn't say of which country. We found no NAP text about those of another one. *Open.*

*App:* it reads sales of bonds only from Interactive Brokers, and counts their sale as taxed. If it was a government bond and you sold it on such a market, you can mark the sale. For a bond whose ISIN doesn't start with BG the draft then says that this is open.

**Bonds that are sold or paid back.** The sale of a company's bond is taxed under чл. 33, ал. 3, code 508. Two points are *open*:

- *The interest that comes with the price.* Between two coupons the buyer also pays the interest since the last one. The law doesn't name it. [FinOro](https://finoro.bg/help/obligacii-danaci) says that counting it in both prices can be defended, and that what you got can also be interest. NAP [letter № 20-28-1 of 2021](https://bganaliz.com/nap/prilaganeto-na-zakona-za-danak-varhu-dohodite-na-fizicheskite-licza-zddfl-211/), about shares and funds, says of the purchase price: „в нея не се включват лихви, комисионни и други разходи“. It doesn't say which interest, and it doesn't mention bonds.
- *The end of the bond.* The issuer pays it back, and nobody buys it. § 1, т. 7 calls „доходите (премиите) от бонове и облигации“ interest. A public summary of a [NAP answer](https://kik-info.com/stanovishta-na-nap/5c0c5414bbbf03f0b69daf0abefe362c) about Bulgarian bonds that were bought below their value and kept to the end puts the difference together with interest, tax-free under чл. 13, ал. 1, т. 9. FinOro reads it the same way for other bonds, with code 603. Treasury Bills are „бонове“ and have no coupon, so the words fit them even better than bonds: all that they bring at their end is this difference. We found nothing about a loss. The draft works out the difference in the currency of the bond, so a change of the exchange rate isn't interest.

*App:* choices `bond_accrued` and `bond_repaid`. Both start with interest: what you paid with the price, and a loss at the end, aren't deducted.

**Which shares were sold**, чл. 33, ал. 4. The price of the shares that were really sold comes first. The average price is for when „не може да бъде доказано коя част се продава“. It covers all shares of a kind, at every broker: „държаните към датата на продажбата финансови активи от същия вид и издател“. No text was found that says how to prove which shares were sold. That a broker's own order is enough is an inference.

Which purchases are then left for Appendix 8, part I, neither the law nor the instructions say. They ask for „датата на придобиване на съответните акции или дялове“ and don't mention partial sales.

*App:* choice `lots` for the price and `shares_left` for the list. The list starts with the oldest sold first, because that is [what Interactive Brokers does](https://www.interactivebrokers.ie/support/faq/content/default-method-assigning-tax-lots-28230709) unless its customer chose otherwise. This year's tax is the same either way. With the oldest first, a sale takes the shares of the broker who sold them. A list saved with the average price gets each purchase's own price back, but never more in total than was left to deduct.

**Funds that aren't companies.** The list is for „притежаваните акции и дялови участия в дружества“ (чл. 50, ал. 1, т. 4). NAP takes that by the word. The public [summary of a ruling of 17 August 2026](https://kik-info.com/stanovishta-na-nap/03448d090378a4037af91ec6ffaa0ef4) says: „Когато схемата е организирана като договорен фонд, а не като инвестиционно дружество, дяловете не подлежат на деклариране по чл. 50, ал. 1, т. 4.“ Summaries about ETFs ([one](https://kik-info.com/stanovishta-na-nap/254c7f74bcf5d8e2111dac70943842a2), [two](https://kik-info.com/stanovishta-na-nap/8482dd0d0b00d6c11ac4b7a8c34a4d6d)) and about [Belgian funds](https://kik-info.com/stanovishta-na-nap/492dcd124223c381f39c132c4ddddaa8) agree. The full texts are for subscribers.

What a fund is depends on the law of its own country. In France, a FCP „n'a pas la personnalité morale“ and is „une copropriété d'instruments financiers“ ([Code monétaire et financier, art. L214-24-34](https://www.legifrance.gouv.fr/codes/article_lc/LEGIARTI000038614008)). The AMF's model rules for an employee fund (FCPE), linked above under “Employee funds”, say the same of its units: « Chaque porteur de parts dispose d'un droit de copropriété sur les actifs du fonds » (article 11). An employee plan can also be a SICAV (SICAVAS), which is a company.

*App:* a statement doesn't say what a fund is, so it stays on the list. Its owner can take it off, if a statement shows at least that it is a fund. To list one that doesn't have to be there changes no tax. We found nothing that forbids it, and nothing that says it does no harm.

**Where a company is registered.** For Appendix 8, part I, the form asks for „държавата, в която е регистрирано съответното дружество“. Mostly the first two letters of an ISIN say it. A depositary receipt (ADR, GDR) is different. By the [rules for ISINs](https://anna-web.org/wp-content/uploads/2025/06/ISIN-Guidelines-Version-24-Jun-2025.pdf) (section 2.2.13) it gets the code of the country of "the depositary bank issuing the depositary receipt". The first page of [Form 20-F](https://www.sec.gov/files/form20-f.pdf), the annual report of many foreign companies in the USA, has a line for the "Jurisdiction of incorporation or organization".

Signs that an American ISIN belongs to a company from elsewhere:

- The nine characters after US are a CUSIP. For issuers outside the USA and Canada that is a CINS number, which ["begins with a letter of the alphabet that signifies the issuer's country or geographic region"](https://csx.ky/isin/isin-cusip.asp). The Dutch company ASML has [USN070592100](https://investor.asml.com/share-information).
- No American tax on a dividend. The USA takes 30% from people who don't live there, or the 10% of the [treaty](treaties.md). There are exceptions, so this is only a reason to ask.
- PLC, N.V. or A/S in the name. Not proven that no American company uses them, so it is only a reason to ask too.

The [register of companies with an LEI](https://search.gleif.org) finds the company of an ADR by the ISIN, and shows its country. Tried on 1 January 2027 with the ADRs of 17 large companies: it had all of them. The app doesn't come with a copy. Its data is free to use ([CC0](https://www.gleif.org/en/meta/lei-data-terms-of-use)), but the terms don't say so for the lists that link an ISIN to a company, and those change every day.

*App:* asks for the country of a receipt, and uses the answer for both parts of Appendix 8 and for the treaty. It knows a receipt by its type or name in the statement, or by these signs. It also asks if the statement names another country than the ISIN. *Not found:* anything from NAP about receipts.

**Bulgarian companies.** They don't belong in Appendix 8. Part I is for shares „в чужбина“ (чл. 50, ал. 1, т. 4). Dividends of a Bulgarian company are income from Bulgaria (чл. 8, ал. 3), and their tax „се удържа и внася от предприятието - платец на дохода“ (чл. 65, ал. 2).

*App:* leaves both out and says so in the draft. It takes the country from the ISIN, or from your answer.

**The list on NAP's site.** The site takes the rows of Appendix 8, part I, from an Excel file since the return for 2025. NAP doesn't describe it. The layout is from a [blog for investors](https://redtapepayments.blogspot.com/2020/10/blog-post_4.html), whose author hasn't tried it and says that others did, with an `.xlsx` file: a row of headings, then the kind, the country, the number, the date, the price in the currency and the price in leva. Its examples are all „Акции“ from „САЩ“.

*App:* writes that file with the rows of the guide. For 2026 its last column is in euro. *Not known:* if NAP's site still takes the file for 2026, if it reads „Дялове“ and every name of a country, if it needs these headings, and if it keeps the rows that are already there.

**Bought again on the day of a sale**, чл. 33, ал. 4. The average covers „държаните към датата на продажбата“, so the law names the date and not the time. Two readings are possible:

- *The time of the sale.* What was bought later wasn't owned yet, so it can't be what was sold. The rule itself has that order: shares with different prices, „и впоследствие се продава част от тях“, and then part of them is sold.
- *The whole date.* Everything bought that day counts, also after the sale.

No NAP ruling, court decision or article on this was found on 2026-12-30. NAP's manual (sheet II.III.10) averages what is owned „към датата на продажбата“, and its example has no purchase on that date. [Muchakova](https://muchakova.com/blog/tax-loss-harvesting-po-balgarski.html) writes that the order is „първо продажба, после покупка“, because a purchase before the sale changes the average. That fits the first reading, but the post doesn't mention both on one day. It also says that the law has no rule against buying back, and warns that doing it within minutes can look like an agreed trade.

*App:* choice `same_day`, which starts with the time. It changes only the average price, not which shares are left or missing. Neither reading always costs more tax, so "cautious" doesn't fit either of them. The order comes from the times in one document. If they don't show it, the purchase counts first and the draft asks.

**Gains and losses are counted for each sale**, чл. 33, ал. 3: „определени за всяка конкретна сделка“. The form has a column for the sum of the gains and one for the sum of the losses.

*App:* each sale that the statement prints counts for itself, so an order that was carried out in parts is several sales. No text was found that says if such an order is one. The tax is the same.

**Short sales and written options.** No NAP text about them was found, last looked for on 2026-12-31.

- The year: чл. 11, ал. 2 counts the income of a sale „към датата на прехвърлянето“. So a sale that is still open on 31 December counts in its own year, and with nothing bought yet its purchase price is zero. But чл. 33, ал. 3 speaks of „реализираните през годината печалби, определени за всяка конкретна сделка“, which can also mean the year in which you buy back. *Open.* [Red Tape Payments](https://redtapepayments.blogspot.com/2021/04/blog-post_21.html) declares a short sale of shares for the year in which it is closed (a comment there). For a written option it finds that year possible too, but sees no problem with the year of the sale. [FinOro](https://finoro.bg/help/opcii-danaci) counts a written option when it is closed, expires or is used.
- The market: the exemption is for the deal in which you dispose of the shares, „извършени на регулиран пазар и/или на пазар за растеж“ (§ 1, т. 11). That deal is the sale. So its market decides, not that of the purchase that closes it. This follows from the words, and nobody has confirmed it.

*App:* choice `short_sale_year`. It starts with the year of the sale, because that never leaves income out. With the other one, a sale that is still open doesn't count, and next year's return takes it from this year's statements when it is closed. The draft asks about each such sale in both years, because it can't see what your other return says. The market of the sale decides in both cases.

**Options that were used** (exercised or assigned). The law doesn't say what becomes of the premium. No NAP text was found, and FinOro writes that there is none. Three readings:

- *It doesn't count.* Using an option is neither a sale nor an exchange, so what you paid is no loss under чл. 33, ал. 3. What you got for an option that you wrote is still the price of a sale. Red Tape Payments calls this the safer way for a call, and sees no way to deduct a put.
- *It counts by itself,* as a loss on the day the option was used. FinOro does this, with the shares at the strike price, and adds that this loss can be disputed if the shares are sold tax-free.
- *It is a part of the price of the shares:* what you paid makes bought shares dearer and lowers the price of sold ones, and what you got does the opposite. Red Tape Payments finds this possible for a call. Чл. 33, ал. 6, т. 1 takes „документално доказаната цена на придобиване на имуществото“, and the document for the shares shows the strike price.

*App:* choice `used_option`, which starts with the first one. The list of shares in Appendix 8 keeps the strike price in all three. With the third one, a premium that you got counts by itself if the draft leaves out the purchase it belongs to, for example because it closes a short sale of an earlier year. Interactive Brokers has the codes `Ex` for an option that you used and `A` for one that the other side used ([codes](https://www.ibkrguides.com/reportingreference/reportguide/codes_default.htm)). [Its own sample](https://www.interactivebrokers.co.uk/images/common/Statements/sample_default_individual_monthly.html) of an Activity Statement shows an option that was assigned: it ends at a price of zero, and the shares are a trade of their own at the same time and at the strike price. The app takes the same for `Ex` and for the Trade Confirmation Report, where no such trade was seen yet. An option with an amount on that day, such as one that is paid out in cash, counts like any other sale. No text about that was found.

**Purchase price in special cases**, чл. 33, ал. 6: zero for gifts and for shares received as a distribution of profit (т. 3), and the market price for something received in a swap (т. 6). The sale price includes payment in kind (ал. 5).

**What is a financial asset.** ЗКПО § 1, т. 3 sends a private person to the international accounting standards. A [NAP letter from 2011](https://bganaliz.com/nap/oblagane-na-dohodi-ot-targoviya-s-aktsii-i/) quotes IAS 32: „договорно право да се получават парични средства“ is one.

**Loans sold on a lending platform.** The [public summary of a NAP ruling](https://kik-info.com/stanovishta-na-nap/db4dea43983b8c2ae20d586bf3b41a2f) on trading through foreign platforms covers „р2р заеми“ under чл. 33, ал. 3 and 4 and sends the income to Appendix 5, table 2. The full text is for subscribers, and the summary doesn't name the code. In that table, 508 is the code for „други финансови активи“. Code 606 is only for income „които не са изрично посочени в ЗДДФЛ“.

*App:* it starts with 508 for the gains, and 606 is the alternative (choice `p2p_gains`). The law doesn't say it outright, so the point stays open. The platforms print only gains and losses, so the draft says that the total prices, which the form wants, are missing.

**Company split (spin-off).** The new shares are not income: „за физическите лица не възниква доход“ (NAP № 23-22-1612/24.09.2019). How the purchase price is divided is open.

**Share swap in a merger.** ЗДДФЛ чл. 38, ал. 5 to 7: a gain from a swap in a reorganisation under chapter 19, section II of ЗКПО is taxed at 10% in Appendix 8, code 815, not in Appendix 5. The market value then becomes the new purchase price. It covers only companies from Bulgaria and other EU states (ЗКПО чл. 135 to 137). When the tax is due is open. Чл. 67, ал. 3 puts it off until after a later sale: „в срок до края на месеца, следващ тримесечието, през което е извършена последваща продажба или замяна“. But for a swap of shares in foreign companies, чл. 50, ал. 1, т. 3 asks for „дължимия данък по чл. 67, ал. 4“ in the return, and that tax is due by 30 April. The instructions to Appendix 8 say the same for code 815. A swap in a merger of companies outside the EU is not covered. That it then counts as an ordinary sale under чл. 33, ал. 3 is an inference, no text was found that says so.

*App:* a swap must be asked about, never read as a sale.

**Trader or investor.** ТЗ чл. 1, ал. 1, т. 3 covers buying securities to sell them „по занятие“ (as an occupation). A NAP ruling, read as a public summary, says that the number of sales alone does not make a person a trader.

## Dividends (Appendix 8)

- Code in column 4: „8143 Доходи от дивиденти от източник в чужбина“ in the form for 2026, 8141 in the one for 2025. A liquidation share stays 8142. The form gives no reason. In the yearly report of those who pay income (справка по чл. 73, ал. 1, new for 2026 by order № ЗМФ-1268, in the same issue of the State Gazette), 8141 stands for small dividends: „Общ размер на доходите от дивиденти по чл. 38, ал. 1 от ЗДДФЛ с годишен размер до 50 евро на физическо лице, извън посочените с код 814“.
- Method code: 1 for any tax credit, 2 for exemption with progression, 3 when no method applies.
- The credit columns (9 to 12) are filled in with a credit method. The form has a row for each payer, and each row has its own limit.
- With code 3 the instructions keep columns 9 to 12 for a credit too, but the tax still has to go in column 12, because the total adds it up. So the draft shows it there and says to leave column 9 empty.
- *Open:* if tax above the limit of one company also counts for another company from the same country. ЗДДФЛ чл. 76, ал. 3 sets the limit „за всяка държава и за всеки вид доход поотделно“, for countries without a treaty. The [treaties](treaties.md) use similar words. Appendix 9, for interest, has a row for each country, but Appendix 8 has one for each payer and its instructions don't mention this. No NAP text was found on 2026-12-31, and [Innovires](https://www.innovires.com/blog/dividenti-chuzhdi-kompanii-etf-deklarirane.html) gives each payer its own credit. The app starts with a limit for each company, which gives more tax, and shows the other reading (choice `dividend_limit`).
- Proof of the foreign tax is attached. It is not needed with exemption with progression.

*Open:* the code when a treaty gives a credit but no tax was withheld. The app uses 3. The instructions would also allow 1 with a credit of zero. The tax is the same.

**Liquidating payment.** ЗДДФЛ чл. 38, ал. 4 taxes a liquidation share only „върху положителната разлика между стойността на ликвидационния дял и документално доказаната цена на придобиване“. Nothing in чл. 33, чл. 38 or § 1 says how to divide several payments, or one payment over shares bought at different prices.

*App:* only with the choice `liquidating_payment = "liquidation"`. It takes a payment off the whole price that is left, and the same part off the price of each share. What was used can't be deducted from a later sale. The other way is the choice `payment_divided = "share"`: each share gets the same amount, so a cheap share can be taxed while a dear one still has a price left. The draft shows it if it changes the tax, or what a sale deducts, now or later. With the average price only the sum of what is left counts for that. It asks about money that the company took back if the payment isn't in the same documents, or if there were several and you traded between them.

## Interest (Appendix 6, code 603)

**Tax-free interest**, ЗДДФЛ чл. 13, ал. 1:

- т. 8: „доходите от лихви по влогове в установени в държава - членка на Европейския съюз“ or the EEA, in banks and bank branches. A deposit is a credit balance the bank must repay in full (ЗГВБ § 1, т. 1). Cash at a broker or an e-money company doesn't fit that, because neither is a bank. A broker that is a bank itself, or that keeps the money at a bank in its client's name, can be another case. Open.
- т. 9: „лихвите и отстъпките от български държавни, общински и корпоративни облигации, както и от подобни облигации, емитирани съгласно законодателството на друга държава - членка на Европейския съюз“ or the EEA. What counts is the law under which the bond was issued, not the market. The words cover government, municipal and company bonds.

**Notes of Mintos.** Is a Note such a bond? The law doesn't say, and no NAP text about it was found. Its issuers are companies in Latvia. A [prospectus](https://assets.mintos.com/BBA47C6B-EB18-1DCB-F0C3-4EA611CA7E2D.pdf) calls the Notes “asset backed securities”: they pay only what comes in from the loans or bonds behind them. FinOro knows of no answer from NAP either, and [advises code 603](https://finoro.bg/help/p2p-danaci). Debitum's [agreement with its users](https://s3.us-east-1.amazonaws.com/debitum.public-docs/DN+Operator+-+Investment+Services+Agreement_Final_06012024.pdf) says that it sells two kinds of securities: asset-backed ones and bonds. Its statement doesn't say which of them the interest is from. *Open.*

*App:* choice `note_interest`, for Mintos and Debitum: taxed under 603, or tax-free. If it's tax-free, the tax withheld in Latvia can't lower any other tax. The app reads no bank deposits.

**Bonds at a broker.** Т. 9 asks under which law a bond was issued. FinOro says that this can mean the law in its terms or the law of the issuer's country, and that the law doesn't settle it. No statement shows either. The first two letters of the ISIN don't prove it, and XS isn't even a country.

*App:* choice `bond_interest`. It starts with code 603 for all of it. The other option leaves out bonds whose ISIN starts with the letters of a country in the EU or the EEA, and says that you have to check their terms. For a bond without a country in its ISIN the draft asks.

**Lending platforms.** A [NAP ruling](https://kik-info.com/stanovishta-na-nap/93a14cf4999501a2cbf5b4f253e12b9a), read as a public summary: interest is code 603, and the money invested has the character of a loan, so Appendix 11 may apply.

**Late fees that borrowers pay.** § 1, т. 7 calls every income from a debt interest, with no exception for late payment. By public summaries of its answers, NAP puts under чл. 35, т. 3 [interest for overtime that was paid late](https://kik-info.com/stanovishta-na-nap/5fd5709642806459db8c2c22d4c64e3e), and [interest on a claim that a court confirmed](https://kik-info.com/stanovishta-na-nap/00dadd9476c08aedbfb28d812d365006), although the loan itself had none. A penalty that a contract sets is чл. 35, т. 1, code 601. NAP counts [a deposit that a landlord keeps](https://kik-info.com/stanovishta-na-nap/578bd35aa0819a158f03f8156fd993f2) as one. 606 fits least, because it's only for income „които не са изрично посочени в този закон“, but people use it. A platform can print interest for delay and penalties as one amount. None of these texts is about a lending platform, so the point is open. *App:* choice `late_fees`: 603, 601 or 606. The tax is the same.

**Interest at Bondora.** The tax report of Go & Grow has two columns. “Profit realized” is what was withdrawn above all that was ever paid in, not only in that year. Bondora writes: “[All payments made into your Go & Grow account are treated as one combined investment](https://help.goandgrow.eu/hc/en-us/articles/14721217113745-How-will-I-be-taxed)”, and what you withdraw above that total counts as returns. So it's interest that was added before. “Interest accrued” is the interest added in the period of the report, as [one description](https://geld-anlegen-zinsen.de/blog/steuern-bei-bondora-go-grow/) says. Bondora doesn't explain it, and nobody says if it still includes interest that was also paid out in the same period.

When does such interest count? The law says „заверяването на сметката на получателя на дохода“ (чл. 11, ал. 1, т. 2). NAP's public summary on [interest from bank accounts](https://kik-info.com/stanovishta-na-nap/1ea156762588fbb28ec1877090546a15) says „Доходът възниква при придобиване; начислени, но неизплатени лихви не се облагат“. Interest in Go & Grow is added to your balance every day and you can withdraw it, so it can be read as credited or as only accrued. What Bondora writes about tax doesn't mean Bulgaria in particular. *Open.* If you withdraw everything one day, the same interest is taxed either way, only in another year.

*App:* only one of the two counts, by the choice `accrued_interest`. It starts with what was paid out, by the maintainer's decision, because that follows NAP's words on bank accounts. The draft says that NAP hasn't confirmed this, and names the interest that it leaves out. If more or less was paid out than was added in the year, it asks if earlier returns counted the other way.

**Foreign tax on interest.** Appendix 9, part II, one row per country and code. Allowed credit (column 9) is the Bulgarian tax on that income. Recognised credit (column 10) is the smaller of that and the tax paid abroad: „записва по-малката от сумите в колони 8 и 9“. The total goes to row 6 of part IV of the main form. NAP's letter suggests that tax above the treaty limit is not credited, see [treaties](treaties.md). The rate and the day for converting the foreign tax are not settled. Tax withheld at source is taken on the day of the income, so there it makes no difference.

**Money market fund income.** Is what Revolut Flexible Cash pays interest or a dividend? Only summaries of NAP's rulings are public, and they point in two directions.

- *A dividend.* [Revolut](https://www.revolut.com/en-BG/flexible-cash-funds/) puts the money in “Class R Flex Distributing shares” of Fidelity Institutional Liquidity Fund plc, a fund authorised in Ireland. So what you own are shares, and a dividend is „доход от акции“ or „доход от дялови участия“ (§ 1, т. 5). Interest is „доход от всякакъв вид вземания за дълг“ (§ 1, т. 7), and a share isn't a debt. About a contractual fund, NAP's [ruling of 27 October 2020](https://kik-info.com/stanovishta-na-nap/9a369bb72596d24073b299baea953436) says „разпределената доходност представлява "дивидент"“ by the same § 1, т. 5.
- *Interest.* Revolut's statement calls it interest. The summary of [another NAP ruling](https://kik-info.com/stanovishta-na-nap/b838a599350d36fc72f88c547cda7d09) lists „лихви от "Flexible account" в Revolut“, the [earlier name](https://finportal.si/en/articles/revolut-flexible-account-furs) of Flexible Cash Funds. It gives no reason, and it doesn't show if the word is NAP's own or that of the person who asked. In Lithuania, Revolut [reports it](https://help.revolut.com/en-LT/help/app-features/flexible-accounts/question-tax-reporting-for-flexible-cash-funds/) as “Returns on non-equity securities”.

*Open.* *App:* choice `fund_income`: interest, 10% under 603, or a dividend, 5% under the code of dividends (8143 for 2026, 8141 before). The maintainer decided that it starts with a dividend. Of the two readings that one fits the words of the law better. The draft says that NAP hasn't confirmed it, and shows the tax as interest. Either way the units that you own on 31 December belong in Appendix 8, part I.

## Loans given (Appendix 11)

ЗДДФЛ чл. 50, ал. 1, т. 5. [NAP's page](https://nra.bg/wps/portal/nra/taxes/godishen-danak-varhu-dohdite/zaemi) names two cases, with the euro amounts:

- „общият размер на всички предоставени през годината парични заеми надхвърля 5 112,92 евро/10 000 лв. и към 31 декември на същата година част от тях са непогасени“. So the limit is for all that was lent, not only for the part still unpaid.
- „общият размер на непогасените суми по всички предоставени парични заеми през същата и предходните 5 години надхвърля 20 451,68 евро/40 000 лв.“ on 31 December.

NAP's public summary on [lending platforms](https://kik-info.com/stanovishta-na-nap/93a14cf4999501a2cbf5b4f253e12b9a) says that the money „имат характер на заем“ and belongs in Appendix 11 above these limits. The full text is for subscribers. Appendix 11 itself, in the form for 2026, has the same two limits: Part I „ако размерът им общо надхвърля 5 112,92 евро“, Part II „ако размерът на тези остатъци общо надхвърля 20451,68 евро“. But a [summary on claims bought from someone else](https://kik-info.com/stanovishta-na-nap/bd63fb01c1ff0b435799acbb2bbf2e2e) says that „покупката на вземане по цесия представлява облигационно отношение покупко-продажба“, so it isn't declared as a loan. On many platforms you buy such claims. The terms of the platform say which one it is. No text was found about Notes. If a loan is left out, the fine is 10% of it: „се наказва с глоба в размер 10 на сто от недекларираните суми“ (чл. 80а, ал. 1).

*App:* it asks when a statement of a lending platform is in the documents. No statement that it reads shows how much was lent in the year.

## Crypto (issue 49)

"Summary" means a public summary of a NAP answer on kik-info.com. The full texts are for subscribers.

**Settled**

- *A sale is taxed, and so is a swap.* чл. 33, ал. 3 names „продажба или замяна на акции, дялове, компенсаторни инструменти, инвестиционни бонове и други финансови активи, включително криптоактиви“, and the 10% costs apply. [Summary](https://kik-info.com/stanovishta-na-nap/6a9ddcd697a94d06278fbdd9343bd093): „виртуалните валути са финансови активи и доходите от продажба/замяна са облагаеми“. Another one has a swap of one coin for another: „Сделката по замяна Pi-USDT се третира съгласно общото становище на НАП“ ([summary](https://kik-info.com/stanovishta-na-nap/eb9e5812179d776ee58e20350538ab70)).
- *The price in a swap is the market value.* „Продажната цена включва всичко придобито от лицето във връзка с продажбата/замяната, включително възнаграждение, различно от пари“ (ал. 5), and what isn't money counts „към датата на придобиването им по пазарна цена“ (чл. 10, ал. 4). The new coin then costs „пазарната цена по чл. 10, ал. 4 на имуществото, придобито при замяна“ (чл. 33, ал. 6, т. 6).
- *When:* on the day it changes hands, „към датата на прехвърлянето“ (чл. 11, ал. 2).
- *Where:* Appendix 5, table 2, code **5082**, „Доходи от продажба или замяна на криптоактиви“. Rows 4 to 7 of that table add it to the shares (508) and the currencies (509), so a loss on coins lowers a gain on shares of the same year, and the other way round. чл. 33, ал. 3 also has one sum for all of them.
- *Never tax-free because of the market.* Coins „не са "финансови инструменти" по чл. 13, ал. 1, т. 3“ ([summary](https://kik-info.com/stanovishta-na-nap/90d3a42fcf29eff8dbce529df31572f9)).
- *Fees don't count,* not for shares either. NAP's answer № 54-30-540 of 14.01.2026, about shares and crypto at Revolut, says of the sale price „От същата не се приспадат платени такси, комисионни и други разходи във връзка с продажбата“, and of the purchase „Заплатени разходи във връзка с придобиването не се считат за част от цената на придобиване“ (the [whole text](https://alhathaway.net/2026/11/10/revolut-stocks-crypto-tax-return-bulgaria/) is at the end of that article).
- *Interest and staking* are „доходи от лихви при депозиране/залагане на виртуални валути - облагаеми като доходи по чл. 35“ ([summary](https://kik-info.com/stanovishta-na-nap/9fc916fd222d60c060654689f5571dee)), so Appendix 6. What isn't money counts as received with „получаването на престацията“ (чл. 11, ал. 1, т. 3), at the market price of that day.
- *Coins that you still own aren't listed.* „Притежаваните биткойни не се декларират по чл. 50, ал. 1, т. 4“ ([summary](https://kik-info.com/stanovishta-na-nap/eb9e5812179d776ee58e20350538ab70)).
- *Mining, and trading as a business,* go in Appendix 2 and are taxed like a sole trader, also without a registration: „ако закупуването и обмяната на криптовалута не се свежда до обикновена инвестиция, а е организирана дейност по стопански начин и е основен източник на доход за лицето“ (NAP's answer to № 94-00-135 of 19.10.2021, [whole text](https://alhathaway.net/2026/12/29/revolut-crypto-trading-vat-exemption-capital-gains-bulgaria/)). The app can't decide that.
- *Coins moved between your own accounts* don't change hands, so nothing is sold.

**Open**

| Point | Readings | What was found |
|---|---|---|
| Code of staking | 606 (чл. 35, т. 6) or 603 (interest, т. 3). The tax is the same | The summary above calls it interest, and its list of articles has both т. 3 and т. 6. A former head of NAP's Sofia office writes 606, as „доходи от други източници“, in [Trud](https://trud.bg/a/articles/%D0%B4%D0%B0%D0%BD%D1%8A%D1%87%D0%B5%D0%BD-%D0%BA%D0%BE%D0%BD%D1%81%D1%83%D0%BB%D1%82-%D0%BD%D0%B0-%D1%82%D1%80%D1%83%D0%B4-news-%D0%BE%D0%B1%D0%BB%D0%B0%D0%B3%D0%B0%D0%BD%D0%B5-%D0%BD%D0%B0-%D0%B4%D0%BE%D1%85%D0%BE%D0%B4%D0%B8-%D0%BE%D1%82-%D1%82%D1%8A%D1%80%D0%B3%D0%BE%D0%B2%D0%B8%D1%8F-%D1%81-%D0%BA%D1%80%D0%B8%D0%BF%D1%82%D0%BE%D0%B2%D0%B0%D0%BB%D1%83%D1%82%D0%B8) of 06.12.2023 |
| What coins from staking cost when you sell them | Nothing, so their value is taxed twice: „нула - когато няма документално доказана цена на придобиване“ (чл. 33, ал. 6, т. 3). Or the value that was already taxed | No text of NAP. [Red Tape](https://redtapepayments.blogspot.com/2020/10/blog-post_4.html) and [FinOro](https://finoro.bg/help/kripto-danaci) take the value that was taxed |
| A fee paid in coins | A swap of these coins for a service, so a small sale. Or nothing, because fees don't count | The words of ал. 3 fit the first. Red Tape reads it so: „плащането с криптовалута (вкл. и такси, комисионни, мрежови такси) се счита за "замяна"“. No text of NAP. If the fee is taken from the coins just bought, there is no gain |
| Coins for nothing (airdrops, bonuses, "learn and earn") | Income when received, 606. Or only when sold, at a cost of zero | No text of NAP. One [summary](https://kik-info.com/stanovishta-na-nap/b838a599350d36fc72f88c547cda7d09) deals with "crypto rewards", but doesn't say how |
| Coins that always cost about a dollar or a euro | Crypto, so changing them into money is a sale. Or money | No text of NAP. § 1, т. 63 sends to the Crypto Markets Act for what a crypto asset is. Red Tape and FinOro count them as crypto |
| Which market price | Any provable one | The law names no source, and BNB has no rates for coins. A statement that shows the value in money settles it |
| A coin that is replaced by a new one | A swap, or only a new name | Nothing found |

*App:* it has the rules for 2025 and 2026, and reads Revolut's crypto statement. Staking starts with 606, coins for nothing with 606 on the day you get them, and both cost zero when you sell them. Each can be switched. It asks about coins that were sent or received. A swap of one coin for another and a fee paid in coins aren't in the descriptions of that file, so such a row stops the reading.

Since 2026 crypto platforms report each user's yearly totals to NAP, the first time by 30 June 2027 ([news](https://kik-info.com/novini/novini-i-akcenti/Kripto-sdelkite-ot-2026-g-se-dokladvat-v.208518.php) on State Gazette 85/2026).

## CFDs (issue 47)

- NAP treats income from CFDs as from the sale of a financial asset, in public summaries of its answers: „Доходите от търговия с CFD се третират като доходи от прехвърляне на права или имущество по чл. 33, ал. 3“, and „При нетърговска дейност се декларират в Приложение 5 с код 508“ ([summary](https://kik-info.com/stanovishta-na-nap/8e89f6e929ec4b1078419474c399e118)). Another one calls them „деривативни финансови инструменти“ and says „доходите от тях се облагат като доходи от продажба на финансови активи по чл. 33, ал. 3 ЗДДФЛ“, unless they are sold on a regulated market ([summary](https://kik-info.com/stanovishta-na-nap/382663bbb3c90d402c998307a083453c)). The full texts are for subscribers.
- Not found: what the sale price and the purchase price of a CFD are in table 2, and if the fees for each night count. *App:* it doesn't work them out. It leaves them out of the draft, names them with the gains and losses that the statement shows, and says where they go.

## Salary (Appendix 1) and the employer's certificate

- The base in Appendix 1 is the income less the contributions, without reliefs: row 6 of Part II is „ред 1 – ред 2 – ред 5“ for code 101 (form for 2025).
- In the certificate under чл. 45, ал. 1 ([NAP's form for 2026](https://nra.bg/wps/portal/nra/documents/taxes/zddfl/2026/2d9c4aa1-c78a-47a3-8920-7854e2d17a2b)) that is row 6, „Годишна данъчна основа по чл. 49, ал. 1 от ЗДДФЛ (ред 2 + ред 5)“. Row 15 is the base after the reliefs of rows 7 to 14. If it isn't from the main employer on 31 December, rows 2, 5, 6, 10, 12 and 15 to 19 are empty. The form for 2024 ([State Gazette 100/2024](https://dv.parliament.bg/DVPics/2024/100_24/7605.pdf)) has the same rows in leva. The one for 2025 wasn't found.
- The tax withheld is the last row, 20: „сбора от сумите, посочени в колона 9 + ред 18 – ред 19“. The notes of Appendix 1 ask for „сумата, вписана на последния ред от служебната бележка“.
- The main employer can already have the others: чл. 49, ал. 2, „включва придобития при другия работодател доход при изчисляване на годишната данъчна основа“, if you gave it their certificate. The form then has a row for each, with the number of the employer.
- It doesn't take over everything: insurance and donations count there only „когато сумите са удържани от работодателя“ (чл. 49, ал. 3, т. 1). *App:* it adds those of the other certificate.
- Rows 7, 13 and 14 (a disability, children) of the main employer hold „само годишният размер на съответното данъчно облекчение“, and those of another one what was „ползвани авансово през течение на годината“ (note 5 of the form). *App:* both together would count months twice, so only the main employer's amount counts.
- Rows 18 and 19 repeat row 17, which „се закръглява към всяко пълно евро“, always down: „1000,95 евро, също се вписва 1000 евро“ (note 7). So the tax withheld can differ from the yearly tax by some cents.
- Tax of each month: чл. 42, ал. 2 to 4, 10% of the income less the contributions, a disability and voluntary insurance. *App:* a certificate from another than the main employer has no yearly sums, so this is how the app checks its base.
- Only 10% of the income of seafarers is taxed (чл. 25, ал. 3, code 103 in row 5), and income with code 102 isn't in row 6 at all. *App:* it doesn't read a certificate with either.

## Tax reliefs

- They come off the sum of the yearly tax bases: чл. 17, „намалена с предвидените в този закон данъчни облекчения“. In the form that is row 2 of Part IV of the main form (code 4002), filled in from Appendix 10. If the result is below zero, the form asks for zero (row 3).
- Paying without cash is a separate relief: чл. 22д, ал. 2, „в размер 1 на сто от дължимия за годината данък върху общата годишна данъчна основа, но не повече от 500 лв.“ It is row 5 of the same part (code 4005) and comes off the tax. Its conditions are in ал. 1: „сто на сто от паричните доходи по т. 1 са получени по банков път“, and what was paid without cash is „80 или над 80 на сто от доходите по т. 1“.
- What the employer already counted goes in the return again: for the return that it fills in by itself, NAP names „ползваните данъчни облекчение при основния работодател към края на годината (Приложение № 10)“ ([NAP's page](https://nra.bg/wps/portal/nra/uslugi/predvaritelno-populnena-godishna-deklaracia-za-oblagane-na-dohodite-na-fl)).
- NAP's [list of reliefs](https://nra.bg/wps/portal/nra/taxes/godishen-danak-varhu-dohdite/danachni-oblekcheniya) has the amounts, for example for children in 2026: 3067.75 euro for one, 6135.50 for two, 9203.25 for three or more. It also says that you can use reliefs only without overdue public debts on the day of filing.
- A relief that the main employer used in full is only ticked in the first table of Appendix 10: „не се попълва съответната част в приложението“, and its amount „се попълва само в Част ІX“ (form for 2026). If the employer used only a part of it, nothing is ticked and its own part is filled in. *App:* the page for Appendix 10 says so.
- Not found: if tax paid abroad on interest comes back when reliefs leave less Bulgarian tax than that. чл. 76, ал. 3 limits it to the Bulgarian tax „който би бил дължим върху тези доходи“, for each country and kind of income. The app never goes below zero with it and asks.

## Currency and rounding

- ЗДДФЛ чл. 10, ал. 3, since 2026: „по референтния валутен курс на еврото към съответната друга валута, публикуван от Българската народна банка“.
- A price paid in leva before 2026 is divided by 1,95583, and the rate itself is not rounded (ЗВЕРБ чл. 12). The result is rounded to cents, half up (чл. 13).
- The return for 2025 is in leva, the return for 2026 in euro.
- The tax is rounded „към всяко пълно евро“ (чл. 48, ал. 8). The law does not say how, but the example in the form for 2026 rounds down: „Ако тази сума е 1000.95 евро, също се вписва 1000 евро.“ The one for 2025 does the same in leva. Those for 2023 and 2024 weren't read.
- Trading currencies for their own sake is taxed together with sales, under code 509.

*App:* it rounds down, as the form does.

**Which day, if a statement uses another time zone?** Not settled. A payment counts on the day of „заверяването на сметката на получателя на дохода“ (чл. 11, ал. 1, т. 2), a sale „към датата на прехвърлянето“ (ал. 2), and „Данъчна година е календарната година“ (чл. 15). None of them names a time zone, and nothing from NAP or Muchakova was found about it. So 23:30 UTC on 31 December can be that day, or 1 January in Bulgaria.

- Interactive Brokers: "Trade execution times are displayed in Eastern Time" (notes of its [sample Trade Confirmation](https://www.interactivebrokers.co.uk/images/common/Statements/sampletradeconfirm_ind.html)), which is the time of New York. Its CSV doesn't name a time zone, and the app takes it as the same.
- Trading 212, eToro and the Excel file of Revolut: UTC. Revolut's PDF prints GMT, which is the same.
- The files of the loan platforms and Amundi are read by the day alone.

*App:* it starts with the day that the statement prints, for the year and for the exchange rate. `rate_date = "bulgaria"` takes the exchange rate of the day in Bulgaria, and the draft shows the difference if there is one. What falls in another year in Bulgaria stays in the printed one, and the draft asks about it.

## Filing and paying

- From 10 January to 30 April (чл. 53, ал. 1). Tax on dividends from abroad is due by 30 April too (чл. 67, ал. 4).
- 5% off if the return is filed online by 31 March and the rest is paid by then, with no enforceable public debts, at most 500 лв. (255,65 EUR) (чл. 53, ал. 6). *App:* it takes this off, says when that holds, and also shows what you pay without it.
- One correction is allowed until 30 September (чл. 53, ал. 2). Before 30 April a new return replaces the old one.
- Tax-free income may be declared but does not have to be (чл. 50а).
- Keep documents for 5 years after the tax itself can no longer be collected (ДОПК чл. 38, ал. 1, т. 3). That limit is 5 years from 1 January of the year after the tax was due, and 10 years at most (чл. 171).

## Other duties outside the return

- **Health contributions.** Income from sales and interest counts only for people who pay their own health insurance under ЗЗО чл. 40, ал. 5, not for employees, the self-employed or pensioners. For those who pay, the contributions reduce the tax base (ЗДДФЛ чл. 34 and 36), but not below zero. The form of 2025 says: „Облагаемият доход и годишната данъчна основа могат да бъдат само положителна величина или 0.“ *App:* the person enters what they owe, in the four sums of the form.
  *Open:* which part of the contributions lowers the Bulgarian tax on interest that was already taxed abroad. That tax is the limit of the credit (чл. 76, ал. 3). *App:* choice `own_health_credit`, which starts with all of them. With interest from several countries, they are spread over all of it, so another split could lower the credit a little more. No public text of NAP was found about it on 2026-12-31.
- **Report to the central bank.** Наредба № 27, чл. 13: accounts abroad, loans to foreigners and securities bought without a Bulgarian broker, if together „равна на или надвишава 25 000 евро“ on 31 December. Due by 31 March. It is not part of the tax return.
- **Tax avoidance.** ЗДДФЛ чл. 77 and ЗКПО чл. 16 let NAP ignore a deal made to avoid tax. The law has no fixed rule about selling at a loss and buying back.
