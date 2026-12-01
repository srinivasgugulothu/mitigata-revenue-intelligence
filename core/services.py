"""Orchestration shared by the management command and the dashboard."""
import json
from pathlib import Path

from django.conf import settings

from core.analytics.engine import compute_all, to_json
from core.pipeline.run import load_clean, load_rules


def build_outputs(rules_path=None, out_dir=None):
    from core.exports import assets, charts, deck, docs, excel

    rules = load_rules(rules_path or settings.CONFIG_DIR / "business_rules.yaml")
    out = Path(out_dir or settings.OUTPUT_DIR)
    data = load_clean(settings.DATABASES["default"]["NAME"])
    R, ranked = compute_all(data, rules)
    mode = R["data_mode"]
    out.mkdir(parents=True, exist_ok=True)
    cdir = out / "charts"
    charts.build_all(R, cdir)
    spec = deck.build_spec(R, cdir)
    files = {
        "results_json": out / "results.json",
        "deck_pptx": out / f"board_deck_{mode}.pptx",
        "deck_pdf": out / f"board_deck_{mode}.pdf",
        "excel_model": out / f"gtm_capacity_model_{mode}.xlsx",
        "gtm_strategy_md": out / f"gtm_strategy_{mode}.md",
        "gtm_strategy_pdf": out / f"gtm_strategy_{mode}.pdf",
        "automation_md": out / f"automation_{mode}.md",
        "assets_dir": out / "assets",
    }
    to_json(R, files["results_json"])
    deck.write_pptx(spec, R, files["deck_pptx"])
    deck.write_pdf(spec, R, files["deck_pdf"])
    excel.write_workbook(R, ranked, data, rules, files["excel_model"])
    assets.write_assets(ranked, rules, R["crq"], mode, files["assets_dir"])
    docs.write_strategy(R, ranked, rules, files["gtm_strategy_md"], files["gtm_strategy_pdf"])
    docs.write_automation(R, rules, files["automation_md"])
    return {"mode": mode, "files": {k: str(v) for k, v in files.items()}}


def load_results():
    p = Path(settings.OUTPUT_DIR) / "results.json"
    if not p.exists():
        return None
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)
