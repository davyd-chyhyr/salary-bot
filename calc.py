"""Чисті функції: розбір вводу та розрахунок зарплати.

Тут немає ні Telegram, ні бази даних, тому все легко тестувати.
Усі помилки вводу — ValueError із зрозумілим текстом українською.

Правила:
- Нічний час 22:00–06:00 (з переходом через північ).
- Обід 30 хв (неоплачуваний): до 4 год — помилка, рівно 4 год — без обіду,
  понад 4 до 6 год включно — за згодою (необов'язковий), понад 6 год — обов'язковий.
- Обід віднімається зі звичайних (денних) годин; якщо їх не вистачає — решта з нічних.
- Переробіток рахується лише за місяць: чисті години понад місячну норму.
"""
import math
import re
from datetime import date

DAY = 24 * 60          # хвилин у добі
LUNCH = 30             # тривалість обіду, хв
MIN_SHIFT = 4 * 60     # мінімальна зміна, хв
OPTIONAL_UNTIL = 6 * 60  # до цієї тривалості включно обід необов'язковий
NIGHT_START = 22 * 60  # 22:00
NIGHT_END = 6 * 60     # 06:00

LUNCH_NONE = "none"          # обіду немає (рівно 4 год)
LUNCH_OPTIONAL = "optional"  # за згодою (понад 4 до 6 год)
LUNCH_REQUIRED = "required"  # обов'язковий (понад 6 год)


# ---------- числа, дати, місяці ----------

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
    """Чисті години числом (без часу): більше 0 і не більше 24."""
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


# ---------- час та інтервали ----------

