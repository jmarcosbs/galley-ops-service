import json
import time
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from ai.evaluation import matches_expected
from ai.order_parser import parse_order
from ai.schemas import MenuSnapshot


class Command(BaseCommand):
    help = "Run explicitly requested paid Vertex evaluations with a synthetic menu."

    def add_arguments(self, parser):
        parser.add_argument("--fixtures", required=True)

    def handle(self, *args, **options):
        passed = total = 0
        for line in Path(options["fixtures"]).read_text().splitlines():
            if not line.strip():
                continue
            case = json.loads(line)
            started = time.monotonic()
            try:
                result = parse_order(
                    case["text"], MenuSnapshot.model_validate(case["menu"])
                )
                actual = result.model_dump(mode="json")
                success = matches_expected(actual, case["expected"])
            except Exception as exc:
                success = False
                self.stderr.write(f"{case['name']}: error {type(exc).__name__}")
            total += 1
            passed += success
            self.stdout.write(
                f"{case['name']}: {'PASS' if success else 'FAIL'} ({time.monotonic() - started:.2f}s)"
            )
        self.stdout.write(f"{passed}/{total} passed")
        if passed != total:
            raise CommandError("Evaluation cases failed")
