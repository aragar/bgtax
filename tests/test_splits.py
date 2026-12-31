"""A split of shares that are at two brokers, or whose purchase was typed in. All figures are invented and worked out by hand in the comments."""
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from itertools import permutations

import pytest

import samples
from bgtax import cli, copies, history
from bgtax.model import Records
from bgtax.readers import revolut
from test_engine_details import APRIL, ISIN, MAY, lot, run, split, texts, trade

A, B = (dict(platform=x) for x in "AB")
JUNE = date(2026, 6, 1)


def at(who, before, after, day=APRIL, new_for=2, **other):
    """The split that these brokers show, for the shares that they hold."""
    return replace(split(day, new_for, before=before, after=after, **other), platforms=tuple(who), source=f"{who}.pdf")


def sold(r):
    return sum(s.cost for s in r.sales), sum(x["quantity"] for x in r.purchases_left)


def both(b=10):
    return [trade(10, -1000, **A), trade(b, -100 * b, **B)]


@pytest.mark.parametrize("shares, found", [(10, [at("A", 10, 20)]), (10, [at("AB", 20, 40)]), (5, [at("AB", 15, 30)]), (10, [at("", 10, 20)])])
def test_a_split_covers_the_shares_at_every_broker(shares, found):
    """Each share cost 100, so half of one costs 50 and 10 of them 500."""
    r = run(trades=[*both(shares), trade(-10, 900, MAY, **B)], splits=found)
    assert sold(r) == (500, 2 * (10 + shares) - 10)


def test_the_app_says_that_it_also_splits_shares_at_another_broker():
    r = run(trades=both(), splits=[at("A", 10, 20)])
    assert texts(r, "split") == ["TST, split 2 for 1 on 2026-04-01: A.pdf shows it for 10 shares, but 20 are on file, 10 of them at B. A split covers every share, so the draft splits all of them. "
                                 "Check that no sale is missing and that nothing is on file twice."]
    assert not texts(run(trades=both(), splits=[at("AB", 20, 40)]), "split")
    assert not texts(run(trades=both(), splits=[at("A", 20, 40)]), "split")             # B's shares were moved to A
    assert not texts(run(trades=[*both(), trade(-10, 900, **B)], splits=[at("A", 10, 20)]), "split")
    assert not texts(run(trades=both(), splits=[split()]), "split")                     # nobody knows whose shares these are
    r = run(trades=[*both(), trade(-4, 900, platform="C")], splits=[at("A", 10, 20)])
    assert "10 shares, but 16 are on file, 10 of them at B. A split" in texts(r, "split")[0]


def test_what_is_left_after_a_split_counts_at_the_next_one():
    """3 new for 2 old: 5 become 7 and cash for half a share. Then 7 become 14. The names can change, and 2 of the 7 typed in were sold before. The 4 at B become 6 and 12."""
    new, last = ("DE000TEST009", "NEW"), ("DE000TEST010", "LAST")
    r = run(lots=[lot(7, 70)], trades=[trade(-2, 30, **A), trade(4, -80, **B)], splits=[at("A", 5, 7, new_for=3, old_for=2, new=new), at("A", 7, 14, day=MAY, old=new, new=last)])
    assert {x["symbol"] for x in r.purchases_left} == {"LAST"} and sold(r)[1] == 26
    assert ["typed in" in t for t in texts(r, "split")] == [False, False] and "7 shares, but 13 are on file, 6 of them at B. A split" in texts(r, "split")[1]


def test_the_purchases_add_up_after_a_fraction_was_paid_in_cash():
    """3 new for 2 old: 3 shares would be 4.5, but 4 arrive. A third of 4 can't be written down, so one purchase gets the rest."""
    r = run(lots=[lot(1, 10, date(2020 + n, 1, 2)) for n in range(3)], splits=[at("A", 3, 4, new_for=3, old_for=2)])
    assert sum(x["quantity"] for x in r.purchases_left) == 4


def test_a_purchase_that_a_split_used_up_is_not_saved():
    """1 new for 3 old: the only share becomes a third of one, which the broker pays in cash. A share bought after that stays."""
    gone = at("A", 1, 0, new_for=1, old_for=3)
    assert run(lots=[lot(1, 10)], splits=[gone]).purchases_left == []
    assert [(x["quantity"], x["cost"]) for x in run(lots=[lot(1, 10)], trades=[trade(2, -50, MAY, **A)], splits=[gone]).purchases_left] == [(2, 50)]


def test_a_list_with_a_purchase_that_has_no_shares(tmp_path):
    """Older versions saved such a line. A price without shares is a mistake that only the person can correct."""
    file = tmp_path / "Покупки за 2026.csv"
    write = lambda *lines: file.write_text("\n".join(["symbol,acquired,quantity,cost,currency,deductible", *lines]), "utf-8")
    write("TST,2025-02-03,0,0.00,EUR,0", "TST,2025-03-03,5,50,EUR,50")
    _, _, (_, _, saved) = cli.purchases(file, 2026)
    assert [x.quantity for x in saved] == [5] and [x["quantity"] for x in run(lots=saved).purchases_left] == [5]
    write("TST,2025-02-03,0,30.00,EUR,30")
    with pytest.raises(ValueError, match="the purchase of TST on 2025-02-03 has 0 shares"):
        cli.purchases(file, 2026)


