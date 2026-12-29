# Tax treaties: how much foreign tax counts

A treaty comes before ЗДДФЛ (чл. 75). It limits the tax the other country may take. By the reading used here, tax above that limit does not count in Bulgaria and can only be claimed back abroad.

**By that reading the credit is the smallest of:** the tax paid abroad, the treaty limit, and the Bulgarian tax on that income (5% on dividends, 10% on interest).

- **Dividends:** most limits are 5% or more, so they change nothing. The exception is Qatar with 0. Malta is unclear.
- **Interest:** limits below 10% matter. With 0, only Bulgaria may tax it and there is no credit.
- **Above the limit:** the cap follows from the treaties and from NAP letter 20-00-219 of 02.12.2013, point 5. It says Bulgaria gives no relief when the other country taxes „в нарушение на текстовете на приложимата СИДДО“, and that the person should claim the money back there. The letter names no rate, so the cap is an inference. Its full text was found only as [a forum copy](https://kik-info.com/forum/index.php?topic=14879.0).
- **No treaty:** чл. 76 gives the credit, per country and per kind of income, up to the Bulgarian tax.
- **Method:** every treaty here gives a credit for dividends and interest, unless the note says otherwise.

*App:* for interest it knows these limits (`src/bgtax/data/interest_treaties.csv`), but it starts with the full credit, up to the Bulgarian tax. That is the maintainer's decision. If more than the limit was withheld, the draft says that this is not the advisable way, links the letter and shows the result with the limit (choice `interest_credit`). Where the limit is 0, nothing is credited and there is no switch. For Malta, Russia and any country without a rate, nothing is credited either, and the draft asks.

*App:* for dividends it knows no treaty limits. It credits foreign tax up to the Bulgarian 5% for every country. So the tax can come out wrong: too low for Qatar (limit 0) if tax was withheld there. For Indonesia and Japan, whose dividends are exempt here with progression, the method code is 1, or 3 if nothing was withheld, instead of 2, and tax is charged if less than 5% was withheld.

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
| MT | Malta | unclear | unclear, probably 0 | only dividends get a credit, other income taxed in Malta is exempt here |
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
