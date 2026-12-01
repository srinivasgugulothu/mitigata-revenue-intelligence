"""Board deck: one slide spec -> editable PPTX and PDF (matplotlib, no LibreOffice).

<= 12 main slides + appendix. Every slide footer carries the DATA MODE label.
"""
import textwrap

import matplotlib

matplotlib.use("Agg")
import matplotlib.image as mpimg  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from pptx import Presentation  # noqa: E402
from pptx.dml.color import RGBColor  # noqa: E402
from pptx.util import Inches, Pt  # noqa: E402

from core.analytics.common import cr  # noqa: E402

MAX_MAIN = 12


def _pct(x):
    return "n/a" if x is None else f"{x:.1%}"


def mode_label(R):
    return ("DATA MODE: SYNTHETIC (illustrative - not real results)" if R["data_mode"] == "synthetic"
            else "DATA MODE: REAL (confidential)")


def build_spec(R, charts):
    fc, k, rc = R["forecast"], R["kpis"]["company"], R["reconciliation"]
    sc = fc["scenarios"]
    t = R["rules"]["target"]["amount_cr"]
    ms = rc["match_stats"]
    S = []
    S.append({"title": "FY27 revenue outlook & board asks",
              "subtitle": f"Cutoff {R['rules']['cutoff']} | target ₹{t} Cr | basis: {R['rules']['basis']['bookings_source']} "
                          f"bookings, {'excl.' if R['rules']['basis']['exclude_gst'] else 'incl.'} GST",
              "bullets": [f"YTD (Apr–Oct) bookings ₹{cr(fc['ytd_actual_paise'])} Cr = {fc['ytd_actual_paise'] / fc['target_paise']:.0%} of target",
                          f"FY27 scenarios: Low ₹{cr(sc['low']['fy_total_paise'])} Cr | Base ₹{cr(sc['base']['fy_total_paise'])} Cr | "
                          f"High ₹{cr(sc['high']['fy_total_paise'])} Cr",
                          f"Base gap to target: ₹{cr(sc['base']['gap_to_target_paise'])} Cr "
                          f"({'shortfall' if sc['base']['gap_to_target_paise'] > 0 else 'surplus if negative'})"]
              + [f"Ask: {a['ask']}" for a in R["asks"][:3]]})
    S.append({"title": "CRM vs finance bookings: quantified bridge",
              "image": charts / "bridge.png",
              "bullets": [f"Bridge balances to the paise (residual {rc['residual_paise']})",
                          f"{ms['matched_in_period']}/{ms['crm_won_in_period']} CRM wins matched 1:1 in period "
                          f"({_pct(ms['match_rate_count'])}); {ms['matched_equal_value']} at equal value",
                          f"Match methods: {ms['by_method']}",
                          "Ambiguous groups isolated, never auto-resolved; no fuzzy matching"]})
    S.append({"title": "Company KPIs (FY27 YTD)", "table": {
        "cols": ["Metric", "Value", "Numerator / denominator", "n / flag"],
        "rows": [["Bookings", f"₹{cr(k['bookings_paise'])} Cr", f"{k['bookings_n']} bookings", ""],
                 ["CRM won", f"₹{cr(k['crm_won_paise'])} Cr", f"{k['crm_won_n']} deals", ""],
                 ["Open pipeline (raw / weighted)", f"₹{cr(k['pipeline_open_paise'])} / ₹{cr(k['pipeline_weighted_paise'])} Cr",
                  f"{k['pipeline_open_n']} deals", ""],
                 ["Win rate (count)", _pct(k["win_rate_count"]["value"]),
                  f"{k['win_rate_count']['num']} / {k['win_rate_count']['den']}", k["win_rate_count"]["flag"]],
                 ["Win rate (value)", _pct(k["win_rate_value"]["value"]),
                  f"₹{cr(k['win_rate_value']['num'])} / ₹{cr(k['win_rate_value']['den'])} Cr", k["win_rate_value"]["flag"]],
                 ["Sales cycle median / P75", f"{k['cycle_median_days']} / {k['cycle_p75_days']} days", f"{k['cycle_n']} won deals", k["cycle_flag"]],
                 ["Collection rate", _pct(k["collection_rate"]["value"]),
                  f"₹{cr(k['collection_rate']['num'])} / ₹{cr(k['collection_rate']['den'])} Cr", k["collection_rate"]["flag"]],
                 ["DSO / AR outstanding", f"{k['dso_days']} days / ₹{cr(k['ar_outstanding_paise'])} Cr", "", ""]]}})
    pods = R["kpis"]["pods"]
    S.append({"title": "Pod performance", "image": charts / "pods.png", "table": {
        "cols": ["Pod", "Bookings ₹Cr", "Win rate (n)", "Cycle med.", "Collection", "Attainment"],
        "rows": [[p, cr(v["bookings_paise"]), f"{_pct(v['win_rate_count']['value'])} ({v['win_rate_count']['n']})",
                  v["cycle_median_days"], _pct(v["collection_rate"]["value"]),
                  _pct(fc["attainment"].get(p, {}).get("attainment"))] for p, v in pods.items()
                 if v["bookings_paise"] or v["pipeline_open_paise"]]}})
    S.append({"title": "FY27 forecast: low / base / high vs ₹%s Cr" % t, "image": charts / "scenarios.png",
              "bullets": [f"{n.title()}: ₹{cr(s['fy_total_paise'])} Cr ({s['attainment_of_target']:.0%}); conv x{s['assumptions']['conversion_mult']}, "
                          f"new-pipe x{s['assumptions']['new_pipe_mult']}, slip +{s['assumptions']['slip_days']}d, "
                          f"hires delayed {s['assumptions']['hiring_delay_months']}m, cap={s['assumptions']['capacity']}"
                          for n, s in sc.items()]
              + ["Scenarios are explicit assumption sets, not statistical percentiles",
                 f"Confidence: open pipeline {fc['confidence']['a_open_pipeline']}, new pipeline {fc['confidence']['b_new_pipeline']}, "
                 f"automation {fc['confidence']['d_automation']}"]})
    months = fc["months"]
    pods_m = sorted({r["pod"] for r in sc["base"]["by_month_pod"]})
    rows = []
    for p in pods_m:
        vals = [sum(r["paise"] for r in sc["base"]["by_month_pod"] if r["pod"] == p and r["month"] == m) for m in months]
        rows.append([p] + [cr(v) for v in vals] + [cr(sum(vals))])
    tot = [sum(r["paise"] for r in sc["base"]["by_month_pod"] if r["month"] == m) for m in months]
    rows.append(["Total"] + [cr(v) for v in tot] + [cr(sum(tot))])
    S.append({"title": "Base projection by month and pod (Nov 2026 – Mar 2027, ₹ Cr)", "image": charts / "monthly.png",
              "table": {"cols": ["Pod"] + [m[:7] for m in months] + ["Total"], "rows": rows}})
    b = sc["base"]
    S.append({"title": "Capacity constraints", "image": charts / "capacity.png",
              "bullets": [f"Capacity = ramped quota x historical attainment; cap removed ₹{cr(sum(b['capacity_reduction_by_pod'].values()))} Cr (base)"]
              + [f"{p}: attainment {_pct(v['attainment'])} on ₹{cr(v['ramped_quota_paise'])} Cr ramped quota YTD"
                 for p, v in fc["attainment"].items()]
              + [f"Coverage: open pipeline {fc['coverage']['coverage_ratio']}x remaining target; at historical value win rate "
                 f"{_pct(fc['coverage']['historical_value_win_rate'])} need ₹{cr(fc['coverage']['required_pipeline_at_hist_win_rate_paise'])} Cr"]})
    S.append({"title": "Key findings (evidence-backed)",
              "bullets": [f"{f['title']} - impact ₹{cr(f['impact_paise'])} Cr. {f['detail']} [n={f['n']}; {f['denominator']}; owner: {f['owner']}]"
                          for f in R["findings"]]})
    S.append({"title": "Risks to the forecast", "table": {"cols": ["Risk", "Quantified exposure", "Mitigation"],
                                                         "rows": [[r["risk"], r["metric"], r["mitigation"]] for r in R["risks"]]}})
    rn = R["ranked_counts"]
    S.append({"title": "GTM plan: three motions, one primary automation pilot",
              "bullets": [f"Existing-client expansion (automation pilot): {rn['expansion']} eligible customers ranked; "
                          f"CRQ evidence verdict: {R['crq']['verdict']} (win rate {_pct(R['crq']['win_rate'])}, n={R['crq']['n']})",
                          f"Outbound calling: {rn['outbound_calling']} ranked prospects; LinkedIn: {rn['linkedin']} ranked prospects (no email campaigns)",
                          "Qualification (MEDDPICC-lite), stage exit criteria, discount governance and AE->AM handoffs standardised",
                          "30 days: data & CRM governance + pilot launch | 60 days: first stop/scale gate | 90 days: scale winners, re-forecast"]})
    a = R["automation"]
    be = R["backtests"]["expansion"]
    S.append({"title": "Automation impact & controls", "image": charts / "backtest.png",
              "bullets": [f"Historical validation (T0={be.get('t0')}): top-20 precision "
                          f"{next((x['precision'] for x in be.get('at_k', []) if x['k'] == 20), 'n/a')} vs base rate {be.get('base_rate')}",
                          f"Plan: {a['funnel_per_week']['accounts']} accounts/wk -> {a['funnel_per_week']['opps']} opps/wk; "
                          f"{a['expected_opps_in_fy']} opps in FY; ₹{cr(a['contribution_paise'])} Cr contribution (High only)",
                          f"Cost: ₹{a['cost']['deterministic_inr']:,} deterministic (LLM optional ₹{a['cost']['optional_llm_inr']:,}); "
                          f"₹{a['cost']['cost_per_opp_inr']:,} per opp",
                          f"Stop if meeting rate < {a['stop_scale']['stop_if_meeting_rate_below']:.0%}; scale if > "
                          f"{a['stop_scale']['scale_if_meeting_rate_above']:.0%} after {a['stop_scale']['min_weeks_before_decision']} weeks"]})
    S.append({"title": "Board asks", "table": {"cols": ["Ask", "Detail", "Owner"],
                                               "rows": [[x["ask"], x["detail"], x["owner"]] for x in R["asks"]]}})
    assert len(S) <= MAX_MAIN
    for s in S:
        s["main"] = True
    # ---------------- appendix ----------------
    kd = R["kpis"]["definitions"]
    S.append({"title": "Appendix A1 - Definitions", "bullets": [f"{a}: {b}" for a, b in kd.items()]
              + ["Reconciliation: exact keys only (CRM opp ID, then exact account+amount+month); n:1 / 1:n / n:m isolated as ambiguous",
                 "Forecast = YTD + (a) open pipeline x learned stage p x empirical timing + (b) not-yet-created pipeline yield "
                 "+ (c) pending finance bookings + (d) automation (High only); (a)+(b)+(d) capped at capacity"]})
    S.append({"title": "Appendix A2 - Data quality", "table": {"cols": ["Entity", "Rule", "Action", "Rows"],
                                                              "rows": [[i["entity"], i["rule"], i["action"], i["n"]] for i in R["issues"]]}})
    S.append({"title": "Appendix A3 - Learned stage win probabilities (as of cutoff)", "table": {
        "cols": ["Type", "Stage", "p(win)", "n", "Source"],
        "rows": [[x["opp_type"], x["stage"], x["p"], x["n"], x["source"]] for x in fc["stage_model"] if x["opp_type"] == "*"]}})
    bt = fc["backtest"]
    if bt.get("available"):
        S.append({"title": f"Appendix A4 - Forecast backtest (as of {bt['as_of']})", "table": {
            "cols": ["Month", "Predicted ₹Cr", "Actual ₹Cr"],
            "rows": [[m["month"][:7], cr(m["pred_paise"]), cr(m["actual_paise"])] for m in bt["months"]]
            + [["Total", cr(bt["pred_total_paise"]), cr(bt["actual_total_paise"])]]},
            "bullets": [f"Error {bt['error_pct']}% total; monthly MAPE {bt['mape_monthly_pct']}%; basis {bt['basis']}"]})
    c = R["crq"]
    S.append({"title": "Appendix A5 - CRQ evidence", "bullets": [
        f"Verdict: {c['verdict']} | CRQ expansion win rate {_pct(c['win_rate'])} (n={c['n']})",
        "Other SKUs: " + "; ".join(f"{s} {_pct(v['win_rate'])} (n={v['n']})" for s, v in c["other_sku_win_rates"].items()),
        f"Installed prevalence {_pct(c['installed_prevalence'])}; strongest co-ownership lift from {c['top_lift_from']}",
        "Policy: CRQ is a primary recommendation only when verdict = supported"]})
    return S


