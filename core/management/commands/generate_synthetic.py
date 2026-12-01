from django.conf import settings
from django.core.management.base import BaseCommand

from core.pipeline.synthetic import generate


class Command(BaseCommand):
    help = "Generate the deterministic SYNTHETIC demo dataset."

    def add_arguments(self, p):
        p.add_argument("--out", default=str(settings.BASE_DIR / "data" / "synthetic"))
        p.add_argument("--seed", type=int, default=42)

    def handle(self, *a, **o):
        out = generate(o["out"], seed=o["seed"])
        self.stdout.write(self.style.SUCCESS(f"Synthetic data written to {out}"))
