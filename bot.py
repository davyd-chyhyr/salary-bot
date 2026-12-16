"""«Грошовик» — Telegram-бот для розрахунку зарплати.

Запуск: python bot.py (або start.bat). Токен береться з .env (BOT_TOKEN).
"""
import asyncio
import logging
import os
import sys
from datetime import date, timedelta

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (BotCommand, BufferedInputFile, CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)
from dotenv import load_dotenv

import calc
import db
import export

# Назва, одиниця і значення, яке бот лише ПРОПОНУЄ кнопкою (нічого не підставляється само).
SETTINGS_INFO = {
    "rate": ("Ставка за годину", "", None),
    "tax_percent": ("Податки", "%", None),
    "night_percent": ("Доплата за нічну годину", "%", None),
    "overtime_coef": ("Коефіцієнт переробітку", "", 2.0),
    "monthly_norm": ("Норма годин на місяць", "год", None),
}

PROMPTS = {
    "rate": "Введи ставку за годину (число, напр. 150 або 152,5):",
    "tax_percent": (
        "Введи загальний відсоток податків, які утримують із твоєї зарплати (від 0 до 99,99).\n"
        "Я не підставляю ставки сам — введи свої:"
    ),
    "night_percent": (
        "Введи відсоток доплати за кожну нічну годину (22:00–06:00), від ставки.\n"
        "Наприклад, 20 означає +20 % ставки за кожну нічну годину. Якщо доплати немає — 0:"
    ),
    "overtime_coef": "Введи коефіцієнт переробітку (на скільки множиться ставка за години понад місячну норму):",
    "monthly_norm": "Введи норму годин на місяць (години понад неї — переробіток):",
}

HELP = (
    "Привіт! Я «Грошовик» — рахую зарплату за змінами.\n\n"
    "Записати зміну:\n"
    "  /add 05.12 18:00-02:00 — з часом (ніч і обід порахую сам)\n"
    "  /add 09:00-17:00 — дату оберу кнопкою «Сьогодні / Вчора»\n"
    "  /add 05.12 7,5 — лише чисті години\n"
    "Переглянути:\n"
    "  /list [РРРР-ММ] — записи за місяць з номерами\n"
    "  /month [РРРР-ММ] — підсумок за місяць\n"
    "  /export [РРРР-ММ] — Excel-файл за місяць\n"
    "Виправити:\n"
    "  /edit 3 — показати запис і змінити обід кнопками\n"
    "  /edit 3 10:00-16:00 або /edit 3 8 — нові години\n"
    "  /delete 3 — видалити запис\n"
    "Швидкий розрахунок без збереження:\n"
    "  /calc 18:00-02:00 9:00-17:00 8 норма=160\n"
    "Інше: /settings — налаштування, /cancel — скасувати введення.\n\n"
    "Без [РРРР-ММ] береться поточний місяць."
)

WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "нд"]
MONTH_KEYS = ("rate", "tax_percent", "night_percent", "overtime_coef", "monthly_norm")

router = Router()


class SettingsForm(StatesGroup):
    value = State()  # чекаємо від користувача значення налаштування


class OwnerOnly(BaseMiddleware):
    """Пропускає лише власника (MY_ID). Інших мовчки ігнорує: без відповіді й без логів."""

    def __init__(self, owner_id: int):
        self.owner_id = owner_id

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if user is None or user.id != self.owner_id:
            return None
        return await handler(event, data)


# ---------- форматування ----------

def fmt_money(x: float) -> str:
    return f"{x:,.2f}".replace(",", " ")


def fmt_hours(x: float) -> str:
    return f"{round(x, 2):g}"


def settings_text(s: dict) -> str:
    lines = ["Налаштування:"]
    for key, (label, unit, _) in SETTINGS_INFO.items():
        value = s[key]
        shown = f"{fmt_hours(value)} {unit}".strip() if value is not None else "не задано"
        lines.append(f"• {label}: {shown}")
    return "\n".join(lines)


