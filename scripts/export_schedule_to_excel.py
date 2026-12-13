from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "generated_schedule_september_2025.json"
DEFAULT_OUTPUT = ROOT / "generated_schedule_september_2025.xlsx"
DAY_NAMES = (
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
    "Воскресенье",
)


def _read_result(path: Path) -> dict[str, Any]:
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Не удалось прочитать JSON: {error}") from error
    if not isinstance(result, dict):
        raise ValueError("Корневой элемент JSON должен быть объектом.")
    schedule = result.get("schedule")
    if not isinstance(schedule, dict):
        raise ValueError('В JSON отсутствует объект "schedule".')
    for key in ("entries", "unscheduled"):
        if not isinstance(schedule.get(key), list):
            raise ValueError(f'В schedule отсутствует список "{key}".')
    return result


def _week_by_date(weeks: list[dict[str, Any]]) -> dict[date, int]:
    result = {}
    for week in weeks:
        start = date.fromisoformat(week["start"])
        end = date.fromisoformat(week["end"])
        number = int(week["week"])
        for day_number in range((end - start).days + 1):
            result[date.fromordinal(start.toordinal() + day_number)] = number
    return result


def _format_sheet(sheet, headers: list[str], *, highlight_rows: bool = False) -> None:
    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(bold=True, color="FFFFFF")
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    sheet.row_dimensions[1].height = 30

    for column, header in enumerate(headers, 1):
        values = [str(sheet.cell(row, column).value or "") for row in range(1, sheet.max_row + 1)]
        width = min(max(max((len(value) for value in values), default=0) + 2, 12), 60)
        sheet.column_dimensions[get_column_letter(column)].width = max(width, min(len(header) + 2, 60))

    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if highlight_rows:
                cell.fill = PatternFill("solid", fgColor="FCE4D6")


def _add_schedule_sheet(workbook: Workbook, result: dict[str, Any]) -> None:
    headers = [
        "Дата",
        "День недели",
        "Неделя модуля",
        "Пара",
        "Группы",
        "Дисциплина",
        "Тип занятия",
        "Код преподавателя",
        "Преподаватель",
        "Корпус",
        "Аудитория",
    ]
    sheet = workbook.active
    sheet.title = "Расписание"
    sheet.append(headers)
    weeks = result.get("weeks") or []
    week_by_date = _week_by_date(weeks)
    entries = result["schedule"]["entries"]
    entries.sort(key=lambda item: (item["date"], int(item["period"]), ", ".join(item["groups"])))

    for entry in entries:
        lesson_date = date.fromisoformat(entry["date"])
        sheet.append(
            [
                lesson_date,
                DAY_NAMES[lesson_date.weekday()],
                week_by_date.get(lesson_date),
                int(entry["period"]),
                ", ".join(entry["groups"]),
                entry["subject"],
                entry["lesson_type"],
                entry["teacher_code"],
                entry["teacher"],
                entry["building"],
                entry["room"],
            ]
        )
        sheet.cell(sheet.max_row, 1).number_format = "yyyy-mm-dd"
    _format_sheet(sheet, headers)


def _add_unscheduled_sheet(workbook: Workbook, result: dict[str, Any]) -> None:
    headers = [
        "Неделя модуля",
        "Дисциплина",
        "Тип занятия",
        "Группы",
        "Не распределено (часов)",
        "Причина",
    ]
    sheet = workbook.create_sheet("Не распределено")
    sheet.append(headers)
    for item in result["schedule"]["unscheduled"]:
        sheet.append(
            [
                item.get("week", ""),
                item.get("subject", ""),
                item.get("lesson_type", ""),
                ", ".join(item.get("groups", [])),
                item.get("hours_left", ""),
                item.get("reason", ""),
            ]
        )
    _format_sheet(sheet, headers, highlight_rows=True)


def _add_summary_sheet(workbook: Workbook, result: dict[str, Any]) -> None:
    sheet = workbook.create_sheet("Сводка")
    sheet.append(["Параметр", "Значение"])
    period = result.get("period") or {}
    sheet.append(["Период", f"{period.get('start', '')} — {period.get('end', '')}"])
    sheet.append(["Всего занятий в расписании", len(result["schedule"]["entries"])])
    sheet.append(["Нераспределённых занятий", len(result["schedule"]["unscheduled"])])
    sheet.append(["Модели в порядке перебора", ", ".join(result.get("models_tried_in_order", []))])
    sheet.append([])
    sheet.append(["Неделя", "Даты", "Модель", "Токены запроса", "Токены ответа"])
    for week in result.get("weeks") or []:
        usage = week.get("usage") or {}
        sheet.append(
            [
                week.get("week"),
                f"{week.get('start', '')} — {week.get('end', '')}",
                week.get("model", ""),
                usage.get("prompt_tokens", ""),
                usage.get("completion_tokens", ""),
            ]
        )
    for cell in sheet[1]:
        cell.fill = PatternFill("solid", fgColor="1F4E78")
        cell.font = Font(bold=True, color="FFFFFF")
    for row_number in (7,):
        for cell in sheet[row_number]:
            cell.fill = PatternFill("solid", fgColor="D9EAF7")
            cell.font = Font(bold=True)
    sheet.freeze_panes = "A2"
    for column, width in ((1, 30), (2, 34), (3, 48), (4, 18), (5, 18)):
        sheet.column_dimensions[get_column_letter(column)].width = width


def export_to_excel(input_path: Path, output_path: Path) -> None:
    result = _read_result(input_path)
    workbook = Workbook()
    _add_schedule_sheet(workbook, result)
    _add_unscheduled_sheet(workbook, result)
    _add_summary_sheet(workbook, result)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Экспорт результата генерации расписания в Excel.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    try:
        export_to_excel(args.input, args.output)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Ошибка экспорта: {error}", file=sys.stderr)
        return 1
    print(f"Excel-файл сохранён: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
