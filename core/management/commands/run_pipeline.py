from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.pipeline.mapping import MappingError
from core.pipeline.run import run_pipeline


class Command(BaseCommand):
    help = "Map -> validate -> clean -> SQLite. Rerunnable; prints counts only (never row values)."

    def add_arguments(self, p):
        p.add_argument("--data", required=True)
        p.add_argument("--mapping", default=str(settings.CONFIG_DIR / "schema_mapping.yaml"))
        p.add_argument("--rules", default=str(settings.CONFIG_DIR / "business_rules.yaml"))
        p.add_argument("--mode", choices=["synthetic", "real"], required=True)

    def handle(self, *a, **o):
        db = settings.DATABASES["default"]["NAME"]
        try:
            m = run_pipeline(o["data"], o["mapping"], o["rules"], db, o["mode"])
        except MappingError as e:
            raise CommandError(str(e))
        self.stdout.write(f"DATA MODE: {m['mode'].upper()}   db={db}")
        for e, n in m["clean_rows"].items():
            self.stdout.write(f"  {e:<18} raw={m['raw_rows'].get(e, 0):>6}  clean={n:>6}")
        self.stdout.write(f"  validation issues: {sum(r['n'] for r in m['issues_by_rule'])} "
                          f"(see dashboard > Data Quality)")
        if m["missing_optional"]:
            self.stdout.write(self.style.WARNING(f"  optional entities not provided: {m['missing_optional']}"))
        self.stdout.write(self.style.SUCCESS("Pipeline complete."))