def missing_settings(s: dict, keys=SETTINGS_INFO) -> list[str]:
    return [key for key in keys if s[key] is None]


def month_title(year: int, month: int) -> str:
    return f"{month:02d}.{year}"


def shift_text(day: date, net: float, night: float, start: str | None, end: str | None,
               lunch: bool) -> str:
    """Один рядок про зміну: дата, час, чисті години, ніч, обід."""
    text = f"{day:%d.%m} ({WEEKDAYS[day.weekday()]})"
    if start:
        text += f" {start}–{end} · {fmt_hours(net)} год"
        if night:
            text += f" · ніч {fmt_hours(night)}"
        text += " · обід ✅" if lunch else " · без обіду"
    else:
        text += f" · {fmt_hours(net)} год (без часу)"
    return text


def row_text(row) -> str:
    return shift_text(date.fromisoformat(row["day"]), row["hours"], row["night"],
                      row["start_time"], row["end_time"], bool(row["lunch"]))


def summary_text(r: dict, tax_percent: float) -> str:
    lines = [f"• Чисті години: {fmt_hours(r['net_hours'])}"]
    if r["norm"] is not None:
        lines.append(f"• Норма: {fmt_hours(r['norm'])}")
        lines.append(f"• Переробіток: {fmt_hours(r['overtime_hours'])}")
    lines += [
        f"• Нічні години: {fmt_hours(r['night_hours'])}",
        f"• Сума до податків: {fmt_money(r['gross'])}",
        f"• Податки ({fmt_hours(tax_percent)} %): {fmt_money(r['tax'])}",
        f"• На руки: {fmt_money(r['net_pay'])}",
    ]
    return "\n".join(lines)