def test_a_fraction_paid_in_cash_at_one_of_two_brokers():
    """3 new for 2 old. 5 shares at A would be 7.5, but 7 arrive. With 7.5 at B that is 14.5 of 15, which keep 145 of the 150 paid."""
    r = run(trades=[trade(5, -75, **A), trade(5, -75, **B)], splits=[at("A", 5, 7, new_for=3, old_for=2)])
    assert [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(D("7.25"), D("72.50"))] * 2
    r = run(trades=[trade(3, -75, **A)], splits=[at("A", 5, 7, new_for=3, old_for=2)])          # 2 purchases are missing, so nothing is known about the fraction
    assert [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(D("4.5"), 75)]


# Purchases that you typed in

def test_a_typed_purchase_next_to_one_on_file():
    """20 typed in after the split and 5 bought before it: 20 + 10 = 30 shares for 1500, so 6 cost 300."""
    r = run(lots=[lot(20, 1000)], trades=[trade(5, -500, **A), trade(-6, 900, MAY, **A)], splits=[at("A", 15, 30)])
    assert sold(r) == (300, 24)
    assert texts(r, "split")[0].startswith("TST, split 2 for 1 on 2026-04-01: the purchases that you typed in add up to the number of shares after the split, so the draft doesn't split them again.")
    r = run(lots=[lot(10, 1000)], trades=[trade(5, -500, **A), trade(-6, 900, MAY, **A)], splits=[at("A", 15, 30)])          # typed in as they were
    assert sold(r) == (300, 24) and not texts(r, "split")


@pytest.mark.parametrize("typed", [10, 20])
def test_a_typed_purchase_at_the_broker_with_the_split(typed):
    """10 at A, typed in before or after the split, of which 2 are sold. 5 more at B: 16 + 10 shares."""
    r = run(lots=[lot(typed, 1000)], trades=[trade(-2, 300, **A), trade(5, -500, **B)], splits=[at("A", 8, 16)])
    assert sold(r)[1] == 26 and "as the number from before" not in str(texts(r, "split"))


def test_a_sale_before_the_split_of_a_purchase_typed_in_after_it():
    """20 new shares for 1000 were 10 old ones, so the 2 sold in March cost 200."""
    r = run(lots=[lot(20, 1000)], trades=[trade(-2, 300, **A)], splits=[at("A", 8, 16)])
    assert sold(r) == (200, 16)


@pytest.mark.parametrize("names", [[(ISIN, "TST")] * 3, [(ISIN, "TST"), ("DE000TEST009", "NEW"), ("DE000TEST010", "LAST")]])
@pytest.mark.parametrize("typed, done", [(10, 0), (20, 1), (60, 2)])
def test_a_purchase_typed_in_between_two_splits(typed, done, names):
    """10 shares become 20 and then 60. 6 of the 60 cost a tenth of the 1000."""
    first, new, last = names
    r = run(lots=[lot(typed, 1000)], trades=[trade(-6, 900, JUNE, **A, isin=last[0], symbol=last[1])], splits=[at("A", 10, 20, new=new), at("A", 20, 60, day=MAY, new_for=3, old=new, new=last)])
    assert sold(r) == (100, 54) and len(texts(r, "split")) == done


def test_typed_purchases_and_others_moved_to_one_broker():
    assert not texts(run(lots=[lot(10, 1000)], trades=[trade(10, -1000, **B)], splits=[at("A", 20, 40)]), "split")


def test_a_purchase_after_the_first_split_is_not_changed_by_it():
    """10 bought before and 12 in between, both typed in after both splits: 60 and 36. The brokers count 20 + 12 before the second one."""
    r = run(lots=[lot(60, 1000), lot(36, 920, date(2026, 4, 15))], splits=[at("A", 10, 20), at("A", 32, 96, day=MAY, new_for=3)])
    assert [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(60, 1000), (36, 920)] and len(texts(r, "split")) == 2
    r = run(trades=[trade(10, -1000, **A)], lots=[lot(36, 920, date(2026, 4, 15))], splits=[at("A", 10, 20), at("A", 32, 96, day=MAY, new_for=3)])
    assert [x["quantity"] for x in r.purchases_left] == [60, 36] and [t[:35] for t in texts(r, "split")] == ["TST, split 3 for 1 on 2026-05-04: t"]


def test_typed_purchases_that_fit_no_number_are_a_question():
    split_of = lambda n, before: texts(run(lots=[lot(n, 1000)], splits=[at("A", before, 2 * before)]), "split")
    assert "12 are on file. A split covers every share, so the draft splits all of them. It takes the purchases that you typed in as the number from before the split. Check" in split_of(12, 10)[0]
    assert split_of(12, 15)[0].endswith("shows it for 15 shares, but 12 are on file. The draft takes the purchases that you typed in as the number from before the split. Check them, and if a purchase or a sale is missing.")
    late = run(lots=[lot(12, 1000, MAY)], splits=[at("A", 10, 20)])
    assert not texts(late, "split") and late.purchases_left[0]["quantity"] == 12


