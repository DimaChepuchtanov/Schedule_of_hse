from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from generation.catalog import FREE_OPENROUTER_MODELS, GIGACHAT_MODELS, list_models, resolve_model
from generation.engine import generate_schedule
from generation.exceptions import GenerationError
from generation.sample import SAMPLE_PAYLOAD
from project_manage.settings.config import Config


class Command(BaseCommand):
    help = "Run the sample timetable through configured language models."

    def add_arguments(self, parser):
        parser.add_argument(
            "--model",
            action="append",
            dest="models",
            help="Model key, for example gigachat:GigaChat-2-Max. Repeatable.",
        )
        parser.add_argument(
            "--with-openai",
            action="store_true",
            help="Also call openai:gpt-4o-mini when OPENAI_API_KEY is set.",
        )
        parser.add_argument(
            "--with-gigachat",
            action="store_true",
            help="Also call the configured GigaChat model when GIGACHAT_API_KEY is set.",
        )

    def handle(self, *args, **options):
        keys = list(options["models"] or [spec.key for spec in FREE_OPENROUTER_MODELS])
        if options["with_openai"]:
            keys.append("openai:gpt-4o-mini")
        if options["with_gigachat"]:
            keys.extend(spec.key for spec in GIGACHAT_MODELS)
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
            if spec.provider == "gigachat" and not Config.GIGACHAT_API_KEY:
                self.stderr.write("  skipped: GIGACHAT_API_KEY is empty")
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
            raise CommandError(
                "No model was called. Set a provider API key or pass --model with a configured model."
            )
        self.stdout.write("")
        self.stdout.write("Summary")
        for key, feasible, detail in results:
            mark = "OK" if feasible else "FAIL"
            self.stdout.write(f"  {mark}  {key}  ({detail})")
