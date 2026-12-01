from django.core.management.base import BaseCommand, CommandError

from core.services import build_submission


class Command(BaseCommand):
    help = "Build all deliverables + ONE combined submission PDF (refuses synthetic data)."

    def add_arguments(self, p):
        p.add_argument("--rules", default=None)
        p.add_argument("--github", default="<GITHUB_REPO_URL>")
        p.add_argument("--drive", default="<GOOGLE_DRIVE_URL>")
        p.add_argument("--allow-synthetic", action="store_true", help="testing only")

    def handle(self, *a, **o):
        try:
            res = build_submission(o["rules"], github=o["github"], drive=o["drive"],
                                   allow_synthetic=o["allow_synthetic"])
        except ValueError as e:
            raise CommandError(str(e))
        for k, v in res["files"].items():
            self.stdout.write(f"  {k:<18} {v}")
        self.stdout.write(self.style.SUCCESS(f"Submission PDF: {res['files']['submission_pdf']}"))
