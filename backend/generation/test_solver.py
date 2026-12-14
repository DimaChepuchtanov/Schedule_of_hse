from __future__ import annotations

import unittest
from copy import deepcopy

from generation.scoring import evaluate
from generation.solver import solve_schedule


def _payload(
    *,
    hours: str = "2",
    slots: list[dict] | None = None,
    room_requirement: str = "",
    teacher_restriction: str = "",
    week_rules: list[dict] | None = None,
) -> dict:
    return {
        "week": {"start": "2025-09-01", "end": "2025-09-07", "number": 1},
        "groups": [
            {
                "Код группы": "G1",
                "Направление": "D1",
                "Курс": "1",
                "Численность": "10",
            }
        ],
        "study_plan": [
            {
                "Предмет": "Subject",
                "Направление": "D1",
                "Курс": "1",
                "Вид занятия": "Семинар",
                "Для кого": "G1",
                "Часы": hours,
                "Требования к аудитории": room_requirement,
            }
        ],
        "workload": [
            {
                "Предмет": "Subject",
                "Код преподавателя": "T1",
                "Преподаватель": "Teacher",
                "Лекции, часы": "0",
                "Семинары, часы": hours,
                "Ограничения": teacher_restriction,
                "Направление": "D1",
                "Курс": "1",
            }
        ],
        "rooms": [
            {
                "building": "B1",
                "number": "101",
                "capacity": 20,
                "room_type": "Обычная",
                "is_active": True,
            }
        ],
        "time_slots": slots or [{"number": "1", "starts_at": "08:10", "ends_at": "09:30"}],
        "week_rules": week_rules or [],
    }


def _block_payload() -> dict:
    return {
        "week": {"start": "2025-09-01", "end": "2025-09-01", "number": 1},
        "groups": [
            {
                "Код группы": "G1",
                "Направление": "D1",
                "Курс": "1",
                "Численность": "10",
            },
            {
                "Код группы": "G2",
                "Направление": "D1",
                "Курс": "1",
                "Численность": "10",
            },
        ],
        "time_slots": [{"number": "1", "starts_at": "08:10", "ends_at": "09:30"}],
        "lesson_blocks": [
            {
                "id": "block-1",
                "groups": ["G1"],
                "components": [
                    {
                        "subject": "Language A",
                        "teachers": [{"code": "T1", "name": "Teacher One"}],
                        "room": {"building": "B1", "number": "101"},
                        "subgroup": "1",
                    },
                    {
                        "subject": "Language B",
                        "teachers": [{"code": "T2", "name": "Teacher Two"}],
                        "room": {"building": "B1", "number": "102"},
                        "subgroup": "2",
                    },
                ],
            },
            {
                "id": "block-2",
                "groups": ["G2"],
                "components": [
                    {
                        "subject": "Subject",
                        "teachers": [{"code": "T1", "name": "Teacher One"}],
                        "room": {"building": "B1", "number": "103"},
                    }
                ],
            },
        ],
    }


