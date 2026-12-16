"""Тести чистих функцій розрахунку (calc.py). Усі дані вигадані."""
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import calc  # noqa: E402

TODAY = date(2026, 12, 16)


def shift(text, lunch=None):
    return calc.shift_hours(*calc.parse_interval(text), lunch=lunch)


# ---- обід за тривалістю зміни ----

def test_exactly_4h_never_has_lunch():
    s = shift("09:00-13:00", lunch=True)  # навіть якщо «був» — для 4:00 обіду немає
    assert s["rule"] == calc.LUNCH_NONE
    assert s["lunch"] is False
    assert s["net"] == 4


@pytest.mark.parametrize("interval, duration", [("09:00-13:30", 4.5), ("09:00-14:30", 5.5), ("09:00-15:00", 6)])
def test_4_to_6h_lunch_optional(interval, duration):
    with_lunch = shift(interval, lunch=True)
    without = shift(interval, lunch=False)
    assert with_lunch["rule"] == calc.LUNCH_OPTIONAL
    assert with_lunch["net"] == duration - 0.5
    assert without["net"] == duration


def test_optional_lunch_must_be_chosen():
    with pytest.raises(ValueError):
        shift("09:00-14:30")


def test_6h01_lunch_required():
    s = shift("08:00-14:01", lunch=False)  # вибір ігнорується — обід обов'язковий
    assert s["rule"] == calc.LUNCH_REQUIRED
    assert s["lunch"] is True
    assert s["net"] == pytest.approx(331 / 60)  # 6:01 − 0:30 = 5:31


@pytest.mark.parametrize("interval, net", [("09:00-17:00", 7.5), ("08:00-17:00", 8.5)])
def test_8h_and_9h(interval, net):
    s = shift(interval)
    assert s["lunch"] is True
    assert s["net"] == net
    assert s["night"] == 0


def test_less_than_4h_is_error():
    with pytest.raises(ValueError, match="Мінімальна зміна 4 години"):
        shift("09:00-12:59")


# ---- нічні години ----

def test_evening_into_night_crosses_midnight():
    # 18:00–02:00: 8 год, ніч 22–02 = 4 год; обід береться з денних годин
    s = shift("18:00-02:00")
    assert s["duration"] == 8
    assert s["net"] == 7.5
    assert s["night"] == 4


def test_full_night_shift():
    # 22:00–06:00: усе нічне; денних годин немає, тож обід віднімається з нічних
    s = shift("22:00-06:00")
    assert s["net"] == 7.5
    assert s["night"] == 7.5


def test_early_morning_night_part():
    assert calc.night_minutes(calc.parse_time("04:00"), 4 * 60) == 120  # 04–06
    assert calc.night_minutes(calc.parse_time("06:00"), 16 * 60) == 0   # 06–22


# ---- місячний переробіток та оплата ----

def test_monthly_overtime_norm_160_worked_170():
    r = calc.pay_summary(170, 0, rate=100, tax_percent=20, night_percent=0, overtime_coef=2, norm=160)
    assert r["overtime_hours"] == 10
    assert r["gross"] == 160 * 100 + 10 * 100 * 2  # 18000
    assert r["tax"] == 3600
    assert r["net_pay"] == 14400


def test_no_overtime_under_norm():
    r = calc.pay_summary(150, 0, rate=100, tax_percent=0, overtime_coef=2, norm=160)
    assert r["overtime_hours"] == 0
    assert r["gross"] == 15000


def test_night_bonus():
    r = calc.pay_summary(8, 4, rate=100, tax_percent=0, night_percent=25)
    assert r["night_bonus"] == 100  # 4 × 100 × 25 %
    assert r["gross"] == 900


def test_calc_example_from_readme():
    # /calc 18:00-02:00 9:00-17:00 8 при ставці 100, податках 20 %, нічній доплаті 20 %
    items, norm = calc.parse_calc_args("18:00-02:00 9:00-17:00 8")
    assert norm is None
    net, night = calc.items_totals(items, optional_lunch=False)
    assert (net, night) == (23, 4)
    r = calc.pay_summary(net, night, rate=100, tax_percent=20, night_percent=20)
    assert r["gross"] == 2380
    assert r["tax"] == 476
    assert r["net_pay"] == 1904


def test_calc_with_norm_and_optional_lunch():
    items, norm = calc.parse_calc_args("09:00-14:30 8 норма=10")
    assert norm == 10
    assert calc.has_optional_lunch(items)
    assert calc.items_totals(items, optional_lunch=True) == (13, 0)
    assert calc.items_totals(items, optional_lunch=False) == (13.5, 0)


def test_empty_month():
    r = calc.pay_summary(0, 0, rate=100, tax_percent=20, night_percent=10, overtime_coef=2, norm=160)
    assert r["gross"] == 0 and r["net_pay"] == 0 and r["overtime_hours"] == 0


def test_rounding():
    # 3 × 33.33 = 99.99; податок 18 % = 17.9982 → 18.00; на руки 81.99
    r = calc.pay_summary(3, 0, rate=33.33, tax_percent=18)
    assert (r["gross"], r["tax"], r["net_pay"]) == (99.99, 18.0, 81.99)


# ---- неправильні й порожні дані ----

@pytest.mark.parametrize("args", [None, "", "   ", "норма=160"])
def test_calc_empty(args):
    with pytest.raises(ValueError):
        calc.parse_calc_args(args)


@pytest.mark.parametrize("args", ["25:00-02:00", "09:00-09:00", "abc", "09:00-11:00", "8 норма=abc",
                                  "9:00-17:00-18:00", "8 норма=0", "0"])
def test_calc_bad(args):
    with pytest.raises(ValueError):
        calc.parse_calc_args(args)


@pytest.mark.parametrize("text", ["9:60", "24:00", "18", "aa:bb", ""])
def test_parse_time_bad(text):
    with pytest.raises(ValueError):
        calc.parse_time(text)


def test_is_interval():
    assert calc.is_interval("18:00-02:00")
    assert calc.is_interval("18:00–02:00")  # довге тире теж
    assert not calc.is_interval("2026-12-05")
    assert not calc.is_interval("7,5")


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
    assert calc.validate_setting("night_percent", "0") == 0
    assert calc.validate_setting("monthly_norm", "160") == 160
    for key, bad in [("rate", "0"), ("tax_percent", "100"), ("overtime_coef", "0.5"),
                     ("monthly_norm", "0"), ("night_percent", "-1"), ("rate", "багато")]:
        with pytest.raises(ValueError):
            calc.validate_setting(key, bad)
