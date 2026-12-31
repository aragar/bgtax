# Tax treaties: how much foreign tax counts

A treaty comes before ЗДДФЛ (чл. 75). It limits the tax the other country may take. By the reading used here, tax above that limit does not count in Bulgaria and can only be claimed back abroad.

**By that reading the credit is the smallest of:** the tax paid abroad, the treaty limit, and the Bulgarian tax on that income (5% on dividends, 10% on interest).

- **Dividends:** the limits are 5% or more, so they change nothing for one payment. The exception is Qatar with 0: чл. 10, ал. 1 lets only the country of the shareholder tax them.
- **Interest:** limits below 10% matter. With 0, only Bulgaria may tax it and there is no credit.
- **Above the limit:** the cap follows from the treaties and from NAP letter 20-00-219 of 02.12.2013, point 5. It says Bulgaria gives no relief when the other country taxes „в нарушение на текстовете на приложимата СИДДО“, and that the person should claim the money back there. The letter names no rate, so the cap is an inference. Its full text was found only as [a forum copy](https://kik-info.com/forum/index.php?topic=14879.0).
- **For each country or each company:** the treaties limit the credit to the Bulgarian tax on the income from that country. None names the tax on a single company. Germany, чл. 22, ал. 2: „причислима към доходите, които могат да бъдат обложени с данък в Германия“. The USA, чл. 22, ал. 1: „причислима към тези дивиденти, лихви или авторски и лицензионни възнаграждения, произхождащи от Съединените щати“. Ireland, чл. 23, ал. 1: „която съответства на доходите или печалбите от прехвърляне на имущество, произхождащи от Ирландия“. The sentence was read on 2026-12-31 in all treaties of the table below. Two have none: Malta, and Finland (чл. 20, ал. 2), which only lets you subtract „сума, равна на данъка, платен във Финландия“. Cyprus says „в България“ where the others name the other country. The form has a row for each company, so it stays open: see the [notes](notes.md).
- **No treaty:** чл. 76 gives the credit, per country and per kind of income, up to the Bulgarian tax.
- **Method:** every treaty here gives a credit for dividends and interest, unless the note says otherwise. For dividends the article on double taxation was read again in each treaty on 2026-12-30. Many treaties exempt income in general, but name dividends as an exception that gets a credit. Japan and Indonesia don't, so their dividends are exempt here.
- **Malta:** чл. 9, ал. 2 lets Malta tax a dividend. Чл. 17, ч. I exempts income taxed in Malta „които не са доходи от дивиденти“ and gives a credit only for royalties, so for dividends it names no way. Чл. 76 gives a credit „извън случаите по чл. 75“. Whether that covers this case is open. NAP answered [a question about a dividend from Malta](https://kik-info.com/stanovishta-na-nap/ad7e841aa9b3d40a0a781eec020d269c): 5% by чл. 38, and the treaty doesn't change that. Only its public summary was read, and it says nothing about tax taken in Malta.

*App:* for interest it knows these limits (`src/bgtax/data/interest_treaties.csv`), but it starts with the full credit, up to the Bulgarian tax. That is the maintainer's decision. If more than the limit was withheld, the draft says that this is not the advisable way, links the letter and shows the result with the limit (choice `interest_credit`). Where the limit is 0, nothing is credited and there is no switch. For Malta, Russia and any country without a rate, nothing is credited either, and the draft asks.

*App:* with the choice `dividend_limit = "country"`, foreign tax above the 5% of one company also covers the tax on other companies from the same country, up to the treaty limit of each payment in the table below (`src/bgtax/data/dividend_limits.csv`, with the lower one for Israel) or in full without a treaty. Not for the USA: a depositary receipt of a foreign company can have an American ISIN too, so the ISIN doesn't show well enough which dividends come from there. Not for Russia, and not for a liquidating payment. While that counts as a dividend, the company that made it is left out. So are companies whose foreign tax isn't known yet, Qatar, Malta, Japan and Indonesia, and dividends whose ISIN names no country. If a dividend or its tax was corrected later, the payments can't be told apart. Then the tax of that company covers only its own dividends, and the draft asks if tax is still due in that country. If a company got back more foreign tax than it paid in the year, the others can use that much less.

*App:* for dividends it credits foreign tax up to the Bulgarian 5%, except for the countries in `src/bgtax/data/dividend_treaties.csv`. Qatar: no credit, and the draft says so if tax was withheld. Indonesia and Japan: method code 2 and no tax. Malta: no credit, and if tax was withheld the draft shows the result with it (choice `malta_dividends`). For a liquidating payment from these four the draft doesn't use the treaty's rule, subtracts no foreign tax, and asks. The country is the one in the ISIN.

## Limits for a private person, in %

The rate is for an ordinary shareholder or lender. Lower rates for companies with large holdings are left out. Interest paid by or to a government or central bank is often exempt.

| Code | Country | Dividends | Interest | Note |
|---|---|---|---|---|
| AL | Albania | 15 | 10 |  |
| DZ | Algeria | 10 | 10 |  |
| AM | Armenia | 10 | 10 |  |
| AT | Austria | 5 | 5 |  |
| AZ | Azerbaijan | 8 | 7 |  |
| BH | Bahrain | 5 | 5 |  |
| BY | Belarus | 10 | 10 |  |
| BE | Belgium | 10 | 10 |  |
| CA | Canada | 15 | 10 |  |
| CN | China | 10 | 10 |  |
| HR | Croatia | 5 | 5 |  |
| CY | Cyprus | 10 | 7 |  |
| CZ | Czechia | 10 | 10 |  |
| DK | Denmark | 15 | 0 |  |
| EG | Egypt | 10 | 12.5 |  |
| EE | Estonia | 5 | 5 |  |
| FI | Finland | 10 | 0 |  |
| FR | France | 15 | 0 |  |
| GE | Georgia | 10 | 10 |  |
| DE | Germany | 15 | 5 |  |
| GR | Greece | 10 | 10 |  |
| HU | Hungary | 10 | 10 |  |
| IN | India | 15 | 15 |  |
| ID | Indonesia | 15 | 10 | dividends are exempt here with progression, only interest gets a credit |
| IR | Iran | 7.5 | 5 |  |
| IE | Ireland | 10 | 5 |  |
| IL | Israel | 7.5 to 12.5 | 10 | dividends: half of Israel's own rate, at least 7.5% and at most 12.5% |
| IT | Italy | 10 | 0 |  |
| JP | Japan | 15 | 10 | dividends are exempt here with progression, only interest gets a credit |
| JO | Jordan | 10 | 10 |  |
| KZ | Kazakhstan | 10 | 10 |  |
| KW | Kuwait | 5 | 5 |  |
| LV | Latvia | 10 | 5 |  |
| LB | Lebanon | 5 | 7 |  |
| LT | Lithuania | 10 | 10 |  |
| LU | Luxembourg | 15 | 10 |  |
| MT | Malta | 30 | unclear, probably 0 | see above for dividends. Royalties get a credit, other income taxed in Malta is exempt here |
| MD | Moldova | 15 | 10 |  |
| MN | Mongolia | 10 | 10 |  |
| ME | Montenegro | 15 | 10 | the treaty with Yugoslavia |
| MA | Morocco | 10 | 10 |  |
| NL | Netherlands | 15 | 5 | treaty of 2020 |
| KP | North Korea | 10 | 10 |  |
| MK | North Macedonia | 15 | 10 |  |
| NO | Norway | 15 | 5 |  |
| PK | Pakistan | 12.5 | 10 |  |
| PL | Poland | 10 | 10 |  |
| PT | Portugal | 15 | 10 |  |
| QA | Qatar | 0 | 3 |  |
| RO | Romania | 5 | 5 |  |
| RU | Russia | 15 | 15 | see below |
| SA | Saudi Arabia | 5 | 5 |  |
| RS | Serbia | 15 | 10 | the treaty with Yugoslavia |
| SG | Singapore | 5 | 5 |  |
| SK | Slovakia | 10 | 10 |  |
| SI | Slovenia | 10 | 5 |  |
| ZA | South Africa | 15 | 5 |  |
| KR | South Korea | 10 | 10 |  |
| ES | Spain | 15 | 0 |  |
| SE | Sweden | 10 | 0 |  |
| CH | Switzerland | 10 | 5 |  |
| SY | Syria | 10 | 10 |  |
| TH | Thailand | 10 | 15 |  |
| TR | Turkey | 15 | 10 |  |
| UA | Ukraine | 15 | 10 |  |
| AE | United Arab Emirates | 5 | 2 |  |
| GB | United Kingdom | 5 | 5 | 15% for property investment funds |
| US | United States | 10 | 5 |  |
| UZ | Uzbekistan | 10 | 10 |  |
| VN | Vietnam | 15 | 10 |  |
| ZW | Zimbabwe | 20 | 10 |  |

## Remarks

- **The country is where the income comes from**, not where the broker is. For a dividend that is the country of the company.
- **Russia** suspended articles 5 to 22 and 24 of the treaty by [Decree 585 of 8 August 2023](https://tita.bg/free/siddo/856). It may therefore withhold more than 15%. No statement was found on whether NAP still applies the treaty. Open.
- **The Multilateral Convention** changes many treaties since 2023, against abuse. NAP says it is not meant to change the existing rates.
- **Tax sparing:** a few treaties (Vietnam and India, for example) let you credit tax the other country has waived.
- **Claiming a lower rate abroad** needs a Bulgarian residence certificate. NAP issues it.

Source: the [treaty texts](https://kik-info.com/normativna-baza/siddo/), articles on dividends, interest and double taxation, compared with [NAP's list](https://nra.bg/wps/portal/nra/mezhdunarodni-deinosti/siddo) on 2026-12-29.