def _num(spec, i):
    n_main = sum(1 for s in spec if s.get("main"))
    return str(i) if i <= n_main else f"Appendix {i - n_main}"


# ---------------- PPTX ----------------
def _tb(slide, x, y, w, h, text, size=12, bold=False, color=(31, 41, 55)):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    lines = text if isinstance(text, list) else [text]
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = ln
        p.font.size = Pt(size)
        p.font.bold = bold
        p.font.color.rgb = RGBColor(*color)
    return box


def write_pptx(spec, R, path):
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]
    for i, s in enumerate(spec, 1):
        sl = prs.slides.add_slide(blank)
        _tb(sl, 0.5, 0.3, 12.3, 0.7, s["title"], 24, True)
        if s.get("subtitle"):
            _tb(sl, 0.5, 0.95, 12.3, 0.4, s["subtitle"], 12, color=(107, 114, 128))
        top = 1.4
        has_img = s.get("image") and s["image"].exists()
        if s.get("bullets"):
            w = 5.8 if has_img else 12.3
            _tb(sl, 0.5, top, w, 3.5 if s.get("table") else 5.3, ["• " + b for b in s["bullets"]], 12 if not has_img else 11)
        if has_img:
            sl.shapes.add_picture(str(s["image"]), Inches(6.6 if s.get("bullets") else 0.5) if not s.get("table") else Inches(6.9),
                                  Inches(top), width=Inches(6.3 if s.get("bullets") or s.get("table") else 9))
        if s.get("table"):
            cols, rows = s["table"]["cols"], s["table"]["rows"][:14]
            tw = 6.2 if has_img else 12.3
            ty = top if not s.get("bullets") else 5.0
            shape = sl.shapes.add_table(len(rows) + 1, len(cols), Inches(0.5), Inches(ty), Inches(tw),
                                        Inches(0.3 * (len(rows) + 1)))
            tbl = shape.table
            for j, c in enumerate(cols):
                tbl.cell(0, j).text = str(c)
            for r_i, row in enumerate(rows, 1):
                for j, v in enumerate(row):
                    tbl.cell(r_i, j).text = "" if v is None else str(v)
            for r_i in range(len(rows) + 1):
                for j in range(len(cols)):
                    for p in tbl.cell(r_i, j).text_frame.paragraphs:
                        p.font.size = Pt(9 if len(cols) > 4 else 10)
        _tb(sl, 0.5, 7.05, 9, 0.3, mode_label(R), 9, color=(220, 38, 38) if R["data_mode"] == "synthetic" else (107, 114, 128))
        _tb(sl, 11.8, 7.05, 1.2, 0.3, _num(spec, i), 9, color=(107, 114, 128))
    prs.save(path)
    return len(spec)