def test_the_list_that_the_app_saved_is_in_the_shares_of_its_day():
    """20 shares are on the list, 10 of them at another broker. That is also their number at A after the split, but they aren't new shares."""
    r = run(lots=[lot(20, 2000, deductible=D(2000), deductible_currency="EUR")], trades=[trade(-10, 900, MAY, **A)], splits=[at("A", 10, 20)])
    assert sold(r) == (500, 30) and "10 shares, but 20 are on file. A split covers every share" in texts(r, "split")[0]


def test_a_number_that_does_not_cover_an_earlier_sale_does_not_fit():
    """As new shares the 16 would have been 8, but 10 were sold before the split. So they are old ones, and 6 for 60 are left."""
    r = run(lots=[lot(16, 160)], trades=[trade(-10, 300, **A), trade(3, -90, date(2026, 3, 5), **A)], splits=[at("A", 3, 6)])
    assert sold(r) == (100, 18) and texts(r, "split")


def test_a_split_in_two_files_is_in_the_plural():
    """A and B show it for 20 shares, and 5 more are at C, so 25 are on file. Or 20 were typed in, and one file starts too late."""
    two = replace(at("AB", 20, 40), source="A.pdf, B.pdf")
    [text] = texts(run(trades=[*both(), trade(5, -500, platform="C", source="c.pdf")], splits=[two]), "split")
    assert "A.pdf, B.pdf show it for 20 shares, but 25 are on file, 5 of them at C." in text
    [text] = texts(run(lots=[lot(12, 1200)], splits=[two]), "split")
    assert "A.pdf, B.pdf show it for 20 shares, but 12 are on file." in text
    [text] = texts(run(lots=[lot(12, 1200)], splits=[replace(two, counted=False)]), "split")
    assert "A.pdf, B.pdf start too late to show for how many shares." in text
    found, _ = merged([trade(10, -1000, **A), trade(4, -200, APRIL, platform="C", source="c.pdf")], [replace(two, day=BEFORE)])
    assert "which only A.pdf, B.pdf show. The draft" in texts(found, "split")[0]


def test_shares_sold_at_another_broker_are_not_there_for_the_split():
    """10 typed in and 5 of them sold at B, so A can't have had 10. A purchase is missing."""
    r = run(lots=[lot(10, 1000)], trades=[trade(-5, 600, **B)], splits=[at("A", 10, 20)])
    assert "shows it for 10 shares, but 5 are on file" in texts(r, "split")[0]


def test_a_sale_leaves_the_purchases_at_another_broker_on_the_list():
    """10 for 100 at A, then 10 for 500 at B, which sells 4 of them. The tax takes 4 of 20 for 600, so 120. The list keeps all 10 at A, and 6 at B."""
    r = run(trades=[trade(10, -100, **A), trade(10, -500, APRIL, **B), trade(-4, 900, MAY, **B)])
    assert sold(r)[0] == 120 and [(x["quantity"], x["cost"]) for x in r.purchases_left] == [(10, 100), (6, 300)] and not texts(r, "broker")
    typed = run(lots=[lot(10, 100)], trades=[trade(10, -500, APRIL, **B), trade(-4, 900, MAY, **B)])            # nobody said where these were, which only matters for the list
    assert [(x["quantity"], x["cost"]) for x in typed.purchases_left] == [(6, 60), (10, 500)] and not texts(typed, "broker")


@pytest.mark.parametrize("choice, cost", [("average", 240), ("fifo", 200)])
def test_typed_purchases_next_to_a_broker_that_bought_and_sold_its_own(choice, cost):
    """4 and 6 typed in for 10 each. A buys 9 and B 6 for 20 each, B sells 6, a split makes the 9 at A 27, and A sells these. The typed ones are 19 - 9 on that day, so they are from before the split.
    Average: 25 cost 400, so the 6 cost 96 and 19 for 304 are left. 27 of their 57 new ones cost 144, together 240.
    Oldest first: the 6 cost 60. Then 4 typed ones for 40 and 5 of A for 100, together 200."""
    r = run({"lots": choice}, lots=[lot(4, 40, date(2023, 4, 5)), lot(6, 60, date(2023, 7, 5))], splits=[at("A", 9, 27, new_for=3)],
            trades=[trade(9, -180, date(2026, 1, 3), **A), trade(6, -120, date(2026, 2, 3), **B), trade(-6, 150, date(2026, 3, 3), **B), trade(-27, 540, JUNE, **A)])
    assert sold(r) == (cost, 30) and "19 are on file" in texts(r, "split")[0]


