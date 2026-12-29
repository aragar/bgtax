"""The tests don't depend on the day they run: for them the invented years are over."""
from datetime import datetime

import pytest
from hypothesis import settings

from bgtax import cli


@pytest.fixture(autouse=True)
def after_the_year(monkeypatch):
    monkeypatch.setattr(cli, "now", lambda: datetime(2027, 3, 1))


# quick: the same returns each time (derandomize), so that a push doesn't fail by chance. deadline=None: no time limit for one
# return, because a busy computer is slow. database=None: no files of its own in the folder.
settings.register_profile("quick", max_examples=200, derandomize=True, deadline=None, database=None)
settings.register_profile("long", max_examples=5000, deadline=None, database=None)
settings.load_profile("quick")
