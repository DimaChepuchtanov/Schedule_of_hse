import json
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from generation.catalog import FREE_OPENROUTER_MODELS, resolve_model
from generation.engine import generate_schedule
from generation.exceptions import GenerationError
from generation.parsing import extract_json, normalize_schedule
from generation.providers import GIGACHAT_OAUTH_URL, ChatClient
from generation.reference_week import (
    build_reference_week_messages,
    load_reference_week,
    validate_reference_week_response,
)
from generation.sample import SAMPLE_PAYLOAD
from generation.scoring import evaluate
from project_manage.settings.config import Config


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
        self.assertTrue(
            all(key.startswith("openrouter:") and key.endswith(":free") for key in keys)
        )
        self.assertEqual(resolve_model("openai:gpt-4o-mini").provider, "openai")
        self.assertEqual(
            resolve_model("openrouter:new-lab/demo:free").model_id, "new-lab/demo:free"
        )
        self.assertEqual(resolve_model("gigachat:GigaChat-2-Max").provider, "gigachat")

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

    def test_gigachat_uses_oauth_token_and_chat_completion(self):
        oauth_response = BytesIO(
            json.dumps(
                {"access_token": "test-access-token", "expires_at": 4_102_444_800_000}
            ).encode()
        )
        completion_response = BytesIO(
            json.dumps(
                {
                    "model": "GigaChat-2-Max",
                    "choices": [{"message": {"content": '{"entries": [], "unscheduled": []}'}}],
                    "usage": {"total_tokens": 12},
                }
            ).encode()
        )
        with (
            patch.object(Config, "GIGACHAT_API_KEY", "test-authorization-key"),
            patch.object(Config, "GIGACHAT_SCOPE", "GIGACHAT_API_PERS"),
            patch(
                "generation.providers.urllib.request.urlopen",
                side_effect=[oauth_response, completion_response],
            ) as urlopen,
        ):
            result = ChatClient().complete(
                resolve_model("gigachat:GigaChat-2-Max"),
                [{"role": "user", "content": "test"}],
                max_tokens=777,
            )

        oauth_request = urlopen.call_args_list[0].args[0]
        chat_request = urlopen.call_args_list[1].args[0]
        self.assertEqual(oauth_request.full_url, GIGACHAT_OAUTH_URL)
        self.assertEqual(oauth_request.get_header("Authorization"), "Basic test-authorization-key")
        self.assertTrue(oauth_request.get_header("Rquid"))
        self.assertEqual(chat_request.get_header("Authorization"), "Bearer test-access-token")
        self.assertEqual(json.loads(chat_request.data)["max_tokens"], 777)
        self.assertEqual(result.model, "GigaChat-2-Max")
        self.assertEqual(result.usage, {"total_tokens": 12})

    def test_gigachat_ca_bundle_extends_default_trust_store(self):
        with (
            patch.object(Config, "GIGACHAT_CA_BUNDLE", "C:/certs/russian-ca.crt"),
            patch("generation.providers.ssl.create_default_context") as create_context,
        ):
            context = ChatClient._gigachat_ssl_context()

        self.assertIs(context, create_context.return_value)
        create_context.return_value.load_verify_locations.assert_called_once_with(
            cafile="C:/certs/russian-ca.crt"
        )

    def test_reference_week_fixture_contains_only_source_week_lessons(self):
        repository_root = Path(__file__).resolve().parents[2]
        metadata, dataset = load_reference_week(
            repository_root / "test_data" / "first_course_september_2025_week1_reference_input.json"
        )

        self.assertEqual(metadata["reference_period"], {"start": "2025-09-01", "end": "2025-09-07"})
        self.assertEqual(len(dataset["lesson_blocks"]), 186)
        self.assertEqual(sum(len(block["components"]) for block in dataset["lesson_blocks"]), 202)

    def test_reference_week_prompt_hides_original_placements(self):
        metadata = {
            "reference_period": {"start": "2025-09-01", "end": "2025-09-07"},
            "module_week_number": 1,
        }
        dataset = {
            "groups": [{"Код группы": "G1"}],
            "time_slots": [{"number": "1", "starts_at": "08:10", "ends_at": "09:30"}],
            "lesson_blocks": [
                {
                    "id": "block-1",
                    "source_date": "2025-09-01",
                    "source_period": 1,
                    "source_cell": "N4",
                    "groups": ["G1"],
                    "components": [
                        {
                            "id": "component-1",
                            "subject": "Subject",
                            "lesson_type": "Lecture",
                            "teachers": [{"code": "T1", "name": "Teacher"}],
                            "room": {"building": "B1", "number": "101"},
                        }
                    ],
                }
            ],
        }
        messages = build_reference_week_messages(metadata, dataset)

        self.assertIn('"block-1"', messages[1]["content"])
        self.assertNotIn('"source_date"', messages[1]["content"])
        self.assertNotIn('"source_period"', messages[1]["content"])
        self.assertNotIn('"source_cell"', messages[1]["content"])

    def test_reference_week_validator_detects_resource_conflicts(self):
        metadata = {
            "reference_period": {"start": "2025-09-01", "end": "2025-09-07"},
        }
        component = {
            "subject": "Subject",
            "lesson_type": "Lecture",
            "teachers": [{"code": "T1", "name": "Teacher"}],
            "room": {"building": "B1", "number": "101"},
        }
        dataset = {
            "time_slots": [{"number": "1"}],
            "teacher_days_off": {},
            "lesson_blocks": [
                {"id": "block-1", "groups": ["G1"], "components": [component]},
                {
                    "id": "block-2",
                    "groups": ["G1"],
                    "components": [
                        {
                            **component,
                            "teachers": [{"code": "T2", "name": "Other Teacher"}],
                            "room": {"building": "B1", "number": "102"},
                        }
                    ],
                },
            ],
        }
        response = {
            "assignments": [
                {"block_id": "block-1", "date": "2025-09-01", "period": 1},
                {"block_id": "block-2", "date": "2025-09-01", "period": 1},
            ],
            "unscheduled": [],
        }

        validation = validate_reference_week_response(dataset, metadata, response)

        self.assertFalse(validation["valid"])
        self.assertTrue(any("Group G1 conflicts" in issue for issue in validation["issues"]))
