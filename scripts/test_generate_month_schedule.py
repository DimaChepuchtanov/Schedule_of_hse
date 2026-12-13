import unittest
from datetime import date

from generate_month_schedule import GenerationError, _validate_schedule


def _dataset(hours: str = "2") -> dict:
    return {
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
                "Требования к аудитории": "",
            }
        ],
        "workload": [
            {
                "Предмет": "Subject",
                "Код преподавателя": "T1",
                "Преподаватель": "Teacher",
                "Лекции, часы": "0",
                "Семинары, часы": hours,
                "Ограничения": "",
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
        "time_slots": [{"number": "1", "starts_at": "08:10", "ends_at": "09:30"}],
        "week_rules": [],
    }


def _entry(period: int = 1) -> dict:
    return {
        "date": "2025-09-01",
        "period": period,
        "groups": ["G1"],
        "subject": "Subject",
        "lesson_type": "Семинар",
        "teacher_code": "T1",
        "teacher": "Teacher",
        "building": "B1",
        "room": "101",
    }


class ValidateScheduleTests(unittest.TestCase):
    def test_accepts_complete_valid_schedule(self):
        _validate_schedule(
            {"entries": [_entry()], "unscheduled": []},
            date(2025, 9, 1),
            date(2025, 9, 7),
            _dataset(),
            1,
        )

    def test_rejects_unaccounted_weekly_demand(self):
        with self.assertRaisesRegex(GenerationError, "Weekly demand mismatch"):
            _validate_schedule(
                {"entries": [], "unscheduled": []},
                date(2025, 9, 1),
                date(2025, 9, 7),
                _dataset(),
                1,
            )

    def test_rejects_noncanonical_unscheduled_groups(self):
        schedule = {
            "entries": [],
            "unscheduled": [
                {
                    "subject": "Subject",
                    "lesson_type": "Семинар",
                    "groups": ["Каждая группа"],
                    "hours_left": 2,
                    "reason": "No free slots",
                }
            ],
        }
        with self.assertRaisesRegex(GenerationError, "canonical group codes"):
            _validate_schedule(
                schedule,
                date(2025, 9, 1),
                date(2025, 9, 7),
                _dataset(),
                1,
            )

    def test_rejects_group_time_conflicts(self):
        with self.assertRaisesRegex(GenerationError, "conflicts"):
            _validate_schedule(
                {"entries": [_entry(), _entry()], "unscheduled": []},
                date(2025, 9, 1),
                date(2025, 9, 7),
                _dataset("4"),
                1,
            )

    def test_week_rule_suppresses_demand_before_start(self):
        dataset = _dataset()
        dataset["week_rules"] = [
            {"group": "G1", "subject": "Subject", "first_module_week": 4}
        ]
        _validate_schedule(
            {"entries": [], "unscheduled": []},
            date(2025, 9, 1),
            date(2025, 9, 7),
            dataset,
            3,
        )


if __name__ == "__main__":
    unittest.main()
