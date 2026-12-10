from datetime import date, datetime
from io import BytesIO
from uuid import UUID

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

META_SHEET = "_hse_schedule"
LESSON_SHEET = "_hse_lessons"
EDITOR_FORMAT = "hse-schedule-1"
LESSON_COLUMNS = (
    "uuid",
    "course",
    "date",
    "period",
    "raw",
    "teachers",
    "room",
    "building",
    "subgroup",
    "groups",
)


def _strings(values) -> list[str]:
    return [str(value) for value in values if value not in (None, "")]


def minutes(value: str) -> int:
    clock = datetime.strptime(value, "%H:%M")
    return clock.hour * 60 + clock.minute


def read_editor_workbook(workbook, filename: str) -> dict:
    records = workbook[META_SHEET].iter_rows(values_only=True)
    marker = next(records)
    if marker[:2] != ("format", EDITOR_FORMAT):
        raise ValueError("Неизвестный формат редактируемого расписания.")

    week = {}
    courses, days, times = [], [], []
    note = ""
    for tag, *values in records:
        match tag:
            case "week":
                week = {
                    "start": date.fromisoformat(values[0]).isoformat(),
                    "end": date.fromisoformat(values[1]).isoformat(),
                    "number": values[2],
                    "revision": values[3] or "",
                }
            case "note":
                note = values[0] or ""
            case "course":
                courses.append({"name": values[0], "groups": _strings(values[1:])})
            case "day":
                days.append({"date": date.fromisoformat(values[0]).isoformat(), "name": values[1]})
            case "period":
                period, start, end = values[:3]
                if type(period) is not int or period < 1 or minutes(end) <= minutes(start):
                    raise ValueError("В расписании указана некорректная пара.")
                times.append({"period": period, "start": start, "end": end})

    days_by_date = {day["date"] for day in days}
    periods = {slot["period"] for slot in times}
    groups_by_course = {course["name"]: set(course["groups"]) for course in courses}
    if not week or not days or not times or not courses:
        raise ValueError("В книге отсутствуют данные недели, пар или групп.")
    week_length = (date.fromisoformat(week["end"]) - date.fromisoformat(week["start"])).days
    if not 0 <= week_length <= 6 or any(
        not week["start"] <= day <= week["end"] for day in days_by_date
    ):
        raise ValueError("Дни выходят за пределы учебной недели.")
    if len(days_by_date) != len(days) or len(periods) != len(times):
        raise ValueError("В книге повторяются дни или номера пар.")

    entries, lesson_ids = [], set()
    for row in workbook[LESSON_SHEET].iter_rows(min_row=2, values_only=True):
        if not any(value is not None for value in row):
            continue
        identifier, course, day, period, raw, teachers, room, building, subgroup, *audience = row
        lesson_id = str(UUID(str(identifier)))
        groups = _strings(audience)
        if (
            lesson_id in lesson_ids
            or day not in days_by_date
            or type(period) is not int
            or period not in periods
            or not isinstance(raw, str)
            or not raw.strip()
            or not groups
            or not set(groups).issubset(groups_by_course.get(course, ()))
        ):
            raise ValueError("В книге есть занятие с некорректными данными.")
        lesson_ids.add(lesson_id)
        names = str(teachers).splitlines() if teachers else []
        entries.append(
            {
                "id": lesson_id,
                "course": course,
                "date": day,
                "period": period,
                "raw": raw,
                "groups": groups,
                "subgroup": str(subgroup or ""),
                "teachers": names,
                "teacher": ", ".join(names),
                "room": str(room or ""),
                "building": str(building or ""),
            }
        )

    if not entries:
        raise ValueError("В книге нет занятий.")
    return {
        "editor_format": EDITOR_FORMAT,
        "week": week,
        "courses": courses,
        "days": days,
        "times": times,
        "entries": entries,
        "note": note,
        "source": filename,
    }


def _append(sheet, values) -> None:
    sheet.append(values)
    for cell in sheet[sheet.max_row]:
        if cell.data_type == "f":
            cell.data_type = "s"


def write_editor_workbook(data: dict) -> bytes:
    workbook = Workbook()
    visible = workbook.active
    visible.title = "Расписание"
    meta = workbook.create_sheet(META_SHEET)
    lessons = workbook.create_sheet(LESSON_SHEET)
    meta.sheet_state = lessons.sheet_state = "hidden"
    try:
        week = data["week"]
        meta.append(["format", EDITOR_FORMAT])
        _append(meta, ["week", week["start"], week["end"], week["number"], week["revision"]])
        _append(meta, ["note", data["note"]])
        for course in data["courses"]:
            _append(meta, ["course", course["name"], *course["groups"]])
        for day in data["days"]:
            _append(meta, ["day", day["date"], day["name"]])
        for slot in data["times"]:
            _append(meta, ["period", slot["period"], slot["start"], slot["end"]])

        lessons.append(LESSON_COLUMNS)
        visible.append(["Дата", "Пара", "Курс", "Группы", "Подгруппа", "Аудитория", "Занятие"])
        for entry in sorted(data["entries"], key=lambda item: (item["date"], item["period"])):
            _append(
                lessons,
                [
                    entry["id"],
                    entry["course"],
                    entry["date"],
                    entry["period"],
                    entry["raw"],
                    "\n".join(entry["teachers"]),
                    entry["room"],
                    entry["building"],
                    entry["subgroup"],
                    *entry["groups"],
                ],
            )
            room = entry["room"]
            if entry["building"]:
                room = f"{room} [{entry['building']}]"
            _append(
                visible,
                [
                    entry["date"],
                    entry["period"],
                    entry["course"],
                    ", ".join(entry["groups"]),
                    entry["subgroup"],
                    room,
                    entry["raw"],
                ],
            )

        for cell in visible[1]:
            cell.font = Font(bold=True)
        for column, width in enumerate((14, 8, 18, 32, 13, 17, 65), start=1):
            visible.column_dimensions[get_column_letter(column)].width = width
        for cell in visible["G"][1:]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            visible.row_dimensions[cell.row].height = 15 * min(8, cell.value.count("\n") + 2)
        visible.freeze_panes = "C2"
        visible.auto_filter.ref = visible.dimensions

        stream = BytesIO()
        workbook.save(stream)
        return stream.getvalue()
    finally:
        workbook.close()
