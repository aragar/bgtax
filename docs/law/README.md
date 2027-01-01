# Tax law notes

What the law says on the points this app needs, with exact quotes. Checked on 2026-12-29 for income year 2026. The app's own rules, per year, are in `src/bgtax/rules`. These notes are the background, not tax advice.

- [Notes by subject](notes.md)
- [Tax treaties: how much foreign tax counts](treaties.md)

## Sources

| Source | What it settles | Read |
|---|---|---|
| [ЗДДФЛ](https://lex.bg/laws/ldoc/2135538631), Personal Income Tax Act | the tax itself | the articles these notes and the rules use, and the definitions |
| [ЗКПО](https://kik-info.com/normativna-baza/zakoni/zkpo/), Corporate Tax Act | definitions of financial asset, regulated market and growth market, tax avoidance, company splits | § 1 (т. 3, 70, 70а), чл. 15, 16, 126 to 137 |
| [ЗПФИ](https://kik-info.com/normativna-baza/zakoni/zpfi/), Markets in Financial Instruments Act | which markets are regulated or growth markets | чл. 122, 152, 189 |
| [ESMA's register of trading venues](https://registers.esma.europa.eu/publication/searchRegister?core=esma_registers_upreg) | which market is regulated or a growth market, and since when | regulated markets, multilateral trading facilities |
| [ESMA's register of instruments (FIRDS)](https://registers.esma.europa.eu/publication/searchRegister?core=esma_registers_firds), and what its fields mean: [Regulation 2017/585](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32017R0585) and [ESMA's specification](https://www.esma.europa.eu/sites/default/files/library/esma65-8-9568_-_firds_reference_data_functional_specifications_v2.10.pdf) | on which segment a share was listed, and from when to when | the records of some large shares and funds, fields 3, 6, 11 and 12 of table 3, and sections 1.2 to 3.3.6 of the specification |
| [Regulation 2017/565](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:02017R0565-20220802) | what a broker has to tell its clients about each order | art. 59 |
| [Register of companies with an LEI](https://search.gleif.org) | where the company of an ADR is registered | tried with large companies |
| [ДОПК](https://kik-info.com/normativna-baza/kodeksi/dopk/), Tax Procedure Code | corrections, time limits, keeping documents | чл. 38, 103, 104, 109, 135 to 137, 171, 175 |
| [ЗЗО](https://kik-info.com/normativna-baza/zakoni/zzo/), Health Insurance Act | when investment income changes the health contribution | чл. 40 |
| ЗГВБ, Bank Deposit Guarantee Act | what a deposit is | § 1, т. 1 |
| [ТЗ](https://kik-info.com/normativna-baza/zakoni/tz/), Commerce Act | when trading makes you a trader | чл. 1 |
| [ЗВЕРБ](https://fsc.bg/wp-content/uploads/2024/08/zverb.pdf), Euro Adoption Act | converting and rounding leva | чл. 11 to 13, § 5 |
| [Наредба № 27 на БНБ](https://kik-info.com/normativna-baza/naredbi/0X2136149379/) | the yearly report to the central bank | чл. 13 |
| [Tax treaties](https://kik-info.com/normativna-baza/siddo/) | the limit on foreign tax | dividends, interest and double tax articles of all of them |
| [The official form](#the-official-form-of-each-year) | codes, columns, instructions | main form, Appendices 1, 5, 6, 8, 9 |
| [NAP on dividends](https://nra.bg/wps/portal/nra/taxes/okonchatelen-danak-varhu-dohodi/dividenti), [interest](https://nra.bg/wps/portal/nra/taxes/okonchatelen-danak-varhu-dohodi/dohodi-ot-lihvi), [loans](https://nra.bg/wps/portal/nra/taxes/godishen-danak-varhu-dohdite/zaemi), [crypto](https://nra.bg/wps/portal/nra/taxes/godishen-danak-varhu-dohdite/virtualni-valuti) | how NAP reads the law | whole pages |
| [ЗДДФЛ manual for 2026](https://kik-info.com/danatsi/naruchnik-zddfl/) | examples and changes for 2026 | sheets I.8, II.III.10, III.I.2, VI.2 |

EU acts that these laws point to, not read in full: Directive 2014/65/EU (markets), Regulation 2023/1114 (crypto assets).

## The official form of each year

The Minister of Finance approves the form by an order, and the State Gazette publishes the order and the form (чл. 64, ал. 1 and 4). An order names only the parts that are new, and no income year. The other parts stay as they were. Each order below came just before the time to file for that year.

| Income of | Order | State Gazette | New in this order |
|---|---|---|---|
| 2023 | [№ ЗМФ-1314 of 28 December 2023](https://www.ciela.net/svobodna-zona-darjaven-vestnik/issue/7068/unofficial) | issue 2 of 5 January 2024 | main form, Appendices 2, 3, 7, 8, 9, 10 and 13 |
| 2024 | [№ ЗМФ-1780 of 20 December 2024](https://www.ciela.net/svobodna-zona-darjaven-vestnik/issue/7251/unofficial) | issue 109 of 28 December 2024 | main form, Appendices 2, 3, 5, 10 and 13 |
| 2025 | [№ ЗМФ-1209 of 18 December 2025](https://www.ciela.net/svobodna-zona-darjaven-vestnik/issue/7506/unofficial) | issue 114 of 24 December 2025 | main form, Appendices 2, 5, 6, 10 and 13 |
| 2026 | [№ ЗМФ-1267 of 14 December 2026](https://www.ciela.net/svobodna-zona-darjaven-vestnik/issue/7707/unofficial) | issue 116 of 23 December 2026 | main form, Appendices 3, 5, 7, 8, 10, 11 and 13 |

- The links open a free copy of the orders, without the forms. The PDF of the same issue is on the [site of the State Gazette](https://dv.parliament.bg/DVWeb/broeveList.faces). [NAP's page](https://nra.bg/wps/portal/nra/documents/documents_priority/0db5e77f-4b35-419e-85ce-99927af497fb) has the newest form.
- The orders give numbers: 2001 is the main form, 2011 Appendix 1, 2021 Appendix 2, 2031 Appendix 3, 2041 Appendix 4, 2051 Appendix 5, 2061 Appendix 6, 2071 Appendix 7, 2081 Appendix 8, 2091 Appendix 9, 2010 Appendix 10, 2020 Appendix 11, 2030 Appendix 12 and 2013 Appendix 13. The orders for 2023 and 2026 also name 2001в, which isn't in the list of parts that the form for 2025 prints.
- A search through all 118 issues of 2026 found no other order about this form. So for 2026 Appendices 1, 2, 4, 6, 9 and 12 should be the ones of 2025. This follows from the orders, NAP doesn't say it. On 31 December 2026 its site still showed Appendices 1, 4, 6 and 9 for 2025.

## Not found or not settled

- NAP has published the form for 2026. Compared with the app on 31 December 2026: Part IV of the main form with its limits and the example for rounding, table 2 of Appendix 5, the columns of Parts I and III of Appendix 8 with their codes, and the words that the rules quote. Still to compare: Appendices 10 and 11, which are new for 2026, and the rest of the instructions of Appendix 8.
- The full texts of newer NAP rulings on kik-info.com are for subscribers. Only their public summaries were read, and the notes say so.
- NAP's position on the treaty with Russia (see the treaties page) was not found.

## Checking again

Laws change several times a year. lex.bg and nra.bg open only in a normal browser. Save a page as text, then run `python3 tools/check_quotes.py law.txt law_old.txt` for the quotes in the rules. The second file is the law with the wording of the past years.
