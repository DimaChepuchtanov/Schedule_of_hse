import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.core.signing import BadSignature
from django.test import RequestFactory, SimpleTestCase

from schedules.models.schedule import KindChoice

from .exceptions import GenerationError
from .notifications import notification_task_id
from .pipeline import PUBLISHED_BASE_REQUIRED
from .tasks import test_generate_base_schedule as generate_schedule_task
from .views import run_generation


class ScheduleKindTests(SimpleTestCase):
    def setUp(self):
        self.module = SimpleNamespace(starts_on=date(2025, 9, 1), ends_on=date(2025, 10, 24))
        self.user_id = uuid4()

    def run_request(self, **body):
        request = RequestFactory().post(
            "/api/generation/run/", body, content_type="application/json"
        )
        request.user = SimpleNamespace(is_authenticated=True, pk=self.user_id)
        request._dont_enforce_csrf_checks = True
        return run_generation(request)

    def test_weekly_request_requires_a_published_base_before_enqueueing(self):
        with (
            patch("generation.views.get_generation_module", return_value=self.module),
            patch("generation.views.test_generate_base_schedule.delay") as enqueue,
            patch("generation.views.base_schedule_status") as base_status,
        ):
            for status in ("missing", "unpublished"):
                with self.subTest(status=status):
                    base_status.return_value = status
                    response = self.run_request(kind=KindChoice.WEEKLY)
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(json.loads(response.content)["base_schedule_status"], status)
            enqueue.assert_not_called()

    def test_base_request_enqueues_without_checking_for_an_existing_base(self):
        with (
            patch("generation.views.get_generation_module", return_value=self.module),
            patch("generation.views.base_schedule_status") as base_status,
            patch("generation.views.active_model_key", return_value="solver:ortools"),
            patch("generation.views.test_generate_base_schedule.delay") as enqueue,
        ):
            enqueue.return_value.id = "base-task"
            response = self.run_request(kind=KindChoice.BASE)

        self.assertEqual(response.status_code, 200)
        ticket = json.loads(response.content)["notification_ticket"]
        self.assertEqual(notification_task_id(ticket, self.user_id), "base-task")
        with self.assertRaises(BadSignature):
            notification_task_id(ticket, uuid4())
        base_status.assert_not_called()
        self.assertEqual(enqueue.call_args.kwargs["kind"], KindChoice.BASE)
        self.assertIsNone(enqueue.call_args.kwargs["week_start"])

    def test_weekly_request_queues_the_selected_week_after_publication(self):
        with (
            patch("generation.views.get_generation_module", return_value=self.module),
            patch("generation.views.base_schedule_status", return_value="published") as base_status,
            patch("generation.views.active_model_key", return_value="solver:ortools"),
            patch("generation.views.test_generate_base_schedule.delay") as enqueue,
        ):
            enqueue.return_value.id = "weekly-task"
            response = self.run_request(kind=KindChoice.WEEKLY, week_start="2025-09-08")

        self.assertEqual(response.status_code, 200)
        base_status.assert_called_once_with(self.module)
        self.assertEqual(enqueue.call_args.kwargs["week_start"], "2025-09-08")

    def test_worker_checks_publication_before_running_the_solver(self):
        with (
            patch("generation.pipeline.build_solver_payload", return_value=(self.module, {})),
            patch("generation.pipeline.base_schedule_status", return_value="unpublished"),
            patch("generation.pipeline.solve_schedule") as solve,
        ):
            with self.assertRaisesMessage(GenerationError, PUBLISHED_BASE_REQUIRED):
                generate_schedule_task.run(kind=KindChoice.WEEKLY)

        solve.assert_not_called()
