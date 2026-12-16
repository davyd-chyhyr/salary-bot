"""«Грошовик» — Telegram-бот для розрахунку зарплати.

Запуск: python bot.py (або start.bat). Токен береться з .env (BOT_TOKEN).
"""
import asyncio
import logging
import os
import sys
from datetime import date

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BotCommand, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from dotenv import load_dotenv

import calc
import db

# Назви налаштувань і значення, які бот лише ПРОПОНУЄ (кнопкою) — нічого не підставляється само.
SETTINGS_INFO = {
    "rate": ("Ставка за годину", None),
    "tax_percent": ("Податки, %", None),
    "overtime_coef": ("Коефіцієнт переробітку", 2.0),
    "shift_norm": ("Норма годин за зміну", 8.0),
}

PROMPTS = {
    "rate": "Введи ставку за годину (число, напр. 150 або 152,5):",
    "tax_percent": (
        "Введи загальний відсоток податків, які утримують із твоєї зарплати (від 0 до 99,99).\n"
        "Я не підставляю ставки сам — введи свої:"
    ),
    "overtime_coef": "Введи коефіцієнт переробітку (на скільки множиться ставка за години понад норму):",
    "shift_norm": "Введи норму годин за зміну (години понад неї — переробіток):",
}

HELP = (
    "Привіт! Я «Грошовик» — рахую зарплату за змінами.\n\n"
    "Команди:\n"
    "/settings — переглянути й змінити налаштування\n"
    "/add ДАТА ГОДИНИ — записати зміну (напр. /add 05.12 8 або /add 2026-12-05 7,5)\n"
    "/list [РРРР-ММ] — записи за місяць з номерами\n"
    "/month [РРРР-ММ] — підсумок за місяць\n"
    "/edit НОМЕР ГОДИНИ — змінити години в записі (напр. /edit 3 9)\n"
    "/delete НОМЕР — видалити запис\n"
    "/cancel — скасувати введення налаштувань\n\n"
    "Без [РРРР-ММ] береться поточний місяць."
)

WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "нд"]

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


# ---------- допоміжні функції ----------

def fmt_money(x: float) -> str:
    return f"{x:,.2f}".replace(",", " ")


def fmt_hours(x: float) -> str:
    return f"{round(x, 2):g}"


def settings_text(s: dict) -> str:
    lines = ["Налаштування:"]
    for key, (label, _) in SETTINGS_INFO.items():
        value = s[key]
        lines.append(f"• {label}: {fmt_hours(value) if value is not None else 'не задано'}")
    return "\n".join(lines)


def missing_settings(s: dict) -> list[str]:
    return [key for key in SETTINGS_INFO if s[key] is None]


def month_title(year: int, month: int) -> str:
    return f"{month:02d}.{year}"


async def ask_next(message: Message, state: FSMContext) -> None:
    """Питає наступне налаштування з черги або завершує введення."""
    data = await state.get_data()
    queue = data.get("queue", [])
    if not queue:
        await state.clear()
        await message.answer("Збережено ✅\n\n" + settings_text(db.get_settings()))
        return
    key = queue[0]
    await state.set_state(SettingsForm.value)
    suggestion = SETTINGS_INFO[key][1]
    keyboard = None
    text = PROMPTS[key]
    if suggestion is not None:
        text += f"\nПропоную {fmt_hours(suggestion)} — можеш натиснути кнопку або ввести своє."
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=f"Взяти {fmt_hours(suggestion)}", callback_data=f"suggest:{key}")
        ]])
    await message.answer(text, reply_markup=keyboard)


async def save_and_continue(message: Message, state: FSMContext, key: str, value: float) -> None:
    db.set_setting(key, value)
    data = await state.get_data()
    await state.update_data(queue=data.get("queue", [])[1:])
    await ask_next(message, state)


# ---------- команди ----------

@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(HELP)
    missing = missing_settings(db.get_settings())
    if missing:
        await message.answer("Спершу заповнимо налаштування. Це потрібно один раз, потім зміниш через /settings.")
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
        for key, (label, _) in SETTINGS_INFO.items()
    ])
    await message.answer(settings_text(db.get_settings()), reply_markup=keyboard)


@router.callback_query(F.data.startswith("edit:"))
async def cb_edit_setting(callback: CallbackQuery, state: FSMContext):
    key = callback.data.split(":", 1)[1]
    await callback.answer()
    if key not in SETTINGS_INFO:
        return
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
    await save_and_continue(callback.message, state, key, SETTINGS_INFO[key][1])


