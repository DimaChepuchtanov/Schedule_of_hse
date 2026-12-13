from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from generation.catalog import FREE_OPENROUTER_MODELS, list_models, resolve_model
from generation.engine import generate_schedule
from generation.exceptions import GenerationError
from generation.sample import SAMPLE_PAYLOAD
from project_manage.settings.config import Config


class Command(BaseCommand):
    help = "Run the sample timetable through OpenRouter free models and optional OpenAI GPT."

    def add_arguments(self, parser):
        parser.add_argument(
            "--model",
            action="append",
            dest="models",
            help="Model key, for example openrouter:google/gemma-4-31b-it:free. Repeatable.",
        )
        parser.add_argument(
            "--with-openai",
            action="store_true",
            help="Also call openai:gpt-4o-mini when OPENAI_API_KEY is set.",
        )

    def handle(self, *args, **options):
        keys = list(options["models"] or [spec.key for spec in FREE_OPENROUTER_MODELS])
        if options["with_openai"]:
            keys.append("openai:gpt-4o-mini")
        self.stdout.write("Available catalog:")
        for spec in list_models():
            self.stdout.write(f"  {spec.key}  ({spec.label})")
        results = []
        for key in keys:
            spec = resolve_model(key)
            self.stdout.write("")
            self.stdout.write(f"→ {spec.key}")
            if spec.provider == "openrouter" and not Config.OPENROUTER_API_KEY:
                self.stderr.write("  skipped: OPENROUTER_API_KEY is empty")
                continue
            if spec.provider == "openai" and not Config.OPENAI_API_KEY:
                self.stderr.write("  skipped: OPENAI_API_KEY is empty")
                continue
            try:
                result = generate_schedule(SAMPLE_PAYLOAD, model=spec.key)
            except GenerationError as error:
                self.stderr.write(f"  error: {error}")
                results.append((spec.key, False, str(error)))
                continue
            report = result.report
            status = "feasible" if report.feasible else "conflicts"
            self.stdout.write(
                f"  {status}: placed={report.placed} unscheduled={report.unscheduled} "
                f"hard={len(report.hard)} soft={len(report.soft)}"
            )
            for line in report.hard[:8]:
                self.stdout.write(f"    hard: {line}")
            for line in report.soft[:4]:
                self.stdout.write(f"    soft: {line}")
            results.append((spec.key, report.feasible, f"{len(report.hard)} hard"))
        if not results:
            raise CommandError("No model was called. Set OPENROUTER_API_KEY or OPENAI_API_KEY.")
        self.stdout.write("")
        self.stdout.write("Summary")
        for key, feasible, detail in results:
            mark = "OK" if feasible else "FAIL"
            self.stdout.write(f"  {mark}  {key}  ({detail})")
