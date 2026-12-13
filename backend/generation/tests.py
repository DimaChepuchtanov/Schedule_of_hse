from django.test import SimpleTestCase

from generation.catalog import FREE_OPENROUTER_MODELS, resolve_model
from generation.engine import generate_schedule
from generation.exceptions import GenerationError
from generation.parsing import extract_json, normalize_schedule
from generation.sample import SAMPLE_PAYLOAD
from generation.scoring import evaluate


class FakeClient:
    def __init__(self, text: str):
        self.text = text

    def complete(self, spec, messages):
        from generation.providers import ChatResult

        assert messages[0]["role"] == "system"
        assert "Compile a clash-free timetable" in messages[1]["content"]
        return ChatResult(text=self.text, model=spec.model_id, usage={})


def _valid_schedule() -> dict:
    return {
        "entries": [
            {
                "date": "2026-09-08",
                "period": 1,
                "groups": ["МБИ-01", "МБИ-02"],
                "subject": "Программирование",
                "lesson_type": "Лекция",
                "teacher_code": "teacher-001",
                "teacher": "Иванов Иван Иванович",
                "building": "Корпус 1",
                "room": "201",
            },
            {
                "date": "2026-09-07",
                "period": 1,
                "groups": ["МБИ-01"],
                "subject": "Программирование",
                "lesson_type": "Семинар",
                "teacher_code": "teacher-002",
                "teacher": "Петров Пётр Петрович",
                "building": "Корпус 1",
                "room": "202",
            },
            {
                "date": "2026-09-07",
                "period": 2,
                "groups": ["МБИ-02"],
                "subject": "Программирование",
                "lesson_type": "Семинар",
                "teacher_code": "teacher-002",
                "teacher": "Петров Пётр Петрович",
                "building": "Корпус 1",
                "room": "301",
            },
            {
                "date": "2026-09-09",
                "period": 1,
                "groups": ["МБИ-01", "МБИ-02"],
                "subject": "Дискретная математика",
                "lesson_type": "Лекция",
                "teacher_code": "teacher-001",
                "teacher": "Иванов Иван Иванович",
                "building": "Корпус 1",
                "room": "201",
            },
        ],
        "unscheduled": [],
    }


class GenerationContractTests(SimpleTestCase):
    def test_three_free_openrouter_models_are_registered(self):
        keys = [spec.key for spec in FREE_OPENROUTER_MODELS]
        self.assertEqual(len(keys), 3)
        self.assertTrue(all(key.startswith("openrouter:") and key.endswith(":free") for key in keys))
        self.assertEqual(resolve_model("openai:gpt-4o-mini").provider, "openai")
        self.assertEqual(resolve_model("openrouter:new-lab/demo:free").model_id, "new-lab/demo:free")

    def test_sample_payload_uses_import_column_names(self):
        self.assertIn("Код группы", SAMPLE_PAYLOAD["groups"][0])
        self.assertIn("Лекции, часы", SAMPLE_PAYLOAD["workload"][0])
        self.assertIn("Требования к аудитории", SAMPLE_PAYLOAD["study_plan"][0])

    def test_valid_sample_schedule_has_no_hard_conflicts(self):
        schedule = normalize_schedule(_valid_schedule())
        report = evaluate(SAMPLE_PAYLOAD, schedule)
        self.assertEqual(report.hard, [])
        self.assertTrue(report.feasible)

    def test_monday_restriction_and_json_fences(self):
        broken = _valid_schedule()
        broken["entries"][0]["date"] = "2026-09-07"
        payload = extract_json("```json\n" + __import__("json").dumps(broken) + "\n```")
        report = evaluate(SAMPLE_PAYLOAD, normalize_schedule(payload))
        self.assertTrue(any("unavailable" in item for item in report.hard))

    def test_engine_uses_the_prompt_and_model_interface(self):
        import json

        result = generate_schedule(
            SAMPLE_PAYLOAD,
            model="openrouter:google/gemma-4-31b-it:free",
            client=FakeClient(json.dumps(_valid_schedule())),
        )
        self.assertTrue(result.report.feasible)
        self.assertEqual(result.model.provider, "openrouter")

    def test_unknown_provider_is_rejected(self):
        with self.assertRaises(GenerationError):
            resolve_model("anthropic:claude")
