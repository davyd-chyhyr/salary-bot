"""Тести чистих функцій розрахунку (calc.py)."""
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import calc  # noqa: E402

TODAY = date(2026, 12, 16)


# ---- розрахунок ----

def test_split_shift_without_overtime():
    assert calc.split_shift(6.5, 8) == (6.5, 0.0)


def test_split_shift_with_overtime():
    assert calc.split_shift(10, 8) == (8, 2)


def test_month_summary_example():
    # Приклад із README: ставка 100, податки 20%, коефіцієнт 2, норма 8, зміни 8, 10, 6.5
    r = calc.month_summary([8, 10, 6.5], rate=100, tax_percent=20, overtime_coef=2, norm=8)
    assert r == {
        "regular_hours": 22.5,
        "overtime_hours": 2.0,
        "gross": 2650.0,
        "tax": 530.0,
        "net": 2120.0,
    }


def test_month_summary_overtime_counted_per_shift():
    # 12 год в одну зміну дають 4 год переробітку, навіть якщо інша зміна коротка
    r = calc.month_summary([12, 4], rate=10, tax_percent=0, overtime_coef=1.5, norm=8)
    assert r["regular_hours"] == 12
    assert r["overtime_hours"] == 4
    assert r["gross"] == 12 * 10 + 4 * 10 * 1.5
    assert r["net"] == r["gross"]


def test_month_summary_empty():
    r = calc.month_summary([], rate=100, tax_percent=20, overtime_coef=2, norm=8)
    assert r["gross"] == 0 and r["net"] == 0


def test_month_summary_rounding():
    # 3 * 33.33 = 99.99; податок 18% = 17.9982 -> 18.00; на руки 81.99
    r = calc.month_summary([3], rate=33.33, tax_percent=18, overtime_coef=2, norm=8)
    assert r["gross"] == 99.99
    assert r["tax"] == 18.0
    assert r["net"] == 81.99


# ---- розбір вводу ----

@pytest.mark.parametrize("text, expected", [
    ("05.12", date(2026, 12, 5)),
    ("5.1", date(2026, 1, 5)),
    ("05.12.2025", date(2025, 12, 5)),
    ("2026-12-05", date(2026, 12, 5)),
])
def test_parse_date_ok(text, expected):
    assert calc.parse_date(text, TODAY) == expected


@pytest.mark.parametrize("text", ["31.02", "abc", "2026-13-01", "12", "", "05/12", "2026-12"])
def test_parse_date_bad(text):
    with pytest.raises(ValueError):
        calc.parse_date(text, TODAY)


@pytest.mark.parametrize("text, expected", [("8", 8.0), ("7,5", 7.5), ("7.25", 7.25), ("24", 24.0)])
def test_parse_hours_ok(text, expected):
    assert calc.parse_hours(text) == expected


@pytest.mark.parametrize("text", ["0", "-3", "25", "вісім", "nan", "inf", ""])
def test_parse_hours_bad(text):
    with pytest.raises(ValueError):
        calc.parse_hours(text)


def test_parse_month():
    assert calc.parse_month(None, TODAY) == (2026, 12)
    assert calc.parse_month("2025-03", TODAY) == (2025, 3)
    for bad in ["2025-13", "03.2025", "abc"]:
        with pytest.raises(ValueError):
            calc.parse_month(bad, TODAY)


def test_validate_setting():
    assert calc.validate_setting("rate", "150,5") == 150.5
    assert calc.validate_setting("tax_percent", "0") == 0
    for key, bad in [("rate", "0"), ("tax_percent", "100"), ("overtime_coef", "0.5"),
                     ("shift_norm", "25"), ("rate", "багато")]:
        with pytest.raises(ValueError):
            calc.validate_setting(key, bad)
