# Sample statements

One folder per document type, named as in `profile.toml`. Each known layout is two files:

- `NN-name.txt`: the text of the statement, as the app takes it from the PDF or Word file.
- `NN-name.json`: what the app must read from it.

**Everything is invented:** amounts, dates, securities and names. Never start from a real statement and change its details, because something always slips through. Copy only the wording of the labels and the order of the lines.

## The expected result

Work it out by hand from the text. Don't copy what the app gives.

- `layout`: what is special about it, in a few words. `year`: the income year.
- `trades`, `lots`, `income`, `gains`, `dividends`, `holdings`, `splits`, `names`: every record, with every field that is not empty. The fields are those in `src/bgtax/model.py`.
- `questions` and `notes`: each one in order, with its `topic` and words that its text must hold (`says`).
- For a layout that must be refused, only `refused`, with a part of the message. Its number starts at 90.

A list that is empty can be left out. The test compares the whole result, so a record that is missing or too many makes it fail.

## Adding a layout

Add the two files. `tests/test_statements.py` finds them by itself. A reading fault that is fixed adds its layout here.

`python tests/samples.py` lists all known layouts.