# ---------------- PDF ----------------
def write_pdf(spec, R, path, png_dir=None):
    """png_dir: optionally also save each slide as PNG (previews)."""
    from core.exports.docs import pdf_target

    with pdf_target(path) as pdf:
        for i, s in enumerate(spec, 1):
            fig = plt.figure(figsize=(13.333, 7.5))
            fig.text(0.04, 0.93, s["title"], fontsize=20, weight="bold", color="#1f2937")
            if s.get("subtitle"):
                fig.text(0.04, 0.885, s["subtitle"], fontsize=11, color="#6b7280")
            has_img = s.get("image") and s["image"].exists()
            y = 0.83
            if s.get("bullets"):
                width = 62 if has_img else 140
                for b in s["bullets"]:
                    wrapped = textwrap.wrap(b, width)
                    for j, ln in enumerate(wrapped):
                        fig.text(0.045, y, ("• " if j == 0 else "   ") + ln, fontsize=10.5, color="#1f2937", va="top")
                        y -= 0.035
                    y -= 0.012
            if has_img:
                ax = fig.add_axes([0.5, 0.14, 0.47, 0.7] if (s.get("bullets") or s.get("table")) else [0.1, 0.1, 0.8, 0.75])
                ax.imshow(mpimg.imread(s["image"]))
                ax.axis("off")
            if s.get("table"):
                cols, rows = s["table"]["cols"], s["table"]["rows"][:14]
                x0, w = 0.04, (0.44 if has_img else 0.92)
                top = min(y, 0.83) - 0.02
                h = min(0.045 * (len(rows) + 1), top - 0.08)
                ax = fig.add_axes([x0, top - h, w, h])
                ax.axis("off")
                cells = [["" if v is None else textwrap.shorten(str(v), 70 if len(cols) <= 3 else 34) for v in r] for r in rows]
                tb = ax.table(cellText=cells, colLabels=cols, loc="upper left", cellLoc="left", bbox=[0, 0, 1, 1])
                tb.auto_set_font_size(False)
                tb.set_fontsize(8.5)
                for (r, c), cell in tb.get_celld().items():
                    cell.set_edgecolor("#e5e7eb")
                    if r == 0:
                        cell.set_facecolor("#f3f4f6")
                        cell.set_text_props(weight="bold")
            fig.text(0.04, 0.03, mode_label(R), fontsize=9, color="#dc2626" if R["data_mode"] == "synthetic" else "#6b7280")
            fig.text(0.95, 0.03, _num(spec, i), fontsize=9, color="#6b7280", ha="right")
            pdf.savefig(fig)
            if png_dir:
                png_dir.mkdir(parents=True, exist_ok=True)
                fig.savefig(png_dir / f"slide_{i:02d}.png", dpi=60)
            plt.close(fig)
    return len(spec)