def test_thirds_of_a_share_before_a_split():
    """40 and 5 shares for 400 and 100, typed in after a split of 3 for 1, were 15 old ones. 3 sold before it cost 100. 36 new ones are left: 31 of the first for 310, and the 5."""
    r = run(lots=[lot(40, 400), lot(5, 100, date(2020, 1, 3))], trades=[trade(-3, 900, **A)], splits=[at("A", 12, 36, new_for=3)])
    assert round(sold(r)[0], 9) == 100 and sold(r)[1] == 36 and sum(x["cost"] for x in r.purchases_left) == 410


def test_two_securities_with_splits_do_not_mix():
    other = dict(symbol="OTH", isin="DE000TEST002")
    r = run(lots=[lot(20, 1000), lot(9, 90, **other)], trades=[trade(-1, 10, symbol="GONE", isin="DE000TEST003")], splits=[at("A", 10, 20), at("A", 9, 27, new_for=3, old=(other["isin"], "OTH"), new=("DE000TEST009", "NEW"))])
    assert sorted((x["symbol"], x["quantity"]) for x in r.purchases_left) == [("NEW", 27), ("TST", 20)]


# The same split in two statements

# A and C don't print the ISIN, so you have said which share theirs is.
KEY = history.Securities(Records(trades=[trade(1, -1)], splits=[at(p, 10, 20, old=("", "TST"), new=("", "TST")) for p in "AC"]), {(f"TST at {p}", ISIN): True for p in "AC"})


@pytest.mark.parametrize("order", permutations([at("A", 10, 20), at("B", 5, 10, day=date(2026, 4, 3)), at("C", 12, 24, day=date(2026, 4, 11), old=("", "TST"), new=("", "TST"))]))
def test_brokers_that_book_a_split_on_different_days(order):
    (found,), asked = copies.split([("", s) for s in order], KEY)
    assert (found.day, found.before, found.after, found.platforms, found.new, found.source) == (APRIL, 27, 54, ("A", "B", "C"), (ISIN, "TST"), "A.pdf, B.pdf, C.pdf") and not asked


def test_the_isin_comes_from_the_broker_that_prints_it():
    named = at("B", 5, 10, day=date(2026, 4, 2), new=("DE000TEST009", "NEW"))
    (found,), _ = copies.split([("", at("A", 10, 20, old=("", "TST"), new=("", "TST"))), ("", named)], KEY)
    assert (found.day, found.old, found.new) == (APRIL, named.old, named.new)


def test_two_brokers_with_the_same_number_of_shares():
    (found,), _ = copies.split([("", at("A", 10, 20)), ("", at("B", 10, 20))], KEY)
    assert (found.before, found.after) == (20, 40)


def test_a_file_that_starts_late_does_not_count_all_shares():
    """It shows 4 of the 15 that were split. A file with all of them counts instead, and with another broker the sum is a part too."""
    late = replace(at("A", 4, 8), counted=False)
    (found,), _ = copies.split([("", late), ("", at("A", 15, 30))], KEY)
    assert (found.before, found.after, found.counted) == (15, 30, True)
    (found,), _ = copies.split([("", at("A", 10, 20)), ("", replace(late, platforms=("B",)))], KEY)
    assert (found.before, found.after, found.counted) == (14, 28, False)


def test_the_split_that_another_broker_shows_is_the_one_with_its_ratio_or_the_nearest():
    joined = lambda *second: [s.before for s in copies.split([("", at("A", 10, 20)), ("", at("A", 20, *second)), ("", at("B", 5, 10, day=date(2026, 4, 9)))], KEY)[0]]
    assert joined(60, date(2026, 4, 8), 3) == [15, 20] and joined(40, date(2026, 4, 8)) == [10, 25]


def test_two_real_splits_stay_two():
    for second in (at("A", 20, 40, day=date(2026, 4, 3)), at("B", 5, 10, day=date(2026, 4, 12)), at("B", 5, 10, old=("DE000TEST002", "OTH"), new=("DE000TEST002", "OTH")), split(date(2026, 4, 3))):
        assert len(copies.split([("", at("A", 10, 20)), ("", second)], KEY)[0]) == 2


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0)])
def test_two_ratios_for_one_split_are_a_question(order):
    """The later one joins the split with its own ratio."""
    given = [at("A", 10, 20), at("B", 5, 15, day=date(2026, 4, 2), new_for=3), at("C", 4, 12, day=date(2026, 4, 3), new_for=3)]
    (found,), asked = copies.split([("", given[n]) for n in order], KEY)
    assert (found.new_for, found.before, found.after) == (2, 19, 38)
    assert asked[0].text == "A.pdf shows a split of TST, 2 for 1, after the close of 2026-04-01, but B.pdf shows 3 for 1 after the close of 2026-04-02. The draft uses 2 for 1 for all shares, because a split looks bigger than it was if the file lacks an older purchase. Check which one is right."


