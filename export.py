"""Експорт місяця в Excel (.xlsx) через openpyxl. Без Telegram і без БД."""
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font


def build_xlsx(shifts: list[dict], summary: dict) -> bytes:
    """Створює книгу з двома листами й повертає її байтами.

    shifts — список словників: day (date), start, end (рядки або None), lunch (bool),
    net, night (години). summary — результат calc.pay_summary.
    """
    wb = Workbook()

    sheet = wb.active
    sheet.title = "Зміни"
    sheet.append(["Дата", "Початок", "Кінець", "Обід", "Чисті години", "Нічні години"])
    for s in shifts:
        sheet.append([
            s["day"],
            s["start"] or "",
            s["end"] or "",
            "так" if s["lunch"] else "ні",
            round(s["net"], 2),
            round(s["night"], 2),
        ])
    for row in sheet.iter_rows(min_row=2, max_col=1):
        row[0].number_format = "DD.MM.YYYY"

    totals = wb.create_sheet("Підсумки")
    totals.append(["Показник", "Значення"])
    for label, value in [
        ("Чисті години", summary["net_hours"]),
        ("Норма", summary["norm"]),
        ("Переробіток", summary["overtime_hours"]),
        ("Нічні години", summary["night_hours"]),
        ("Сума до податків", summary["gross"]),
        ("Податки", summary["tax"]),
        ("На руки", summary["net_pay"]),
    ]:
        totals.append([label, value])

    # Жирні заголовки й ширина колонок
    for ws, widths in ((sheet, [12, 10, 10, 8, 14, 14]), (totals, [20, 14])):
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for i, width in enumerate(widths):
            ws.column_dimensions[chr(ord("A") + i)].width = width

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
