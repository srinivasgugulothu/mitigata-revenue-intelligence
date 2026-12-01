"""Combined submission PDF: refuses synthetic data; builds one PDF when explicitly allowed (test only)."""
import pytest


def test_submission_pdf(synth_db, tmp_path):
    from django.conf import settings

    from core.services import build_submission

    old = settings.DATABASES["default"]["NAME"], settings.OUTPUT_DIR
    settings.DATABASES["default"]["NAME"], settings.OUTPUT_DIR = str(synth_db), tmp_path
    try:
        with pytest.raises(ValueError, match="SYNTHETIC"):
            build_submission(out_dir=tmp_path)
        res = build_submission(out_dir=tmp_path, github="GH_LINK", drive="DRIVE_LINK", allow_synthetic=True)
    finally:
        settings.DATABASES["default"]["NAME"], settings.OUTPUT_DIR = old
    pdf = (tmp_path / "submission_synthetic.pdf").read_bytes()
    assert pdf[:4] == b"%PDF" and len(pdf) > 50_000
    assert res["files"]["submission_pdf"].endswith("submission_synthetic.pdf")