@pytest.mark.parametrize("order", permutations(range(3)))
def test_two_ratios_in_two_accounts_of_one_broker(order):
    """12 more are 2 for 1 of 12, but 5 for 2 if the file knows only 8 of them. Broker B booked the split a day before, for 5 shares. All 25 are split 2 for 1, also if its row comes first."""
    given = [replace(at("A", 12, 24), source="one.pdf"), replace(at("A", 8, 20, new_for=5, old_for=2), source="two.pdf"), at("B", 5, 10, day=date(2026, 3, 31))]
    (found,), asked = copies.split([("", given[n]) for n in order], KEY)
    assert (found.new_for, found.old_for, found.before, found.after, found.platforms) == (2, 1, 25, 50, ("B", "A"))
    assert [q.text for q in asked] == ["one.pdf shows a split of TST, 2 for 1, after the close of 2026-04-01, but two.pdf shows 5 for 2 after the close of 2026-04-01. "
                                       "The draft uses 2 for 1 for all shares, because a split looks bigger than it was if the file lacks an older purchase. Check which one is right."]


def test_the_smaller_of_two_ratios_counts_also_if_it_is_from_fewer_shares():
    """In a reverse split it's the one that takes away the smaller part: 1 for 2 and not 1 for 4."""
    for low, high in ((at("A", 10, 15, new_for=3, old_for=2), at("A", 20, 40)), (at("A", 10, 5, new_for=1, old_for=2), at("A", 20, 5, new_for=1, old_for=4))):
        (found,), asked = copies.split([("", replace(high, source="high.pdf")), ("", replace(low, source="low.pdf"))], KEY)
        assert (found.new_for / found.old_for, found.before, found.after) == (low.new_for / low.old_for, 30, 30 * low.new_for / low.old_for) and len(asked) == 1


@pytest.mark.parametrize("order", [1, -1])
def test_a_ratio_that_looks_smaller_because_a_part_of_a_share_was_paid_in_cash(order):
    """3 for 2: 10 became 15. The other 5 became 7 and cash for half a share, which looks like 7 for 5."""
    few, many = replace(at("A", 5, 7, new_for=7, old_for=5), source="few.pdf"), replace(at("A", 10, 15, new_for=3, old_for=2), source="many.pdf")
    (found,), (asked,) = copies.split([("", few), ("", many)][::order], KEY)
    assert (found.new_for, found.old_for, found.before, found.after) == (3, 2, 15, 22) and "uses 3 for 2 for all shares, because it also fits few.pdf if a part of a share was paid in cash. Check" in asked.text


@pytest.mark.parametrize("low, high", [
    (at("A", 2, 3, new_for=3, old_for=2), at("A", 8, 13, new_for=13, old_for=8)),              # 2 would be 3.25, but nobody splits 13 for 8
    (at("A", 3, 2, new_for=2, old_for=3), at("A", 10, 5, new_for=1, old_for=2)),                # 3 would be 1.5, less than the 2 there are
    (at("A", 5, 7, new_for=7, old_for=5), at("A", 10, 20)),                                    # 5 would be 10
    (at("A", 5, D("7.2"), new_for=36, old_for=25), at("A", 10, 15, new_for=3, old_for=2)),       # this account can hold parts of a share
])
def test_a_smaller_ratio_that_no_part_of_a_share_explains(low, high):
    (found,), (asked,) = copies.split([("", replace(low, source="low.pdf")), ("", replace(high, source="high.pdf"))], KEY)
    assert (found.new_for, found.old_for) == (low.new_for, low.old_for) and "lacks an older purchase" in asked.text


@pytest.mark.parametrize("order", permutations(range(3)))
def test_three_ratios_for_one_split(order):
    """3 for 2: A's 25 became 37 and cash for half a share, B's file lacks 12 of its 24, and C's 10 became 15. In pairs, A and B alone would make 37 for 25 of it. 37 + 18 + 15 = 70."""
    given = [at("A", 25, 37, new_for=37, old_for=25), at("B", 12, 24), at("C", 10, 15, new_for=3, old_for=2)]
    (found,), asked = copies.split([("", given[n]) for n in order], KEY)
    assert (found.new_for, found.old_for, found.before, found.after) == (3, 2, 47, 70)
    assert ["also fits A.pdf if a part" in q.text or "lacks an older purchase" in q.text and "B.pdf shows a split of TST, 2 for 1" in q.text for q in asked] == [True, True] and all("The draft uses 3 for 2" in q.text for q in asked)


@pytest.mark.parametrize("names", ["AB", "BA"])
@pytest.mark.parametrize("few, many, lacks, after", [((3, 4), (9, 12), (4, 6, 3, 2), "21.333333333"), ((4, 5), (12, 15), (6, 8, 4, 3), "27.5")])
def test_cash_for_a_part_of_a_share_has_to_explain_every_file(names, few, many, lacks, after):
    """4 for 3: 3 became 4 and 9 became 12. The file of C lacks 2 of its 6. 3 for 2 would also make 4 of the 3 and cash for half a share, but not 12 of the 9. So all 16 become 21 1/3. The same with 5 for 4: 4, 12 and 6 are 22, and become 27.5."""
    ratio = dict(new_for=few[1], old_for=few[0])
    given = [at(names[0], *few, **ratio), at(names[1], *many, **ratio), at("C", lacks[0], lacks[1], new_for=lacks[2], old_for=lacks[3])]
    (found,), (asked,) = copies.split([("", s) for s in given], KEY)
    assert (found.new_for, found.old_for) == (few[1], few[0]) and round(found.after, 9) == D(after) and "lacks an older purchase" in asked.text


