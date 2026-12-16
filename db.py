"""Робота з SQLite: налаштування і записи змін.

Файл бази лежить поруч із кодом (salary.db), тож дані переживають перезапуск.
"""
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

DB_PATH = Path(__file__).with_name("salary.db")

# Ключі налаштувань. Значень за замовчуванням тут немає: їх вводить користувач.
SETTING_KEYS = ("rate", "tax_percent", "night_percent", "overtime_coef", "monthly_norm")

# Колонки, яких не було в першій версії бази. Старі записи отримають значення за замовчуванням
# (без часу, без обіду, 0 нічних годин).
NEW_SHIFT_COLUMNS = {
    "start_time": "TEXT",                    # ГГ:ХХ або NULL для записів без часу
    "end_time": "TEXT",
    "lunch": "INTEGER NOT NULL DEFAULT 0",   # 1 — був обід
    "night": "REAL NOT NULL DEFAULT 0",      # нічні години
}


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Створює таблиці й доводить стару базу до нової схеми без втрати записів."""
    with closing(_connect()) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value REAL NOT NULL)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS shifts ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " day TEXT NOT NULL,"   # дата у форматі РРРР-ММ-ДД
            " hours REAL NOT NULL)"  # чисті години
        )
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(shifts)")}
        for name, sql_type in NEW_SHIFT_COLUMNS.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE shifts ADD COLUMN {name} {sql_type}")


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


def add_shift(day: date, net: float, night: float = 0.0,
              start: str | None = None, end: str | None = None, lunch: bool = False) -> int:
    """Додає зміну, повертає її номер."""
    with closing(_connect()) as conn, conn:
        cur = conn.execute(
            "INSERT INTO shifts (day, hours, night, start_time, end_time, lunch) VALUES (?, ?, ?, ?, ?, ?)",
            (day.isoformat(), net, night, start, end, int(lunch)),
        )
        return cur.lastrowid


def list_shifts(year: int, month: int) -> list[sqlite3.Row]:
    """Зміни за місяць, відсортовані за датою й часом початку."""
    prefix = f"{year:04d}-{month:02d}-%"
    with closing(_connect()) as conn:
        return conn.execute(
            "SELECT * FROM shifts WHERE day LIKE ? ORDER BY day, start_time, id", (prefix,)
        ).fetchall()


def get_shift(shift_id: int) -> sqlite3.Row | None:
    with closing(_connect()) as conn:
        return conn.execute("SELECT * FROM shifts WHERE id = ?", (shift_id,)).fetchone()


def update_shift(shift_id: int, net: float, night: float = 0.0,
                 start: str | None = None, end: str | None = None, lunch: bool = False) -> bool:
    """Перезаписує години й час зміни. Повертає False, якщо запису немає."""
    with closing(_connect()) as conn, conn:
        cur = conn.execute(
            "UPDATE shifts SET hours = ?, night = ?, start_time = ?, end_time = ?, lunch = ? WHERE id = ?",
            (net, night, start, end, int(lunch), shift_id),
        )
        return cur.rowcount > 0


def delete_shift(shift_id: int) -> bool:
    """Видаляє запис. Повертає False, якщо запису немає."""
    with closing(_connect()) as conn, conn:
        cur = conn.execute("DELETE FROM shifts WHERE id = ?", (shift_id,))
        return cur.rowcount > 0
