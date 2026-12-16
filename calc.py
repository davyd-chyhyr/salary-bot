"""Чисті функції: розбір вводу та розрахунок зарплати.

Тут немає ні Telegram, ні бази даних, тому все легко тестувати.
Усі помилки вводу — ValueError із зрозумілим текстом українською.
"""
import math
from datetime import date


def parse_number(text: str) -> float:
    """Перетворює рядок на число. Приймає і крапку, і кому: 7.5 / 7,5."""
    try:
        value = float(text.strip().replace(",", "."))
    except (ValueError, AttributeError):
        raise ValueError(f"«{text}» — це не число.")
    if not math.isfinite(value):
        raise ValueError(f"«{text}» — це не число.")
    return value


def parse_hours(text: str) -> float:
    """Години за зміну: число більше 0 і не більше 24."""
    try:
        hours = parse_number(text)
    except ValueError:
        raise ValueError(f"Години мають бути числом, наприклад 8 або 7,5. Отримано: «{text}».")
    if hours <= 0 or hours > 24:
        raise ValueError("Години мають бути більше 0 і не більше 24.")
    return hours


def parse_date(text: str, today: date | None = None) -> date:
    """Дата у форматі ДД.ММ (поточний рік), ДД.ММ.РРРР або РРРР-ММ-ДД."""
    today = today or date.today()
    text = text.strip()
    error = ValueError(
        f"Не розумію дату «{text}». Пиши ДД.ММ (напр. 05.12) або РРРР-ММ-ДД (напр. 2026-12-05)."
    )
    try:
        if "-" in text:
            year, month, day = (int(p) for p in text.split("-"))
        else:
            parts = [int(p) for p in text.split(".")]
            if len(parts) == 2:
                day, month = parts
                year = today.year
            elif len(parts) == 3:
                day, month, year = parts
            else:
                raise error
        return date(year, month, day)
    except ValueError:
        # сюди потрапляють і нечислові частини, і неіснуючі дати (31.02)
        raise error


def parse_month(text: str | None, today: date | None = None) -> tuple[int, int]:
    """Місяць у форматі РРРР-ММ. Без аргументу — поточний місяць."""
    today = today or date.today()
    if not text or not text.strip():
        return today.year, today.month
    text = text.strip()
    try:
        year_s, month_s = text.split("-")
        year, month = int(year_s), int(month_s)
        if not 1 <= month <= 12 or year < 1:
            raise ValueError
    except ValueError:
        raise ValueError(f"Не розумію місяць «{text}». Пиши РРРР-ММ, наприклад 2026-12.")
    return year, month


def split_shift(hours: float, norm: float) -> tuple[float, float]:
    """Ділить зміну на звичайні години і переробіток (усе, що понад норму)."""
    regular = min(hours, norm)
    overtime = max(0.0, hours - norm)
    return regular, overtime


def month_summary(
    shift_hours: list[float],
    rate: float,
    tax_percent: float,
    overtime_coef: float,
    norm: float,
) -> dict:
    """Підсумок за місяць.

    Переробіток рахується для кожної зміни окремо: години понад норму
    оплачуються за ставкою × коефіцієнт, решта — за звичайною ставкою.
    """
    regular_total = 0.0
    overtime_total = 0.0
    for hours in shift_hours:
        regular, overtime = split_shift(hours, norm)
        regular_total += regular
        overtime_total += overtime

    gross = round(regular_total * rate + overtime_total * rate * overtime_coef, 2)
    tax = round(gross * tax_percent / 100, 2)
    net = round(gross - tax, 2)
    return {
        "regular_hours": round(regular_total, 2),
        "overtime_hours": round(overtime_total, 2),
        "gross": gross,
        "tax": tax,
        "net": net,
    }


def validate_setting(key: str, text: str) -> float:
    """Перевіряє значення налаштування. Повертає число або кидає ValueError."""
    value = parse_number(text)
    if key == "rate" and value <= 0:
        raise ValueError("Ставка має бути більшою за 0.")
    if key == "tax_percent" and not 0 <= value < 100:
        raise ValueError("Відсоток податків має бути від 0 до 99,99.")
    if key == "overtime_coef" and value < 1:
        raise ValueError("Коефіцієнт переробітку має бути не меншим за 1.")
    if key == "shift_norm" and not 0 < value <= 24:
        raise ValueError("Норма годин має бути більше 0 і не більше 24.")
    return value