@pytest.mark.parametrize("order", [1, -1])
@pytest.mark.parametrize("printed, other, after", [
    (at("A", 10, 25, new_for=5), at("B", 1, 2), 27),                                          # 1 share is 2.5: 2, and cash for the half
    (at("A", 10, 30, new_for=3), at("B", 8, 12, new_for=3, old_for=2), 54),                  # nearer to 1, but only worked out
])
def test_a_ratio_that_a_file_prints_counts(order, printed, other, after):
    if printed.after == 25:
        printed = replace(printed, old_for=D(2))
    (found,), (asked,) = copies.split([("", replace(printed, printed=True)), ("", other)][::order], KEY)
    assert (found.new_for, found.old_for, found.after) == (printed.new_for, printed.old_for, after)
    assert "for all shares, because A.pdf prints that ratio, and the other one is only worked out from the number of shares. Check" in asked.text


def test_two_files_that_print_another_ratio():
    (found,), (asked,) = copies.split([("", replace(at("A", 10, 30, new_for=3), printed=True)), ("", replace(at("B", 8, 16), printed=True))], KEY)
    assert (found.new_for, found.after) == (2, 36) and "because the files print both, and this one is closer to 1" in asked.text


def test_a_part_of_a_share_paid_in_cash_in_a_reverse_split():
    """1 for 10: 10 became 1, and 25 became 2 and cash for half a share. The list keeps those 2."""
    (found,), (asked,) = copies.split([("", at("A", 10, 1, new_for=1, old_for=10)), ("", at("B", 25, 2, new_for=2, old_for=25))], KEY)
    assert (found.new_for, found.old_for, found.before, found.after) == (1, 10, 35, 3) and "it also fits B.pdf if a part of a share was paid in cash" in asked.text


def test_two_splits_in_one_file_stay_two():
    """Another file that shows one of them, with the same ratio or another one, changes nothing."""
    one, two = at("A", 10, 20), at("A", 20, 60, new_for=3)
    count = lambda *found: len(copies.split([*found], KEY)[0])
    assert count(("", one), ("", replace(two, source="b.pdf"))) == 1
    assert count(("", one), ("", two), ("", replace(one, before=D(5), after=D(10), source="b.pdf"))) == 2
    assert count(("", one), ("", two), ("", replace(one, before=D(10), after=D(15), new_for=D(3), old_for=D(2), source="b.pdf"))) == 2
    assert count(("", at("A", 30, 60)), ("", replace(two, source="b.pdf")), ("", replace(at("A", 5, 25, new_for=5), source="b.pdf"))) == 2
    assert count(("1", one), ("1", replace(one, source="copy.pdf")), ("1", replace(two, source="copy.pdf"))) == 2             # the same account twice


def test_splits_of_two_accounts_on_another_day_or_of_another_share_stay_two():
    for other in (dict(day=date(2026, 4, 3)), dict(new=("DE000TEST009", "NEW"))):
        assert len(copies.split([("", at("A", 10, 20)), ("", replace(at("A", 10, 30, new_for=3, **other), source="b.pdf"))], KEY)[0]) == 2


def merged(trades, splits, **other):
    found = history.merge(Records(trades=trades, splits=splits, **other), [], [], None, 2026, None)
    return found, run(trades=found.trades, lots=found.lots, splits=found.splits)


BEFORE = date(2026, 3, 31)


@pytest.mark.parametrize("where", ["A", "C"])
def test_a_trade_on_the_morning_of_a_split_that_another_file_shows_a_day_earlier(where):
    """5 at A for 500, one of them on the day before the split, and 1 more for 100 on its morning. 10 at the other account for 1,000, and there 4 new ones for 200 later that day.
    So 15 become 30, 1 becomes 2, and 4 stay 4. 6 sold in May are the oldest: 3 old ones for 300. The 7 of another share stay 7."""
    apart, other = [at("A", 6, 12), replace(at(where, 10, 20, day=BEFORE), source="b.pdf")], dict(symbol="OTH", isin="DE000TEST002")
    day = replace(trade(1, -100, APRIL, **A), source="A.pdf", symbol="TST1", old_shares=True)
    found, r = merged([replace(trade(7, -70, APRIL, **A), old_shares=True, **other)], apart)
    assert sold(r) == (0, 7) and not texts(found, "split")
    held = [trade(4, -400, **A), trade(1, -100, BEFORE, **A), day, trade(10, -1000, platform=where), trade(4, -200, APRIL, platform=where, source="b.pdf")]
    found, r = merged([*held, trade(-6, 900, MAY, **A)], apart)
    assert [(s.day, s.before, s.after) for s in found.splits] == [(BEFORE, 15, 30)] and [(str(t.quantity), t.symbol) for t in found.trades if t.traded == APRIL] == [("2", "TST1"), ("4", "TST")]
    assert sold(r) == (300, 30) and sum(x["cost"] for x in r.purchases_left) == 1500
    assert texts(found, "split") == ["A.pdf shows 1 TST1 bought on 2026-04-01, before the split of that day. Another file has the split after the close of 2026-03-31, so the draft counts that as 2 new shares. "
                                     "The price stays the same. Check the number of shares."]
    # A sale on that morning is in old shares too: 1 of 5 costs 100, as 2 of 10 do.
    found, r = merged([*held[:2], replace(day, quantity=D(-1), amount=D(150)), held[3]], [at("A", 4, 8), apart[1]])
    assert [(s.before, s.after) for s in found.splits] == [(15, 30)] and [(s.quantity, s.cost) for s in r.sales] == [(2, 100)] and sold(r)[1] == 28 and "1 TST1 sold on" in texts(found, "split")[0]