def lunch_keyboard(prefix: str) -> InlineKeyboardMarkup:
    """Кнопки вибору обіду. До callback_data додається :1 або :0."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🍽 Був обід", callback_data=f"{prefix}:1"),
        InlineKeyboardButton(text="Не було обіду", callback_data=f"{prefix}:0"),
    ]])


async def remove_keyboard(callback: CallbackQuery) -> None:
    """Прибирає кнопки під повідомленням, щоб їх не натиснули двічі."""
    if isinstance(callback.message, Message):
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except TelegramBadRequest:
            pass  # повідомлення вже змінене або застаре — не страшно


def lunch_variants(start: int, end: int) -> str:
    yes = calc.shift_hours(start, end, True)
    no = calc.shift_hours(start, end, False)
    return f"з обідом: {fmt_hours(yes['net'])} год, без обіду: {fmt_hours(no['net'])} год"


async def require_settings(message: Message, keys) -> dict | None:
    """Повертає налаштування або пише, яких бракує."""
    s = db.get_settings()
    missing = missing_settings(s, keys)
    if missing:
        names = ", ".join(SETTINGS_INFO[k][0].lower() for k in missing)
        await message.answer(f"Не заповнено: {names}. Надішли /start — я запитаю відсутні.")
        return None
    return s


def month_data(year: int, month: int, s: dict) -> tuple[list, dict]:
    rows = db.list_shifts(year, month)
    net = sum(r["hours"] for r in rows)
    night = sum(r["night"] for r in rows)
    summary = calc.pay_summary(net, night, s["rate"], s["tax_percent"], s["night_percent"],
                               s["overtime_coef"], s["monthly_norm"])
    return rows, summary


# ---------- налаштування ----------

async def ask_next(message: Message, state: FSMContext) -> None:
    """Питає наступне налаштування з черги або завершує введення."""
    queue = (await state.get_data()).get("queue", [])
    if not queue:
        await state.clear()
        await message.answer("Збережено ✅\n\n" + settings_text(db.get_settings()))
        return
    key = queue[0]
    await state.set_state(SettingsForm.value)
    suggestion = SETTINGS_INFO[key][2]
    text, keyboard = PROMPTS[key], None
    if suggestion is not None:
        text += f"\nПропоную {fmt_hours(suggestion)} — можеш натиснути кнопку або ввести своє."
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=f"Взяти {fmt_hours(suggestion)}", callback_data=f"suggest:{key}")
        ]])
    await message.answer(text, reply_markup=keyboard)


async def save_and_continue(message: Message, state: FSMContext, key: str, value: float) -> None:
    db.set_setting(key, value)
    queue = (await state.get_data()).get("queue", [])
    await state.update_data(queue=queue[1:])
    await ask_next(message, state)


@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(HELP)
    missing = missing_settings(db.get_settings())
    if missing:
        await message.answer("Заповнимо налаштування, яких бракує. Потім зміниш їх через /settings.")
        await state.update_data(queue=missing)
        await ask_next(message, state)


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Скасовано.")


@router.message(Command("settings"))
async def cmd_settings(message: Message, state: FSMContext):
    await state.clear()
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"Змінити: {label}", callback_data=f"edit:{key}")]
        for key, (label, _, _) in SETTINGS_INFO.items()
    ])
    await message.answer(settings_text(db.get_settings()), reply_markup=keyboard)


@router.callback_query(F.data.startswith("edit:"))
async def cb_edit_setting(callback: CallbackQuery, state: FSMContext):
    key = callback.data.split(":", 1)[1]
    await callback.answer()
    if key in SETTINGS_INFO:
        await state.update_data(queue=[key])
        await ask_next(callback.message, state)


@router.callback_query(F.data.startswith("suggest:"))
async def cb_suggest(callback: CallbackQuery, state: FSMContext):
    key = callback.data.split(":", 1)[1]
    queue = (await state.get_data()).get("queue", [])
    if await state.get_state() != SettingsForm.value.state or not queue or queue[0] != key:
        await callback.answer("Ця кнопка вже неактуальна.")
        return
    await callback.answer()
    await save_and_continue(callback.message, state, key, SETTINGS_INFO[key][2])


# ---------- /add ----------

ADD_FORMAT = (
    "Формат: /add ДАТА ЧАС-ЧАС або /add ДАТА ГОДИНИ\n"
    "Приклади: /add 05.12 18:00-02:00, /add 2026-12-05 7,5\n"
    "Без дати (/add 09:00-17:00) дату можна обрати кнопкою."
)


async def save_new_shift(message: Message, day: date, token: str, lunch: bool | None) -> None:
    """Рахує й зберігає зміну. token — інтервал ЧАС-ЧАС або чисті години числом."""
    if calc.is_interval(token):
        start, end = calc.parse_interval(token)
        sh = calc.shift_hours(start, end, lunch)
        s_time, e_time = calc.format_time(start), calc.format_time(end)
        shift_id = db.add_shift(day, sh["net"], sh["night"], s_time, e_time, sh["lunch"])
        text = shift_text(day, sh["net"], sh["night"], s_time, e_time, sh["lunch"])
    else:
        hours = calc.parse_hours(token)
        shift_id = db.add_shift(day, hours)
        text = shift_text(day, hours, 0, None, None, False)
    await message.answer(f"Записано №{shift_id}: {text}")


async def process_add(message: Message, day: date, token: str) -> None:
    """Для змін понад 4 до 6 год питає про обід, інші одразу зберігає."""
    if calc.is_interval(token):
        start, end = calc.parse_interval(token)
        rule = calc.lunch_rule(calc.duration_minutes(start, end))
        if rule == calc.LUNCH_OPTIONAL:
            interval = calc.format_interval(start, end)
            await message.answer(
                f"{day:%d.%m.%Y} {interval}: {lunch_variants(start, end)}.\nБув обід?",
                reply_markup=lunch_keyboard(f"al:{day.isoformat()}:{interval}"),
            )
            return
    await save_new_shift(message, day, token, None)


@router.message(Command("add"))
async def cmd_add(message: Message, command: CommandObject):
    parts = (command.args or "").split()
    try:
        if len(parts) == 1:
            token = parts[0]
            # перевіряємо ввід одразу, ще до вибору дати
            if calc.is_interval(token):
                start, end = calc.parse_interval(token)
                calc.lunch_rule(calc.duration_minutes(start, end))
                token = calc.format_interval(start, end)
            else:
                token = fmt_hours(calc.parse_hours(token))
            keyboard = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="Сьогодні", callback_data=f"ad:0:{token}"),
                InlineKeyboardButton(text="Вчора", callback_data=f"ad:1:{token}"),
            ]])
            await message.answer(
                f"Зміна {token}. Яка дата? (Інша дата: /add ДД.ММ {token})", reply_markup=keyboard
            )
        elif len(parts) == 2:
            await process_add(message, calc.parse_date(parts[0]), parts[1])
        else:
            await message.answer(ADD_FORMAT)
    except ValueError as e:
        await message.answer(str(e))


@router.callback_query(F.data.startswith("ad:"))
async def cb_add_date(callback: CallbackQuery):
    _, offset, token = callback.data.split(":", 2)
    await callback.answer()
    await remove_keyboard(callback)
    day = date.today() - timedelta(days=int(offset))
    try:
        await process_add(callback.message, day, token)
    except ValueError as e:
        await callback.message.answer(str(e))


@router.callback_query(F.data.startswith("al:"))
async def cb_add_lunch(callback: CallbackQuery):
    data, flag = callback.data.rsplit(":", 1)
    _, day_s, interval = data.split(":", 2)
    await callback.answer()
    await remove_keyboard(callback)
    try:
        await save_new_shift(callback.message, date.fromisoformat(day_s), interval, flag == "1")
    except ValueError as e:
        await callback.message.answer(str(e))


# ---------- /list, /month, /export ----------

@router.message(Command("list"))
async def cmd_list(message: Message, command: CommandObject):
    try:
        year, month = calc.parse_month(command.args)
    except ValueError as e:
        await message.answer(str(e))
        return
    rows = db.list_shifts(year, month)
    if not rows:
        await message.answer(f"За {month_title(year, month)} записів немає.")
        return
    lines = [f"Записи за {month_title(year, month)}:"]
    lines += [f"№{row['id']}  {row_text(row)}" for row in rows]
    total = sum(row["hours"] for row in rows)
    night = sum(row["night"] for row in rows)
    lines.append(f"\nУсього: {fmt_hours(total)} год (ніч {fmt_hours(night)}), змін: {len(rows)}")
    await message.answer("\n".join(lines))


@router.message(Command("month"))
async def cmd_month(message: Message, command: CommandObject):
    try:
        year, month = calc.parse_month(command.args)
    except ValueError as e:
        await message.answer(str(e))
        return
    s = await require_settings(message, MONTH_KEYS)
    if s is None:
        return
    rows, r = month_data(year, month, s)
    await message.answer(
        f"Підсумок за {month_title(year, month)} (змін: {len(rows)}):\n" + summary_text(r, s["tax_percent"])
    )


@router.message(Command("export"))
async def cmd_export(message: Message, command: CommandObject):
    try:
        year, month = calc.parse_month(command.args)
    except ValueError as e:
        await message.answer(str(e))
        return
    s = await require_settings(message, MONTH_KEYS)
    if s is None:
        return
    rows, summary = month_data(year, month, s)
    shifts = [{
        "day": date.fromisoformat(r["day"]), "start": r["start_time"], "end": r["end_time"],
        "lunch": bool(r["lunch"]), "net": r["hours"], "night": r["night"],
    } for r in rows]
    data = export.build_xlsx(shifts, summary)
    await message.answer_document(
        BufferedInputFile(data, filename=f"salary-{year:04d}-{month:02d}.xlsx"),
        caption=f"Зарплата за {month_title(year, month)}",
    )


# ---------- /edit, /delete ----------

def parse_id(text: str) -> int:
    if not text.isdigit():
        raise ValueError(f"Номер запису має бути цілим числом, отримано «{text}». Номери видно в /list.")
    return int(text)


@router.message(Command("edit"))
async def cmd_edit(message: Message, command: CommandObject):
    parts = (command.args or "").split()
    if len(parts) not in (1, 2):
        await message.answer(
            "Формат:\n/edit НОМЕР — показати запис і змінити обід\n"
            "/edit НОМЕР ЧАС-ЧАС або /edit НОМЕР ГОДИНИ — нові години\nПриклад: /edit 3 10:00-15:30"
        )
        return
    try:
        shift_id = parse_id(parts[0])
        row = db.get_shift(shift_id)
        if row is None:
            await message.answer(f"Запису №{shift_id} немає. Подивись номери в /list.")
            return

        if len(parts) == 1:
            # показуємо запис; для змін понад 4 до 6 год — кнопки обіду
            text = f"№{shift_id}: {row_text(row)}"
            if row["start_time"]:
                start, end = calc.parse_interval(f"{row['start_time']}-{row['end_time']}")
                if calc.lunch_rule(calc.duration_minutes(start, end)) == calc.LUNCH_OPTIONAL:
                    await message.answer(
                        f"{text}\n{lunch_variants(start, end)}.\nБув обід?",
                        reply_markup=lunch_keyboard(f"el:{shift_id}:{calc.format_interval(start, end)}"),
                    )
                    return
                text += "\nОбід для цієї зміни визначається автоматично (рівно 4 год — без обіду, понад 6 — з обідом)."
            await message.answer(text + "\nЗмінити години: /edit НОМЕР ЧАС-ЧАС або /edit НОМЕР ГОДИНИ")
            return

        token = parts[1]
        if calc.is_interval(token):
            start, end = calc.parse_interval(token)
            if calc.lunch_rule(calc.duration_minutes(start, end)) == calc.LUNCH_OPTIONAL:
                interval = calc.format_interval(start, end)
                await message.answer(
                    f"№{shift_id} → {interval}: {lunch_variants(start, end)}.\nБув обід?",
                    reply_markup=lunch_keyboard(f"el:{shift_id}:{interval}"),
                )
                return
            await apply_edit(message, shift_id, start, end, None)
        else:
            hours = calc.parse_hours(token)
            db.update_shift(shift_id, hours)
            await message.answer(f"Змінено №{shift_id}: {row_text(db.get_shift(shift_id))}")
    except ValueError as e:
        await message.answer(str(e))


async def apply_edit(message: Message, shift_id: int, start: int, end: int, lunch: bool | None) -> None:
    """Перераховує зміну з новим часом/обідом і зберігає."""
    sh = calc.shift_hours(start, end, lunch)
    if not db.update_shift(shift_id, sh["net"], sh["night"],
                           calc.format_time(start), calc.format_time(end), sh["lunch"]):
        await message.answer(f"Запису №{shift_id} немає. Подивись номери в /list.")
        return
    await message.answer(f"Змінено №{shift_id}: {row_text(db.get_shift(shift_id))}")


@router.callback_query(F.data.startswith("el:"))
async def cb_edit_lunch(callback: CallbackQuery):
    data, flag = callback.data.rsplit(":", 1)
    _, shift_id, interval = data.split(":", 2)
    await callback.answer()
    await remove_keyboard(callback)
    try:
        start, end = calc.parse_interval(interval)
        await apply_edit(callback.message, int(shift_id), start, end, flag == "1")
    except ValueError as e:
        await callback.message.answer(str(e))


@router.message(Command("delete"))
async def cmd_delete(message: Message, command: CommandObject):
    arg = (command.args or "").strip()
    if not arg:
        await message.answer("Формат: /delete НОМЕР\nНаприклад: /delete 3")
        return
    try:
        shift_id = parse_id(arg)
    except ValueError as e:
        await message.answer(str(e))
        return
    row = db.get_shift(shift_id)
    if row is None or not db.delete_shift(shift_id):
        await message.answer(f"Запису №{shift_id} немає. Подивись номери в /list.")
        return
    await message.answer(f"Видалено №{shift_id}: {row_text(row)}")


# ---------- /calc ----------

@router.message(Command("calc"))
async def cmd_calc(message: Message, command: CommandObject):
    try:
        items, norm = calc.parse_calc_args(command.args)
    except ValueError as e:
        await message.answer(f"{e}\nФормат: /calc ЧАС-ЧАС ... ГОДИНИ ... [норма=160]")
        return
    keys = ["rate", "tax_percent", "night_percent"] + (["overtime_coef"] if norm is not None else [])
    s = await require_settings(message, keys)
    if s is None:
        return

    # Опис кожної зміни
    lines = ["Розрахунок (без збереження):"]
    for i, (kind, value) in enumerate(items, 1):
        if kind == "hours":
            lines.append(f"{i}) {fmt_hours(value)} год (чисті, без обіду й ночі)")
            continue
        start, end = value
        interval = calc.format_interval(start, end)
        if calc.lunch_rule(calc.duration_minutes(start, end)) == calc.LUNCH_OPTIONAL:
            sh = calc.shift_hours(start, end, False)
            line = f"{i}) {interval}: {lunch_variants(start, end)}"
        else:
            sh = calc.shift_hours(start, end)
            line = f"{i}) {interval}: {fmt_hours(sh['net'])} год" + (" (з обідом)" if sh["lunch"] else "")
        if sh["night"]:
            line += f", ніч {fmt_hours(sh['night'])}"
        lines.append(line)

    def block(optional_lunch: bool) -> str:
        net, night = calc.items_totals(items, optional_lunch)
        r = calc.pay_summary(net, night, s["rate"], s["tax_percent"], s["night_percent"],
                             s["overtime_coef"], norm)
        return summary_text(r, s["tax_percent"])

    if calc.has_optional_lunch(items):
        lines += ["", "Якщо обіду не було (у змінах 4–6 год):", block(False),
                  "", "Якщо обід був:", block(True)]
    else:
        lines += ["", block(False)]
    await message.answer("\n".join(lines))


# ---------- введення значення налаштування ----------

@router.message(StateFilter(SettingsForm.value), F.text, ~F.text.startswith("/"))
async def on_setting_value(message: Message, state: FSMContext):
    queue = (await state.get_data()).get("queue", [])
    if not queue:
        await state.clear()
        return
    key = queue[0]
    try:
        value = calc.validate_setting(key, message.text)
    except ValueError as e:
        await message.answer(f"{e}\nСпробуй ще раз або /cancel.")
        return
    await save_and_continue(message, state, key, value)


@router.message()
async def fallback(message: Message):
    await message.answer("Не розумію. /start — список команд.")


# ---------- запуск ----------

async def run(token: str, owner_id: int) -> None:
    bot = Bot(token)
    dp = Dispatcher()
    dp.update.outer_middleware(OwnerOnly(owner_id))
    dp.include_router(router)
    await bot.set_my_commands([
        BotCommand(command="start", description="Привітання й довідка"),
        BotCommand(command="add", description="Записати зміну: /add ДАТА ЧАС-ЧАС"),
        BotCommand(command="list", description="Записи за місяць"),
        BotCommand(command="month", description="Підсумок за місяць"),
        BotCommand(command="calc", description="Швидкий розрахунок без збереження"),
        BotCommand(command="export", description="Excel за місяць"),
        BotCommand(command="edit", description="Змінити запис"),
        BotCommand(command="delete", description="Видалити запис"),
        BotCommand(command="settings", description="Налаштування"),
    ])
    logging.info("Бот запущено. Зупинити: Ctrl+C")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # Не логуємо кожне оновлення (щоб не писати в лог чужі звернення).
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)

    token = os.getenv("BOT_TOKEN", "").strip()
    owner = os.getenv("MY_ID", "").strip()
    if not token:
        print("BOT_TOKEN порожній. Впиши токен бота у файл .env і запусти знову.")
        sys.exit(1)
    if not owner.isdigit():
        print("MY_ID у файлі .env має бути твоїм числовим Telegram ID.")
        sys.exit(1)

    db.init_db()
    try:
        asyncio.run(run(token, int(owner)))
    except KeyboardInterrupt:
        print("Зупинено.")


if __name__ == "__main__":
    main()