def parse_time(text: str) -> int:
    """«18:00» → хвилини від півночі (1080)."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text.strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(f"Не розумію час «{text}». Пиши ГГ:ХХ, наприклад 09:00 або 18:30.")
    return int(m.group(1)) * 60 + int(m.group(2))


def is_interval(text: str) -> bool:
    """Чи схожий токен на інтервал ЧАС-ЧАС (а не на дату чи число)."""
    return ":" in text and ("-" in text or "–" in text)


def parse_interval(text: str) -> tuple[int, int]:
    """«18:00-02:00» → (1080, 120). Кінець раніше за початок — зміна через північ."""
    parts = text.replace("–", "-").split("-")
    if len(parts) != 2:
        raise ValueError(f"Не розумію інтервал «{text}». Пиши ЧАС-ЧАС, наприклад 09:00-17:00.")
    start, end = parse_time(parts[0]), parse_time(parts[1])
    if start == end:
        raise ValueError(f"У зміні «{text}» початок і кінець однакові.")
    return start, end


def format_time(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def format_interval(start: int, end: int) -> str:
    return f"{format_time(start)}-{format_time(end)}"


def duration_minutes(start: int, end: int) -> int:
    """Тривалість зміни з урахуванням переходу через північ."""
    return (end - start) % DAY


def night_minutes(start: int, duration: int) -> int:
    """Скільки хвилин зміни припадає на 22:00–06:00.

    Зміна — відрізок [start, start + duration) на осі хвилин (може заходити в наступну добу).
    Нічні вікна на цій осі: [-120, 360), [1320, 1800), [2760, 3240).
    """
    end = start + duration
    total = 0
    for k in range(3):
        n_start = k * DAY + NIGHT_START - DAY  # 22:00 попередньої доби
        n_end = k * DAY + NIGHT_END            # 06:00 цієї доби
        total += max(0, min(end, n_end) - max(start, n_start))
    return total


def lunch_rule(duration: int) -> str:
    """Правило обіду за тривалістю зміни (у хвилинах)."""
    if duration < MIN_SHIFT:
        raise ValueError("Мінімальна зміна 4 години.")
    if duration == MIN_SHIFT:
        return LUNCH_NONE
    if duration <= OPTIONAL_UNTIL:
        return LUNCH_OPTIONAL
    return LUNCH_REQUIRED


def shift_hours(start: int, end: int, lunch: bool | None = None) -> dict:
    """Розрахунок однієї зміни ЧАС-ЧАС.

    lunch враховується лише для змін понад 4 до 6 год (там обід за згодою);
    для них lunch=None — помилка. Для інших змін обід визначається правилом.
    Повертає години (float): тривалість, чисті, нічні, і чи був обід.
    """
    duration = duration_minutes(start, end)
    rule = lunch_rule(duration)
    if rule == LUNCH_OPTIONAL:
        if lunch is None:
            raise ValueError("Для зміни понад 4 до 6 год треба вказати, чи був обід.")
        has_lunch = bool(lunch)
    else:
        has_lunch = rule == LUNCH_REQUIRED

    night = night_minutes(start, duration)
    day_part = duration - night
    lunch_min = LUNCH if has_lunch else 0
    # обід — зі звичайних годин; якщо їх не вистачає, решта з нічних
    night -= max(0, lunch_min - day_part)
    return {
        "interval": format_interval(start, end),
        "duration": duration / 60,
        "rule": rule,
        "lunch": has_lunch,
        "net": (duration - lunch_min) / 60,
        "night": night / 60,
    }


# ---------- /calc ----------

def parse_calc_args(text: str | None) -> tuple[list, float | None]:
    """Розбирає аргументи /calc: інтервали, числа й необов'язкове «норма=160».

    Повертає (items, norm), де items — список ("interval", (start, end)) або ("hours", h).
    """
    tokens = (text or "").split()
    items, norm = [], None
    for token in tokens:
        low = token.lower()
        if low.startswith("норма="):
            norm = parse_number(token.split("=", 1)[1])
            if norm <= 0:
                raise ValueError("Норма має бути більшою за 0.")
        elif is_interval(token):
            start, end = parse_interval(token)
            lunch_rule(duration_minutes(start, end))  # одразу перевіряємо мінімум 4 год
            items.append(("interval", (start, end)))
        else:
            items.append(("hours", parse_hours(token)))
    if not items:
        raise ValueError("Немає даних. Приклад: /calc 18:00-02:00 9:00-17:00 8")
    return items, norm


def has_optional_lunch(items: list) -> bool:
    """Чи є серед змін такі, де обід за згодою (понад 4 до 6 год)."""
    return any(
        kind == "interval" and lunch_rule(duration_minutes(*value)) == LUNCH_OPTIONAL
        for kind, value in items
    )


def items_totals(items: list, optional_lunch: bool) -> tuple[float, float]:
    """Сума чистих і нічних годин. Числа без часу — чисті години без обіду й ночі."""
    net = night = 0.0
    for kind, value in items:
        if kind == "hours":
            net += value
        else:
            shift = shift_hours(*value, lunch=optional_lunch)
            net += shift["net"]
            night += shift["night"]
    return net, night


# ---------- гроші ----------

def pay_summary(
    net_hours: float,
    night_hours: float,
    rate: float,
    tax_percent: float,
    night_percent: float = 0.0,
    overtime_coef: float | None = None,
    norm: float | None = None,
) -> dict:
    """Підсумок оплати.

    - Без норми: усі чисті години за звичайною ставкою.
    - З нормою: години понад норму — за ставкою × коефіцієнт переробітку.
    - Кожна нічна година додатково: ставка × відсоток нічної доплати.
    """
    if norm is not None and overtime_coef is None:
        raise ValueError("Для переробітку потрібен коефіцієнт.")
    overtime = max(0.0, round(net_hours - norm, 4)) if norm is not None else 0.0
    regular = net_hours - overtime
    base = regular * rate + overtime * rate * (overtime_coef or 0)
    night_bonus = night_hours * rate * night_percent / 100
    gross = round(base + night_bonus, 2)
    tax = round(gross * tax_percent / 100, 2)
    return {
        "net_hours": round(net_hours, 2),
        "night_hours": round(night_hours, 2),
        "norm": norm,
        "overtime_hours": round(overtime, 2),
        "night_bonus": round(night_bonus, 2),
        "gross": gross,
        "tax": tax,
        "net_pay": round(gross - tax, 2),
    }


def validate_setting(key: str, text: str) -> float:
    """Перевіряє значення налаштування. Повертає число або кидає ValueError."""
    value = parse_number(text)
    if key == "rate" and value <= 0:
        raise ValueError("Ставка має бути більшою за 0.")
    if key == "tax_percent" and not 0 <= value < 100:
        raise ValueError("Відсоток податків має бути від 0 до 99,99.")
    if key == "night_percent" and not 0 <= value <= 500:
        raise ValueError("Нічна доплата має бути від 0 до 500 %.")
    if key == "overtime_coef" and value < 1:
        raise ValueError("Коефіцієнт переробітку має бути не меншим за 1.")
    if key == "monthly_norm" and not 0 < value <= 744:
        raise ValueError("Місячна норма має бути більше 0 і не більше 744 годин.")
    return value
