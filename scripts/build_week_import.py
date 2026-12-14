"""Build compact week-sized import workbooks from import_data/Направления.xlsx and Нагрузка.xlsx."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from resources.services import (
    EXAMPLE_ROWS,
    HEADER_HINTS,
    REQUIRED_FIELDS,
    parse_workbook,
)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "import_data"
OUT_DIRECTIONS = SOURCE / "Направления_неделя.xlsx"
OUT_WORKLOAD = SOURCE / "Нагрузка_неделя.xlsx"

COURSE = 1
DIRECTIONS = {"ИЯ", "РИС"}
MAX_HOURS = 4
COMPUTER_MARKERS = ("программирован", "информацион", "цифров")
NOTES = {
    "Глушков А.В.": "Глушков А.В.: проводить занятия только в корпусе 1, в корпус 3 не ставить.",
    "Сокерина А.В.": "Сокерина А.В.: ставить пары только по понедельникам, в другие дни недели нельзя.",
    "Кимерлинг А.С.": "Кимерлинг А.С.: не ставить пары раньше третьей, лучше после обеда.",
    "Плаксин М.А.": "Плаксин М.А.: не ставить первой парой.",
    "Иванов А.П.": "Иванов А.П.: не ставить пары в пятницу.",
}


def cell(row: tuple, index: int) -> str:
    value = row[index] if index < len(row) else None
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).replace("\xa0", " ").strip()


def load_rows(path: Path, sheet: str) -> tuple[tuple[str, ...], list[tuple]]:
    workbook = load_workbook(path, data_only=True)
    values = list(workbook[sheet].iter_rows(values_only=True))
    workbook.close()
    return tuple(cell(values[0], i) for i in range(len(values[0]))), values[1:]


def is_course_one(row: tuple, course_index: int) -> bool:
    return cell(row, course_index) == str(COURSE)


def room_for(subject: str, lesson_type: str) -> str:
    label = subject.casefold()
    if any(marker in label for marker in COMPUTER_MARKERS):
        return "Компьютерный класс"
    if "лекц" in lesson_type.casefold():
        return ""
    return ""


def cap_hours(raw: str) -> int:
    hours = int(raw or 0)
    if hours <= 0:
        return 0
    hours = min(hours, MAX_HOURS)
    return hours if hours % 2 == 0 else hours - 1


def split_language_audience(subject: str, audience: str, group_codes: list[str]) -> str:
    if "вт. яз" not in subject.casefold() or audience != "Каждая группа" or not group_codes:
        return audience
    if "китай" in subject.casefold():
        return group_codes[0]
    if "француз" in subject.casefold():
        return group_codes[-1]
    if "немец" in subject.casefold():
        return ""
    return audience


def write_workbook(path: Path, data_type: str, sheets: dict[str, list[tuple]]) -> None:
    workbook = Workbook()
    required_fill = PatternFill("solid", fgColor="D9EAD3")
    optional_fill = PatternFill("solid", fgColor="FFF2CC")
    header_alignment = Alignment(wrap_text=True, vertical="center")
    for index, (title, headers) in enumerate(EXAMPLE_ROWS[data_type].items()):
        sheet = workbook.active if index == 0 else workbook.create_sheet()
        sheet.title = title
        required = set(REQUIRED_FIELDS[title])
        for column, header in enumerate(headers, 1):
            current = sheet.cell(1, column, header)
            is_required = header in required
            current.fill = required_fill if is_required else optional_fill
            current.font = Font(bold=is_required)
            current.alignment = header_alignment
            status = "Обязательное поле." if is_required else "Необязательное поле."
            comment = Comment(f"{status} {HEADER_HINTS[header]}", "Импорт")
            comment.width = 280
            comment.height = 70
            current.comment = comment
            sheet.column_dimensions[get_column_letter(column)].width = max(len(header) + 4, 22)
        for row in sheets[title]:
            sheet.append(row)
        sheet.row_dimensions[1].height = 30
        sheet.auto_filter.ref = sheet.dimensions
        sheet.freeze_panes = "A2"
    workbook.save(path)


def main() -> None:
    _headers, group_rows = load_rows(SOURCE / "Направления.xlsx", "Группы")
    _, plan_rows = load_rows(SOURCE / "Направления.xlsx", "Учебный план")
    _, work_rows = load_rows(SOURCE / "Нагрузка.xlsx", "Нагрузка")

    groups = []
    groups_by_direction: dict[str, list[str]] = defaultdict(list)
    for row in group_rows:
        direction = cell(row, 0)
        if direction not in DIRECTIONS or not is_course_one(row, 1):
            continue
        code = cell(row, 2)
        groups.append((direction, COURSE, code, cell(row, 3), int(cell(row, 4) or 0)))
        groups_by_direction[direction].append(code)

    known_groups = {item[2] for item in groups}
    subjects_with_teachers = {
        (cell(row, 0), cell(row, 6), cell(row, 7))
        for row in work_rows
        if cell(row, 6) in DIRECTIONS and is_course_one(row, 7)
    }

    plan = []
    for row in plan_rows:
        direction = cell(row, 1)
        if direction not in DIRECTIONS or not is_course_one(row, 2):
            continue
        subject = cell(row, 0)
        if (subject, direction, str(COURSE)) not in subjects_with_teachers:
            continue
        hours = cap_hours(cell(row, 5))
        if not hours:
            continue
        audience = split_language_audience(
            subject, cell(row, 4), groups_by_direction[direction]
        )
        if not audience:
            continue
        if audience != "Каждая группа":
            codes = [code.strip() for code in audience.split(",") if code.strip()]
            if any(code not in known_groups for code in codes):
                continue
        lesson_type = cell(row, 3)
        plan.append(
            (
                subject,
                direction,
                COURSE,
                lesson_type,
                audience,
                hours,
                room_for(subject, lesson_type),
            )
        )

    demand: dict[tuple[str, str, str, str], int] = defaultdict(int)
    group_count = {direction: len(codes) for direction, codes in groups_by_direction.items()}
    for subject, direction, course, lesson_type, audience, hours, _room in plan:
        kind = "lecture" if "лекц" in lesson_type.casefold() else "seminar"
        copies = group_count[direction] if audience == "Каждая группа" else 1
        demand[subject, direction, str(course), kind] += hours * copies

    workload = []
    budget: dict[tuple[str, str, str, str], int] = defaultdict(int)
    for row in work_rows:
        direction = cell(row, 6)
        if direction not in DIRECTIONS or not is_course_one(row, 7):
            continue
        subject = cell(row, 0)
        name = cell(row, 2)
        lecture = cap_hours(cell(row, 3))
        seminar = cap_hours(cell(row, 4))
        if lecture == 0 and seminar == 0:
            continue
        note = NOTES.get(name, "")
        workload.append(
            [
                subject,
                cell(row, 1),
                name,
                lecture,
                seminar,
                note,
                direction,
                COURSE,
            ]
        )
        if lecture:
            budget[subject, direction, str(COURSE), "lecture"] += lecture
        if seminar:
            budget[subject, direction, str(COURSE), "seminar"] += seminar

    for key, needed in demand.items():
        have = budget.get(key, 0)
        if have >= needed:
            continue
        subject, direction, course, kind = key
        field = 3 if kind == "lecture" else 4
        candidates = [
            row
            for row in workload
            if row[0] == subject and row[6] == direction and str(row[7]) == course
        ]
        if not candidates:
            continue
        candidates.sort(key=lambda row: int(row[field]), reverse=True)
        candidates[0][field] = int(candidates[0][field]) + (needed - have)

    write_workbook(
        OUT_DIRECTIONS,
        "directions",
        {"Группы": groups, "Учебный план": plan},
    )
    write_workbook(OUT_WORKLOAD, "workload", {"Нагрузка": workload})

    from openpyxl import load_workbook as reload

    directions_book = reload(OUT_DIRECTIONS, read_only=True, data_only=True)
    workload_book = reload(OUT_WORKLOAD, read_only=True, data_only=True)
    directions_payload, directions_errors = parse_workbook(directions_book, "directions")
    workload_payload, workload_errors = parse_workbook(workload_book, "workload")
    directions_book.close()
    workload_book.close()
    notes = sum(1 for row in workload if row[5])
    print(OUT_DIRECTIONS.name, "groups", len(directions_payload["groups"]), "plan", len(directions_payload["study_plan"]), "errors", directions_errors)
    print(OUT_WORKLOAD.name, "workload", len(workload_payload["workload"]), "notes", notes, "errors", workload_errors)
    print("hours plan", sum(int(row["Часы"]) for row in directions_payload["study_plan"]))


if __name__ == "__main__":
    main()
