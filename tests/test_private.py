from tools.check_private import WEIGHTS, problems, real_values


def fake_egn():
    head = "990101000"          # invented; the check digit is worked out here, so no full number is stored
    return head + str(sum(int(d) * w for d, w in zip(head, WEIGHTS)) % 11 % 10)


def test_blocks_personal_data():
    assert problems("a.py", fake_egn().encode())
    assert problems("a.py", ("U" + "1" * 7).encode())
    assert problems("a.pdf", b"") and problems("x/a.csv", b"")
    assert problems("a.md", "Иван Тестов".encode(), ["иван тестов"])


def test_allows_code_and_reference_tables():
    assert not problems("src/bgtax/data/mics.csv", b"mic,name") and not problems("a.py", b"x = 1234567890123")


def test_a_real_value_in_disguise_is_blocked(tmp_path):
    (tmp_path / "statement.csv").write_text("2031-05-17,4321.09,XX00TEST0019\n2031-12-31,10.00\n")
    real = real_values(tmp_path)
    assert real == {"4321.09", "XX00TEST0019"}
    for text in ("total 4 321,09 EUR", "4,321.09", "XX00TEST0019"):
        assert problems("issue", text.encode(), (), real), text
    for text in ("on May 17, 2031", "17.05.2031", "2031-05-17"):
        assert problems("issue", text.encode(), (), {"20310517"}), text
    assert not problems("issue", b"2031-12-31 and 10.00", (), real)
