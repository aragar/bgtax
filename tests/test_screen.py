"""Invented data only."""
import http.client
import re
import threading
from urllib.parse import urlencode

import pytest

from bgtax import cli, screen


@pytest.fixture
def site(tmp_path):
    (tmp_path / "profile.toml").write_text('year = 2026\nopening_purchases = "p.csv"\nemployment = {}\n[[manual_income]]\nplatform = "<b>P2P</b>"\ncode = 603\namount = "1000"\n'
                                           'currency = "EUR"\nsource = "s"\n[[manual_income]]\nplatform = "F"\ncode = "fund"\namount = "1000"\ncurrency = "EUR"\nsource = "s"\n')
    (tmp_path / "p.csv").write_text("symbol,acquired,quantity,cost,currency,source\nAMUNDI,2022-06-15,5,50,EUR,typed\n")
    case = cli.load(tmp_path, tmp_path / "profile.toml")
    server, address = screen.server(case, tmp_path / "out")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, path = re.match(r"http://(.*?)(/.*)", address).groups()

    def ask(form=None, path=path, **headers):
        c = http.client.HTTPConnection(host)
        body = urlencode(form) if form else None
        c.request("POST" if form else "GET", path, body, {"Content-Type": "application/x-www-form-urlencoded"} | headers if form else headers)
        r = c.getresponse()
        return r.status, r.read().decode()
    ask.address = address
    yield ask, tmp_path
    server.shutdown()
    server.server_close()


def test_settling_choosing_and_saving(site):
    ask, folder = site
    page = ask()[1]
    assert ">190 EUR<" in page.replace(".00", "") and "1 left to settle" in page and "<b>P2P" not in page
    q = re.search(r"name='id' value='(\w+)'", page).group(1)
    assert ask({"action": "settle", "id": q, "note": "checked <i>"})[0] == 303
    assert ask({"action": "choice", "name": "fund_income", "value": "8141"})[0] == 303
    page = ask()[1]
    assert "Everything is settled" in page and "checked &lt;i&gt;" in page
    ask({"action": "write"})
    assert "Saved to" in ask()[1]
    saved = (folder / "out" / "2027" / "Чернова 2026.html").read_text("utf-8")
    assert "<form" not in saved and "checked &lt;i&gt;" in saved
    assert len(cli.load(folder, folder / "profile.toml").draft().questions) == 0      # kept for the next run


def test_nothing_is_overwritten_unless_asked(site):
    ask, folder = site
    ask({"action": "write"})
    ask({"action": "write"})
    assert "Not done" in ask()[1]
    ask({"action": "write", "replace": "on"})
    assert "Saved to" in ask()[1]


def test_others_cannot_reach_it(site):
    ask, _ = site
    form = {"action": "choice", "name": "fund_income", "value": "8141"}
    assert ask(path="/")[0] == 404 and ask(Host="evil.example")[0] == 404
    assert ask(form, Origin="https://evil.example")[0] == 404


def test_unknown_change_is_refused(site):
    ask, folder = site
    ask({"action": "choice", "name": "fund_income", "value": "x"})
    assert "Not done" in ask()[1] and not (folder / "review.json").exists()