FRIDAY, MONDAY = date(2026, 4, 10), date(2026, 4, 13)


@pytest.mark.parametrize("booked, traded, source, asks", [
    (BEFORE, APRIL, "b.pdf", 1),
    (BEFORE, APRIL, "A.pdf", 0),                    # its own file has the split, so the trade is in new shares
    (BEFORE, BEFORE, "b.pdf", 0),                   # the split came after the close
    (BEFORE, date(2026, 4, 2), "b.pdf", 0),
    (FRIDAY, MONDAY, "b.pdf", 1),                   # the first day with new shares
    (FRIDAY, date(2026, 4, 14), "b.pdf", 0)])
def test_a_trade_on_the_day_of_a_split_that_its_file_does_not_show(booked, traded, source, asks):
    """10 for 1,000 become 20. 4 more for 200 are new shares for 50 each, or old ones, which would be 8."""
    held, own = [trade(10, -1000, **A), trade(4, -200, traded, platform="C", source=source), trade(3, -30, traded, symbol="OTH", isin="DE000TEST002", source="b.pdf")], [at("A", 10, 20, day=booked)]
    found, r = merged(held, own)
    assert texts(found, "split") == asks * [
        f"b.pdf shows 4 TST bought for 50 EUR each on {traded}. That is the day of a split, 2 for 1, which only A.pdf shows. The draft takes them as new shares. "
        "That is right if the price is the one from after the split. If it isn't, the number of shares is wrong, and the tax can be too. Then work them out by hand."]
    assert sum(x["quantity"] for x in r.purchases_left if x["symbol"] == "TST") == (28 if traded == booked else 24)
    # The trades and the split of one account can be in two files.
    for number, its in (("U1", asks), ("U1, U3", asks), ("U2", 0), ("U2, U1", 0), ("", asks)):
        assert len(texts(merged(held, own, accounts={"A.pdf": "U2", "b.pdf": number})[0], "split")) == its


def test_a_trade_in_old_shares_gets_the_new_isin_and_the_fraction_stays_known():
    """3 new for 2 old. 6 at A are 9. 5 at C are 7 and cash for half a share."""
    new = ("DE000TEST009", "NEW")
    held = [replace(trade(q, -100 * q, day, platform=p), old_shares=day == APRIL) for q, day, p in ((4, date(2026, 1, 5), "A"), (2, APRIL, "A"), (5, date(2026, 1, 6), "C"))]
    found, r = merged(held, [at("A", 6, 9, new_for=3, old_for=2, new=new), at("C", 5, 7, day=BEFORE, new_for=3, old_for=2, new=new)])
    assert [(s.before, s.after) for s in found.splits] == [(9, 13)] and {x["symbol"] for x in r.purchases_left} == {"NEW"} and sold(r)[1] == 16


def test_only_the_split_of_that_day_changes_the_trade():
    """4 at A for 400 became 8 in an older split. 1 more on the morning of the next one makes 9, and they become 27. With the split of the other broker it's still one. A split in June doubles all."""
    held = [trade(4, -400, **A), replace(trade(1, -50, APRIL, **A), old_shares=True)]
    older, own, last = at("A", 4, 8, day=date(2026, 3, 3)), at("A", 9, 27, new_for=3), at("AC", 33, 66, day=JUNE)
    for splits in ([older, own], [own, older]):
        assert sold(merged(held, splits)[1])[1] == 27
        found, r = merged([*held, trade(2, -100, date(2026, 3, 9), platform="C")], [*splits, at("C", 2, 6, day=BEFORE, new_for=3)])
        assert len(found.splits) == 2 and sold(r)[1] == 33
        assert sold(merged([*held, trade(2, -100, date(2026, 3, 9), platform="C")], [last, *splits, at("C", 2, 6, day=BEFORE, new_for=3)])[1])[1] == 66


def test_a_trade_between_the_days_on_which_two_brokers_book_a_split_stays_as_it_is():
    """The day of a booking says nothing about the shares in a trade. 10 at A and 10 at C become 40, and 4 more bought in between are new ones."""
    for day in (APRIL, date(2026, 4, 6)):
        found, r = merged([trade(10, -400, **A), trade(10, -400, platform="C"), trade(4, -80, APRIL, platform="C")], [at("A", 10, 20, day=BEFORE), at("C", 10, 20, day=day)])
        assert len(found.splits) == 1 and sold(r)[1] == 44