class SolveScheduleTests(unittest.TestCase):
    def test_schedules_required_period(self):
        result = solve_schedule(_payload())
        self.assertEqual(result["status"], "OPTIMAL")
        self.assertEqual(result["summary"]["lesson_periods_scheduled"], 1)
        self.assertEqual(result["schedule"]["entries"][0]["groups"], ["G1"])

    def test_same_day_group_periods_are_consecutive(self):
        payload = _payload(
            hours="4",
            slots=[
                {"number": str(number), "starts_at": "08:10", "ends_at": "09:30"}
                for number in range(1, 9)
            ],
        )
        result = solve_schedule(payload)
        by_day: dict[str, list[int]] = {}
        for entry in result["schedule"]["entries"]:
            by_day.setdefault(entry["date"], []).append(int(entry["period"]))
        self.assertEqual(result["summary"]["lesson_periods_scheduled"], 2)
        for periods in by_day.values():
            ordered = sorted(periods)
            self.assertEqual(ordered[-1] - ordered[0] + 1, len(ordered))

    def test_saturday_allows_only_morning_periods(self):
        payload = _payload(
            hours="8",
            slots=[
                {"number": str(number), "starts_at": "08:10", "ends_at": "09:30"}
                for number in range(1, 9)
            ],
        )
        payload["week"]["start"] = "2025-09-06"
        payload["week"]["end"] = "2025-09-06"
        result = solve_schedule(payload)
        periods = [entry["period"] for entry in result["schedule"]["entries"]]
        self.assertTrue(periods)
        self.assertTrue(all(period <= 3 for period in periods))
        self.assertEqual(result["summary"]["lesson_periods_scheduled"], 3)
        self.assertEqual(result["summary"]["lesson_periods_unscheduled"], 1)

    def test_leaves_conflicting_demand_unscheduled(self):
        payload = _payload(hours="4")
        payload["week"]["end"] = "2025-09-01"
        result = solve_schedule(payload)
        self.assertEqual(result["summary"]["lesson_periods_scheduled"], 1)
        self.assertEqual(result["summary"]["lesson_periods_unscheduled"], 1)

    def test_applies_module_week_rule(self):
        payload = _payload(
            week_rules=[{"group": "G1", "subject": "Subject", "first_module_week": 4}]
        )
        result = solve_schedule(payload)
        self.assertEqual(result["summary"]["lesson_periods_requested"], 0)
        self.assertEqual(result["schedule"]["entries"], [])

    def test_online_class_does_not_consume_a_room(self):
        payload = _payload(room_requirement="Онлайн")
        payload["rooms"] = []
        result = solve_schedule(payload)
        self.assertEqual(result["summary"]["lesson_periods_scheduled"], 1)
        self.assertEqual(result["schedule"]["entries"][0]["room"], "")
        report = evaluate(payload, result["schedule"])
        self.assertEqual(report.hard, [])

    def test_respects_teacher_day_off(self):
        payload = _payload(teacher_restriction="Понедельник")
        result = solve_schedule(payload)
        self.assertEqual(result["summary"]["lesson_periods_scheduled"], 1)
        self.assertNotEqual(result["schedule"]["entries"][0]["date"], "2025-09-01")

    def test_scoring_keeps_teacher_budgets_separate_by_direction(self):
        payload = _payload()
        second_group = deepcopy(payload["groups"][0])
        second_group["Код группы"] = "G2"
        second_group["Направление"] = "D2"
        payload["groups"].append(second_group)

        second_plan_row = deepcopy(payload["study_plan"][0])
        second_plan_row["Направление"] = "D2"
        second_plan_row["Для кого"] = "G2"
        payload["study_plan"].append(second_plan_row)

        second_workload_row = deepcopy(payload["workload"][0])
        second_workload_row["Направление"] = "D2"
        payload["workload"].append(second_workload_row)

        result = solve_schedule(payload)
        report = evaluate(payload, result["schedule"])
        self.assertEqual(result["summary"]["lesson_periods_scheduled"], 2)
        self.assertEqual(report.hard, [])

    def test_schedules_parallel_subgroups_as_one_group_slot(self):
        payload = _block_payload()
        payload["lesson_blocks"] = payload["lesson_blocks"][:1]

        result = solve_schedule(payload)

        self.assertEqual(result["summary"]["blocks_scheduled"], 1)
        self.assertEqual(result["summary"]["lesson_periods_scheduled"], 2)
        self.assertEqual(
            {(entry["date"], entry["period"]) for entry in result["schedule"]["entries"]},
            {("2025-09-01", 1)},
        )

    def test_reference_blocks_respect_teacher_conflicts(self):
        result = solve_schedule(_block_payload())

        self.assertEqual(result["summary"]["blocks_scheduled"], 1)
        self.assertEqual(result["summary"]["blocks_unscheduled"], 1)


if __name__ == "__main__":
    unittest.main()
