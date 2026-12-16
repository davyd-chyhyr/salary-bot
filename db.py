"""Робота з SQLite: налаштування і записи змін.

Файл бази лежить поруч із кодом (salary.db), тож дані переживають перезапуск.
"""
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

DB_PATH = Path(__file__).with_name("salary.db")

# Ключі налаштувань. Значень за замовчуванням тут немає: їх вводить користувач.
SETTING_KEYS = ("rate", "tax_percent", "overtime_coef", "shift_norm")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Створює таблиці, якщо їх ще немає."""
    with closing(_connect()) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value REAL NOT NULL)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS shifts ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " day TEXT NOT NULL,"  # дата у форматі РРРР-ММ-ДД
            " hours REAL NOT NULL)"
        )


def get_settings() -> dict[str, float | None]:
    """Усі налаштування; незаповнені мають значення None."""
    with closing(_connect()) as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    stored = {row["key"]: row["value"] for row in rows}
    return {key: stored.get(key) for key in SETTING_KEYS}


def set_setting(key: str, value: float) -> None:
    if key not in SETTING_KEYS:
        raise KeyError(key)
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def add_shift(day: date, hours: float) -> int:
    """Додає зміну, повертає її номер."""
    with closing(_connect()) as conn, conn:
        cur = conn.execute("INSERT INTO shifts (day, hours) VALUES (?, ?)", (day.isoformat(), hours))
        return cur.lastrowid


def list_shifts(year: int, month: int) -> list[sqlite3.Row]:
    """Зміни за місяць, відсортовані за датою."""
    prefix = f"{year:04d}-{month:02d}-%"
    with closing(_connect()) as conn:
        return conn.execute(
            "SELECT id, day, hours FROM shifts WHERE day LIKE ? ORDER BY day, id", (prefix,)
        ).fetchall()


def get_shift(shift_id: int) -> sqlite3.Row | None:
    with closing(_connect()) as conn:
        return conn.execute("SELECT id, day, hours FROM shifts WHERE id = ?", (shift_id,)).fetchone()


def update_shift(shift_id: int, hours: float) -> bool:
    """Змінює години. Повертає False, якщо запису немає."""
    with closing(_connect()) as conn, conn:
        cur = conn.execute("UPDATE shifts SET hours = ? WHERE id = ?", (hours, shift_id))
        return cur.rowcount > 0


def delete_shift(shift_id: int) -> bool:
    """Видаляє запис. Повертає False, якщо запису немає."""
    with closing(_connect()) as conn, conn:
        cur = conn.execute("DELETE FROM shifts WHERE id = ?", (shift_id,))
        return cur.rowcount > 0
