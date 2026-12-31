"""The exchange rates that come with the app, compared with what the BNB published."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from bgtax.rates import MissingRate, Rates


@pytest.fixture(scope="module")
def official():
    return Rates.official()


@pytest.mark.parametrize("day, units, currency, leva", [
    (date(2025, 12, 30), 1, "USD", "1.66355"), (date(2025, 2, 28), 1, "USD", "1.87862"), (date(2021, 11, 26), 1, "GBP", "2.31131"), (date(2019, 6, 10), 10, "PLN", "4.58695"), (date(2015, 6, 10), 1000, "HUF", "6.26327"),
    (date(2022, 6, 10), 100, "JPY", "1.38036"), (date(2022, 12, 1), 10, "TRY", "1.00413"), (date(2022, 12, 2), 100, "TRY", "9.95881")])
def test_leva_until_2025_as_the_bnb_published_them(official, day, units, currency, leva):
    assert abs(official.convert(Decimal(units), currency, day, "BGN") - Decimal(leva)) < Decimal("1e-20")


@pytest.mark.parametrize("day, before", [(date(2025, 3, 3), date(2025, 2, 28)), (date(2025, 5, 6), date(2025, 5, 5)), (date(2021, 11, 29), date(2021, 11, 26)), (date(2026, 3, 3), date(2026, 3, 2)), (date(2026, 12, 28), date(2026, 12, 23))])
def test_the_rate_before_counts_when_the_bnb_published_none(official, day, before):
    """Mostly Bulgarian holidays, when the European Central Bank has a rate and the BNB doesn't."""
    assert ("USD", day) not in official.eur and official.convert(Decimal(1), "USD", day, "EUR") == official.convert(Decimal(1), "USD", before, "EUR")


def test_the_first_euro_rate_of_the_bnb(official):
    """It published the rate of 31 December 2025 on 1 January, and nothing on the 2nd."""
    assert all(1 / official.convert(Decimal(1), "USD", date(2026, 1, d), "EUR") == Decimal("1.175") for d in (1, 2))


def test_the_rates_of_2026_go_to_its_last_day(official):
    """As the BNB published them for 30 and 31 December."""
    assert official.until >= date(2026, 12, 31)
    for day, currency, per_euro in ((30, "USD", "1.0597"), (30, "GBP", "0.83448"), (31, "USD", "1.0585"), (31, "GBP", "0.83300"), (31, "JPY", "172.11")):
        assert official.eur[currency, date(2026, 12, day)] == 1 / Decimal(per_euro)


def test_an_empty_row_at_the_end_is_not_a_day_without_a_rate(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "rates.csv").write_text("date,USD\n2031-05-19,1.25\n2031-05-20,\n")
    monkeypatch.setattr("bgtax.rates.files", lambda name: tmp_path)
    assert Rates.official().until == date(2031, 5, 19)


def test_a_rate_that_is_not_out_yet_is_never_guessed(official):
    assert official.convert(Decimal(10), "USD", official.until, "EUR") > 0
    with pytest.raises(MissingRate, match="Update the app"):
        official.convert(Decimal(10), "USD", official.until + timedelta(days=1), "EUR")


def test_no_day_is_missing_in_the_table(official):
    days = {d for _, d in official.eur}
    for cur in ("USD", "PLN"):
        d = date(2015, 1, 7)
        while d <= official.until:
            assert official.convert(Decimal(1), cur, d, "EUR")
            d += timedelta(days=1)
    assert len(days) > 2900
