"""Тести міграції бази та експорту в Excel. Усі дані вигадані; база — тимчасовий файл."""
import sqlite3
import sys
from datetime import date
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import calc  # noqa: E402
import db  # noqa: E402
import export  # noqa: E402


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    return db.DB_PATH


def test_migration_keeps_old_records(temp_db):
    # база першої версії: лише дата й години
    conn = sqlite3.connect(temp_db)
    conn.execute("CREATE TABLE shifts (id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, hours REAL NOT NULL)")
    conn.execute("INSERT INTO shifts (day, hours) VALUES ('2026-11-03', 8)")
    conn.commit()
    conn.close()

    db.init_db()
    db.init_db()  # повторний запуск нічого не ламає
    rows = db.list_shifts(2026, 11)
    assert len(rows) == 1
    old = rows[0]
    assert old["hours"] == 8
    assert old["night"] == 0
    assert old["lunch"] == 0
    assert old["start_time"] is None


def test_add_edit_delete(temp_db):
    db.init_db()
    sh = calc.shift_hours(*calc.parse_interval("18:00-02:00"))
    shift_id = db.add_shift(date(2026, 12, 5), sh["net"], sh["night"], "18:00", "02:00", sh["lunch"])
    row = db.get_shift(shift_id)
    assert (row["hours"], row["night"], row["lunch"]) == (7.5, 4, 1)

    # змінюємо обід для зміни 4–6 год: години перераховуються
    sh = calc.shift_hours(*calc.parse_interval("09:00-14:30"), lunch=False)
    assert db.update_shift(shift_id, sh["net"], sh["night"], "09:00", "14:30", sh["lunch"])
    assert db.get_shift(shift_id)["hours"] == 5.5

    assert db.delete_shift(shift_id)
    assert not db.delete_shift(shift_id)
    assert db.list_shifts(2026, 12) == []


def test_export_xlsx():
    shifts = [
        {"day": date(2026, 12, 5), "start": "18:00", "end": "02:00", "lunch": True, "net": 7.5, "night": 4},
        {"day": date(2026, 12, 6), "start": None, "end": None, "lunch": False, "net": 8, "night": 0},
    ]
    summary = calc.pay_summary(15.5, 4, rate=100, tax_percent=20, night_percent=20, overtime_coef=2, norm=10)
    wb = load_workbook(BytesIO(export.build_xlsx(shifts, summary)))

    assert wb.sheetnames == ["Зміни", "Підсумки"]
    rows = list(wb["Зміни"].iter_rows(values_only=True))
    assert rows[0] == ("Дата", "Початок", "Кінець", "Обід", "Чисті години", "Нічні години")
    assert rows[1][1:] == ("18:00", "02:00", "так", 7.5, 4)
    assert rows[2][3] == "ні"

    totals = dict(wb["Підсумки"].iter_rows(min_row=2, values_only=True))
    assert totals["Чисті години"] == 15.5
    assert totals["Норма"] == 10
    assert totals["Переробіток"] == 5.5
    assert totals["На руки"] == summary["net_pay"]


def test_export_empty_month():
    summary = calc.pay_summary(0, 0, rate=100, tax_percent=20)
    wb = load_workbook(BytesIO(export.build_xlsx([], summary)))
    assert wb["Зміни"].max_row == 1  # лише заголовок
