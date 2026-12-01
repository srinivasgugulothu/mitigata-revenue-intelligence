"""Orchestration shared by the management command and the dashboard."""
import json
from pathlib import Path

from django.conf import settings

from core.analytics.engine import compute_all, to_json
from core.pipeline.run import load_clean, load_rules


def build_submission(rules_path=None, out_dir=None, github="<GITHUB_REPO_URL>", drive="<GOOGLE_DRIVE_URL>",
                     allow_synthetic=False):
    """Build every deliverable, then ONE combined PDF: cover/links, board deck, GTM strategy,
    capacity model summary, automation. Refuses synthetic data unless allow_synthetic (tests only)."""
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    from core.analytics.common import cr
    from core.exports import deck, docs

    res = build_outputs(rules_path, out_dir, _keep=True)
    R, spec, rules = res.pop("_R"), res.pop("_spec"), res.pop("_rules")
    if R["data_mode"] != "real" and not allow_synthetic:
        raise ValueError("Submission PDF refused: pipeline ran in SYNTHETIC mode. Run run_pipeline --mode real first.")
    out = Path(res["files"]["results_json"]).parent
    path = out / f"submission_{R['data_mode']}.pdf"
    fc, rc = R["forecast"], R["reconciliation"]
    b = fc["scenarios"]["base"]
    cap_rows = "\n".join(
        f"| {p} | {a['attainment']:.1%} ({a['source']}) | {cr(fc['scenarios']['low']['capacity_by_pod'].get(p, 0))} | "
        f"{cr(b['capacity_by_pod'].get(p, 0))} | {cr(fc['scenarios']['high']['capacity_by_pod'].get(p, 0))} |"
        for p, a in sorted(fc["attainment"].items()))
    hires = "\n".join(f"| {h['pod']} | {h['role']} | {h['start']} | {h['count']} | {h['annual_quota_cr']} |"
                      for h in rules["capacity"].get("planned_hires") or [])
    cap_md = f"""# GTM capacity model - summary
DATA MODE: {R['data_mode'].upper()}. Full formula-driven workbook: {Path(res['files']['excel_model']).name} (see Google Drive link).
## Capacity by pod, FY remainder (INR Cr; capacity = ramped quota x attainment)
| Pod | Attainment | Low | Base | High |
|---|---|---|---|---|
{cap_rows}
## Hiring plan
| Pod | Role | Start | Count | Annual quota (Cr) |
|---|---|---|---|---|
{hires}
## Ramp curve (productivity by month after start)
{rules['capacity']['ramp_curve']}
## Forecast vs target
Target INR {cr(fc['target_paise'])} Cr; YTD actual INR {cr(fc['ytd_actual_paise'])} Cr; base FY total INR {cr(b['fy_total_paise'])} Cr; gap INR {cr(b['gap_to_target_paise'])} Cr.
Reconciliation level: {rc.get('level', 'deal')}; bridge balanced exactly (residual {rc['residual_paise']} paise).
"""
    with PdfPages(path) as pdf:
        fig = plt.figure(figsize=(8.27, 11.69))
        y = 0.9
        for txt, size, w in [("Revenue Intelligence & GTM Automation - Submission", 16, "bold"),
                             (f"DATA MODE: {R['data_mode'].upper()}   |   cutoff {rules['cutoff']}   |   "
                              f"fiscal year {rules['fiscal_year']['label']}", 10, "normal"),
                             ("", 10, "normal"), (f"GitHub repository: {github}", 10, "normal"),
                             (f"Google Drive (supporting files): {drive}", 10, "normal"), ("", 10, "normal"),
                             ("Contents", 12, "bold"), ("1. Board presentation", 10, "normal"),
                             ("2. GTM strategy (motions, ranked accounts, playbooks)", 10, "normal"),
                             ("3. GTM capacity model - summary (full Excel model on Drive)", 10, "normal"),
                             ("4. GTM automation (architecture, backtest, stop/scale rules)", 10, "normal"),
                             ("", 10, "normal"),
                             ("Confidentiality: produced locally; no data sent to external services.", 8, "normal")]:
            fig.text(0.08, y, txt, fontsize=size, weight=w)
            y -= 0.035
        pdf.savefig(fig)
        plt.close(fig)
        deck.write_pdf(spec, R, pdf)
        docs._md_to_pdf(Path(res["files"]["gtm_strategy_md"]).read_text(encoding="utf-8"), pdf, "GTM strategy")
        docs._md_to_pdf(cap_md, pdf, "GTM capacity model")
        docs._md_to_pdf(Path(res["files"]["automation_md"]).read_text(encoding="utf-8"), pdf, "GTM automation")
    res["files"]["submission_pdf"] = str(path)
    return res


def build_outputs(rules_path=None, out_dir=None, _keep=False):
    from core.exports import assets, charts, deck, docs, excel

    rules = load_rules(rules_path or settings.CONFIG_DIR / "business_rules.yaml")
    out = Path(out_dir or settings.OUTPUT_DIR)
    data = load_clean(settings.DATABASES["default"]["NAME"])
    from core.analytics.common import apply_data_overrides

    rules = apply_data_overrides(rules, data)  # hiring plan / ramp supplied as data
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
    res = {"mode": mode, "files": {k: str(v) for k, v in files.items()}}
    if _keep:
        res.update(_R=R, _spec=spec, _rules=rules)
    return res


def load_results():
    p = Path(settings.OUTPUT_DIR) / "results.json"
    if not p.exists():
        return None
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)
