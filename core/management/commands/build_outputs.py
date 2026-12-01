from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.services import build_outputs


class Command(BaseCommand):
    help = "Compute analytics and write deck (PPTX+PDF), Excel model, GTM docs, ranked accounts and assets."

    def add_arguments(self, p):
        p.add_argument("--rules", default=str(settings.CONFIG_DIR / "business_rules.yaml"))
        p.add_argument("--out", default=str(settings.OUTPUT_DIR))

    def handle(self, *a, **o):
        try:
            res = build_outputs(o["rules"], o["out"])
        except FileNotFoundError as e:
            raise CommandError(str(e))
        self.stdout.write(f"DATA MODE: {res['mode'].upper()}")
        for k, v in res["files"].items():
            self.stdout.write(f"  {k:<22} {v}")
        self.stdout.write(self.style.SUCCESS("Outputs built."))
