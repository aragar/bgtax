# Sample statements

One folder per document type, named as in `profile.toml`. Each known layout is two files:

- `NN-name.txt`: the text of the statement, as the app takes it from the PDF or Word file.
- `NN-name.json`: what the app must read from it.

**Everything is invented:** amounts, dates, securities and names. Never start from a real statement and change its details, because something always slips through. Copy only the wording of the labels and the order of the lines.

## The expected result

Work it out by hand from the text. Don't copy what the app gives.

- `layout`: what is special about it, in a few words. `year`: the income year.
- `trades`, `lots`, `income`, `gains`, `dividends`, `holdings`, `splits`, `names`: every record, with the fields from `src/bgtax/model.py`. Leave out a field that keeps its default there. A field without a default is always written, also when it is empty (`"isin": ""`) or zero (`"tax": "0"`). Leave out `seq`, `row`, and `source` unless it says more than the file (`"sample.txt, O-1"`).
- Numbers are text in their shortest form: `"0.5"`, not `0.5` or `"0.50"`. Dates are `"2026-06-01"`.
- `questions` and `notes`: each one in order, with its `topic` and words that its text must hold (`says`). Add the word before a number (`"charged 0.25 EUR"`), or a wrong sign goes unnoticed.
- For a layout that must be refused, only `refused`, with a part of the message. Its number starts at 90.
- `lists_owned`: the platform, if the statement lists the shares owned on 31 December. `covered`: platform and year, if one statement shows the trades of several years.

Leave out a list that has no records. The test compares the whole result, so a record that is missing or too many makes it fail.

## Adding a layout

Add the two files. Give every column its heading and a different figure, so that reading the wrong column shows. `tests/test_statements.py` finds them by itself. A reading fault that is fixed adds its layout here.

`python tests/samples.py` lists all known layouts.