@router.message(Command("add"))
async def cmd_add(message: Message, command: CommandObject):
    parts = (command.args or "").split()
    if len(parts) != 2:
        await message.answer("Формат: /add ДАТА ГОДИНИ\nНаприклад: /add 05.12 8 або /add 2026-12-05 7,5")
        return
    try:
        day = calc.parse_date(parts[0])
        hours = calc.parse_hours(parts[1])
    except ValueError as e:
        await message.answer(str(e))
        return
    shift_id = db.add_shift(day, hours)
    await message.answer(f"Записано №{shift_id}: {day:%d.%m.%Y} — {fmt_hours(hours)} год.")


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
    norm = db.get_settings()["shift_norm"]
    lines = [f"Записи за {month_title(year, month)}:"]
    total = 0.0
    for row in rows:
        day = date.fromisoformat(row["day"])
        line = f"№{row['id']}  {day:%d.%m} ({WEEKDAYS[day.weekday()]}) — {fmt_hours(row['hours'])} год"
        if norm is not None:
            _, overtime = calc.split_shift(row["hours"], norm)
            if overtime > 0:
                line += f" (з них переробіток {fmt_hours(overtime)})"
        lines.append(line)
        total += row["hours"]
    lines.append(f"\nУсього: {fmt_hours(total)} год, змін: {len(rows)}")
    await message.answer("\n".join(lines))


@router.message(Command("month"))
async def cmd_month(message: Message, command: CommandObject):
    try:
        year, month = calc.parse_month(command.args)
    except ValueError as e:
        await message.answer(str(e))
        return
    s = db.get_settings()
    missing = missing_settings(s)
    if missing:
        names = ", ".join(SETTINGS_INFO[k][0].lower() for k in missing)
        await message.answer(f"Не заповнено: {names}. Задай через /settings.")
        return
    rows = db.list_shifts(year, month)
    r = calc.month_summary(
        [row["hours"] for row in rows], s["rate"], s["tax_percent"], s["overtime_coef"], s["shift_norm"]
    )
    await message.answer(
        f"Підсумок за {month_title(year, month)} (змін: {len(rows)}):\n"
        f"• Звичайні години: {fmt_hours(r['regular_hours'])}\n"
        f"• Години переробітку: {fmt_hours(r['overtime_hours'])}\n"
        f"• Сума до податків: {fmt_money(r['gross'])}\n"
        f"• Податки ({fmt_hours(s['tax_percent'])}%): {fmt_money(r['tax'])}\n"
        f"• На руки: {fmt_money(r['net'])}"
    )


def parse_id(text: str) -> int:
    if not text.isdigit():
        raise ValueError(f"Номер запису має бути цілим числом, отримано «{text}». Номери видно в /list.")
    return int(text)


@router.message(Command("edit"))
async def cmd_edit(message: Message, command: CommandObject):
    parts = (command.args or "").split()
    if len(parts) != 2:
        await message.answer("Формат: /edit НОМЕР ГОДИНИ\nНаприклад: /edit 3 9,5")
        return
    try:
        shift_id = parse_id(parts[0])
        hours = calc.parse_hours(parts[1])
    except ValueError as e:
        await message.answer(str(e))
        return
    old = db.get_shift(shift_id)
    if old is None or not db.update_shift(shift_id, hours):
        await message.answer(f"Запису №{shift_id} немає. Подивись номери в /list.")
        return
    day = date.fromisoformat(old["day"])
    await message.answer(
        f"Змінено №{shift_id} ({day:%d.%m.%Y}): {fmt_hours(old['hours'])} → {fmt_hours(hours)} год."
    )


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
    old = db.get_shift(shift_id)
    if old is None or not db.delete_shift(shift_id):
        await message.answer(f"Запису №{shift_id} немає. Подивись номери в /list.")
        return
    day = date.fromisoformat(old["day"])
    await message.answer(f"Видалено №{shift_id}: {day:%d.%m.%Y} — {fmt_hours(old['hours'])} год.")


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
        BotCommand(command="settings", description="Налаштування"),
        BotCommand(command="add", description="Записати зміну: /add ДАТА ГОДИНИ"),
        BotCommand(command="list", description="Записи за місяць"),
        BotCommand(command="month", description="Підсумок за місяць"),
        BotCommand(command="edit", description="Змінити запис: /edit НОМЕР ГОДИНИ"),
        BotCommand(command="delete", description="Видалити запис: /delete НОМЕР"),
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