@pytest.mark.parametrize("order", permutations(range(3)))
def test_two_accounts_of_one_broker_and_another_broker_on_the_later_day(order):
    given = [at("A", 6, 12), replace(at("A", 10, 20, day=BEFORE), source="two.pdf"), at("C", 10, 20)]
    (found,), asked = copies.split([("", given[n]) for n in order], KEY)
    assert (found.day, found.before, found.after, {*found.platforms}) == (BEFORE, 26, 52, {"A", "C"}) and not asked


def test_the_fraction_that_a_broker_paid_in_cash_stays_known():
    """5 become 7 and cash for half a share at the broker with the right ratio. The other 4 become 6."""
    (found,), _ = copies.split([("", at("A", 5, 7, new_for=3, old_for=2)), ("", replace(at("A", 4, 8), source="b.pdf"))], KEY)
    assert (found.before, found.after) == (9, 13)


def test_a_split_of_an_earlier_year_at_two_brokers():
    """10 at A and 10 at B for 100 each, split in 2025. 10 sold in 2026 cost 500."""
    then = lambda t: replace(t, traded=date(2025, 3, 3), settled=date(2025, 3, 3))
    year = Records(trades=[then(t) for t in both()], splits=[at("A", 10, 20, day=date(2025, 4, 1)), at("B", 10, 20, day=date(2025, 4, 3))], covered=[("A", 2025), ("B", 2025)])
    merged = history.merge(Records(trades=[trade(-10, 900, **B)]), [year], [], None, 2026, None)
    r = run(trades=merged.trades, earlier=merged.earlier, splits=merged.splits)
    assert sold(r) == (500, 30) and len(merged.splits) == 1 and not merged.oversold
    gone = history.merge(Records(), [replace(year, trades=[*year.trades, then(trade(-40, 900, **A))])], [], None, 2026, None)
    assert [t.quantity for t in gone.oversold] == [-20]             # sold before the split, so 20 purchases are missing
    other = history.merge(Records(), [replace(year, splits=[year.splits[0], replace(year.splits[1], new_for=D(3))])], [], None, 2026, None)
    assert "but B.pdf shows 3 for 1" in next(q.text for q in other.questions if q.topic == "split")


def test_purchases_typed_in_after_a_split_of_this_year():
    """20 typed in are 10 old shares. 2 sold last year leave 8, so no purchase is missing."""
    past = Records(trades=[replace(trade(-2, 300, **A), traded=date(2025, 3, 3), settled=date(2025, 3, 3))], covered=[("A", 2025)])
    merged = history.merge(Records(splits=[at("A", 8, 16)], trades=[trade(-4, 900, MAY, **A)]), [past], [("purchases.csv", [lot(20, 1000)], [])], None, 2026, None)
    r = run(lots=merged.lots, trades=merged.trades, earlier=merged.earlier, splits=merged.splits)
    assert sold(r) == (200, 12) and not merged.oversold
    # A reverse split. 4 typed in are 40 old shares. 10 sold last year and 10 this year leave the 20 that became 2.
    past.trades[0] = replace(past.trades[0], quantity=D(-10))
    merged = history.merge(Records(splits=[at("A", 20, 2, new_for=1, old_for=10)], trades=[trade(-10, 900, **A)]), [past], [("purchases.csv", [lot(4, 1000)], [])], None, 2026, None)
    assert not merged.oversold


def test_a_third_of_a_share_does_not_make_a_purchase_missing():
    """10 typed in after a split of 3 for 1 were 3.3333 old shares. All 10 are sold."""
    r = run(lots=[lot(10, 1000)], trades=[trade(-10, 900, MAY, **A)], splits=[at("A", "3.3333", "9.9999", new_for=3)])
    assert [round(x, 8) for x in sold(r)] == [1000, 0] and not texts(r, "missing purchase")


def test_a_split_that_revolut_and_another_broker_show():
    """4 typed in for 100 and 10 at A for 400 become 56. One of them is sold, for a price of 500 / 56. Revolut books the split on the next morning."""
    r = revolut.statement(samples.text("revolut-securities/03-share-splits"), 2026, "r.pdf")
    eee = dict(symbol="EEE", isin="US0000TEST50")
    mine = [replace(t, currency="EUR") for t in r.trades if t.symbol == "EEE"]
    shown = at("A", 10, 40, day=date(2026, 5, 10), new_for=4, old=("US0000TEST50", "EEE"), new=("US0000TEST50", "EEE"))
    merged = history.merge(replace(r, trades=[*mine, trade(10, -400, **A, **eee)], splits=[*r.splits, shown], holdings=[]), [], [("purchases.csv", [lot(4, 100, **eee)], [])], None, 2026, None)
    draft = run(trades=merged.trades, lots=merged.lots, splits=merged.splits)
    assert [s.before for s in merged.splits if s.new[1] == "EEE"] == [14] and sold(draft) == (D(500) / 56, 55) and not texts(draft, "split")
