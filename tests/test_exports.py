from pathlib import Path

import pytest
from openpyxl import load_workbook
from pptx import Presentation


@pytest.fixture(scope="module")
def built(synth_db, tmp_path_factory):
    from django.conf import settings

    out = tmp_path_factory.mktemp("out")
    old_db, old_out = settings.DATABASES["default"]["NAME"], settings.OUTPUT_DIR
    settings.DATABASES["default"]["NAME"], settings.OUTPUT_DIR = str(synth_db), out
    try:
        from core.services import build_outputs

        res = build_outputs(out_dir=out)
        yield res, out
    finally:
        settings.DATABASES["default"]["NAME"], settings.OUTPUT_DIR = old_db, old_out


def test_deck_limits_and_labels(built):
    res, out = built
    prs = Presentation(res["files"]["deck_pptx"])
    for s in prs.slides:
        txt = " ".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame)
        assert "DATA MODE: SYNTHETIC" in txt
    n_main = sum(1 for s in prs.slides
                 if not any(sh.has_text_frame and sh.text_frame.text.startswith("Appendix") for sh in s.shapes))
    assert n_main <= 12 and len(prs.slides) > n_main
    pdf = Path(res["files"]["deck_pdf"])
    assert pdf.exists() and pdf.read_bytes()[:4] == b"%PDF"


def test_excel_is_formula_driven(built):
    res, _ = built
    wb = load_workbook(res["files"]["excel_model"])
    for sheet in ("Assumptions", "Reps", "Hiring", "Capacity", "Targets", "Ranked_Expansion", "SKU_Recs"):
        assert sheet in wb.sheetnames
    formulas = sum(1 for ws in wb for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("="))
    assert formulas > 100
    assert str(wb["Capacity"]["B2"].value).startswith("=SUMIFS(")
    assert "RampCurve" in wb.defined_names and "Gap_Cr" in wb.defined_names
    assert "SYNTHETIC" in wb["README"]["A2"].value


def test_docs_cover_required_sections(built):
    res, _ = built
    md = Path(res["files"]["gtm_strategy_md"]).read_text(encoding="utf-8")
    for s in ("Outbound calling", "LinkedIn", "expansion", "Qualification", "Objection", "Discount governance",
              "Stage exit", "Handoffs", "CRM governance", "Dashboards", "30/60/90", "Personas", "DATA MODE: SYNTHETIC"):
        assert s.lower() in md.lower(), s
    assert "email campaign" not in md.lower().replace("no email campaigns", "")
    auto = Path(res["files"]["automation_md"]).read_text(encoding="utf-8")
    for s in ("mermaid", "Deterministic vs LLM", "stop", "scale", "Historical validation", "Cost per opp"):
        assert s.lower() in auto.lower(), s
    assert Path(res["files"]["gtm_strategy_pdf"]).read_bytes()[:4] == b"%PDF"
