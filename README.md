# bgtax

Your broker and lending platform statements in, a draft of your Bulgarian yearly tax return out (годишна данъчна декларация по чл. 50 от ЗДДФЛ).

![On the left, an invented iuvo statement. On the right, the draft: interest 104.00 under code 603, the sale of loans under code 508 with the 10% for costs on a line of its own, and the tax](docs/example.svg)

- **It stays with you.** The app runs on your own computer, uploads nothing and doesn't use AI.
- **It shows why.** Every figure comes with its document, a short reason and a quote from the law.
- **It doesn't guess.** What it can't prove becomes a question for you. A tax exemption it can't prove counts as taxable until you say otherwise, and the draft shows the total both ways.

> **This is not tax advice.** It's an early version. Compare the draft with the official form before you file. You are responsible for what you send.

## What it reads

Interactive Brokers (PDF or CSV), Revolut (Securities, Flexible Cash and crypto), Trading 212, eToro, Mintos, iuvo, Bondora Go & Grow, Robocash, Lendermarket, PeerBerry, Crowdestor, Debitum and Amundi employee plans, and your employer's certificate (служебна бележка) for your salary. You can type in other income yourself. [Which files exactly](docs/usage.md#what-it-reads)

## Start

A version without typing commands is [on its way](https://github.com/aragar/bgtax/issues/51). Until then:

1. Install [Python](https://www.python.org/downloads/) 3.11 or newer. On Windows, tick "Add python.exe to PATH".
2. [Download the app](https://github.com/aragar/bgtax/archive/refs/heads/main.zip) and unpack it.
3. Open a terminal in the unpacked folder and run `pip install .` On a Mac or Linux, first run `python3 -m venv .venv` and then `. .venv/bin/activate`.
4. Put your statements in one folder. Add a text file named `profile.toml` that says what each one is:

   ```toml
   year = 2026

   [[documents]]
   type = "iuvo"
   file = "iuvo.pdf"
   ```

5. Run `bgtax "path/to/statements" --out "path/to/results" --review`

The draft opens in your browser. Answer its questions, then save the draft and the workbooks. Your statements are never changed, and existing results are kept unless you ask to replace them.

If you bought or sold in another currency, or own shares from earlier years, the file needs a few more lines. [All settings](docs/usage.md)

## Help

Something is wrong or missing? [Tell us](https://github.com/aragar/bgtax/issues/new/choose), but never post a real statement. [How to help](CONTRIBUTING.md) is for everyone, [AGENTS.md](AGENTS.md) is for people and AI assistants who change the code.

Free to use, change and share, without any warranty: [MIT](LICENSE).
