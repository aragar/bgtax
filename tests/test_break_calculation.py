from tools import break_calculation as b

DIFF = """# bgtax.engine.x_f__mutmut_1: survived
--- src/bgtax/engine.py
+++ src/bgtax/engine.py
@@ -1,3 +1,3 @@
 def f(a):
-    x = -a
+    x = +a
     return x
"""


def test_a_mistake_is_known_by_its_text():
    found = b.change(DIFF)
    assert found == ("x = -a", "x = +a")
    assert b.unnoticed([found], [dict(line="x = -a", mistake="x = +a", why="invented")]) == []
    assert b.unnoticed([found], [dict(line="x = -a", mistake="x = a", why="invented")]) == [found]


def test_a_sum_without_its_zero_is_the_same():
    assert b.unnoticed([("x = sum(a, ZERO) + sum(b, ZERO)", "x = sum(a, ZERO) + sum(b, )")], []) == []
    assert b.unnoticed([("x = max(a - b, ZERO)", "x = max(a + b, ZERO)")], [])


def test_min_and_max_are_swapped_one_at_a_time():
    source = "a = min(1, 2)\nb = maximum(max(3, 4))\n"
    assert list(b.swaps(source)) == [(0, "a = max(1, 2)\nb = maximum(max(3, 4))\n"), (1, "a = min(1, 2)\nb = maximum(min(3, 4))\n")]


def test_every_harmless_mistake_says_why():
    import tomllib
    for h in tomllib.loads((b.ROOT / "tools/harmless_mistakes.toml").read_text("utf-8"))["harmless"]:
        assert h["why"] and h["line"] != h["mistake"]
