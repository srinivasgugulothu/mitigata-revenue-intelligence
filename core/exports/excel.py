"""Formula-driven, editable GTM capacity & targets workbook (openpyxl).

Yellow cells are editable inputs; everything else recalculates in Excel.
"""
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName

from core.analytics.common import add_norm, cr, stage_kinds

INPUT = PatternFill("solid", fgColor="FFF7CC")
HEAD = Font(bold=True)


def _name(wb, name, ref):
    wb.defined_names[name] = DefinedName(name, attr_text=ref)


def _hdr(ws, row, values):
    for j, v in enumerate(values, 1):
        c = ws.cell(row, j, v)
        c.font = HEAD


def _motion_stats(data, rules):
    kinds = stage_kinds(rules)
    opp, _ = add_norm(data, rules)
    cut = pd.Timestamp(rules["cutoff"])
    c = opp[opp["stage"].map(kinds).isin(["won", "lost"]) & (opp["close_date"] <= cut)].copy()
    c["won"] = c["stage"].map(kinds).eq("won")
    groups = {"Expansion (pilot)": c["opp_type"] == "expansion",
              "Outbound calling": (c["opp_type"] == "new_logo") & (c["source"] == "Outbound Calling"),
              "LinkedIn": (c["opp_type"] == "new_logo") & (c["source"] == "LinkedIn"),
              "Other (inbound/partner/renewal)": ~((c["opp_type"] == "expansion") |
                                                   ((c["opp_type"] == "new_logo") & c["source"].isin(["Outbound Calling", "LinkedIn"])))}
    out = []
    for name, m in groups.items():
        g = c[m]
        w = g[g["won"]]
        out.append((name, round(float(g["won"].mean()), 4) if len(g) else 0.0, len(g),
                    round(float(w["norm_paise"].astype("int64").median()) / 1e9, 3) if len(w) else 0.0))
    return out


def write_workbook(R, ranked, data, rules, path):
    wb = Workbook()
    fc = R["forecast"]
    months = [pd.Timestamp(m) for m in fc["months"]]
    pods = sorted(set(rules["pods"]) | set(data["reps"]["pod"]))

    # ---------------- README ----------------
    ws = wb.active
    ws.title = "README"
    for i, t in enumerate([
        "GTM capacity, quota, ramp, hiring & targets model",
        f"DATA MODE: {R['data_mode'].upper()}" + (" - synthetic, illustrative only" if R["data_mode"] == "synthetic" else ""),
        "Yellow cells are editable inputs. All other cells are formulas (recalculate in Excel).",
        "Sheets: Assumptions -> Reps & Hiring (ramped capacity) -> Capacity (pod x month) -> Targets (bookings/pipeline by month & motion)",
        "Ranked_* sheets: values exported from the scoring engine; SKU_Recs counts them with formulas.",
        f"Cutoff {rules['cutoff']}; projection months {fc['months'][0][:7]}..{fc['months'][-1][:7]}; units: INR crore.",
    ], 1):
        ws.cell(i, 1, t).font = Font(bold=(i <= 2))
    ws.column_dimensions["A"].width = 120

    # ---------------- Assumptions ----------------
    a = wb.create_sheet("Assumptions")
    rows = [("Target (₹ Cr)", rules["target"]["amount_cr"], "Target_Cr", True),
            ("YTD bookings Apr–Oct (₹ Cr)", cr(fc["ytd_actual_paise"]), "YTD_Cr", False),
            ("Pending finance bookings (₹ Cr)", cr(fc["scenarios"]["base"]["by_component"].get("c_pending_booking", 0)), "Pending_Cr", False),
            ("Base projection Nov–Mar (₹ Cr, model)", cr(fc["scenarios"]["base"]["projection_paise"]), "BaseProj_Cr", False),
            ("Stretch uplift", rules["capacity"]["stretch_uplift"], "Stretch", True),
            ("Fallback attainment", rules["capacity"]["commit_attainment_fallback"], "FallbackAtt", True),
            ("Loaded cost per head (₹ Cr / yr)", rules["capacity"]["loaded_cost_per_head_cr"], "CostPerHead", True)]
    _hdr(a, 1, ["Input", "Value", "Name"])
    for i, (lab, v, nm, edit) in enumerate(rows, 2):
        a.cell(i, 1, lab)
        c = a.cell(i, 2, v)
        a.cell(i, 3, nm)
        if edit:
            c.fill = INPUT
        _name(wb, nm, f"Assumptions!$B${i}")
    r = len(rows) + 2
    a.cell(r, 1, "Remaining gap to target (₹ Cr)")
    a.cell(r, 2, "=MAX(0,Target_Cr-YTD_Cr-Pending_Cr)")
    _name(wb, "Gap_Cr", f"Assumptions!$B${r}")
    r += 2
    a.cell(r, 1, "Ramp curve (productivity by month since start)").font = HEAD
    r0 = r + 1
    for k, v in enumerate(rules["capacity"]["ramp_curve"]):
        a.cell(r0 + k, 1, f"Month {k + 1}")
        a.cell(r0 + k, 2, v).fill = INPUT
    _name(wb, "RampCurve", f"Assumptions!$B${r0}:$B${r0 + len(rules['capacity']['ramp_curve']) - 1}")
    r = r0 + len(rules["capacity"]["ramp_curve"]) + 1
    a.cell(r, 1, "Pod attainment (historical, editable)").font = HEAD
    p0 = r + 1
    for k, p in enumerate(pods):
        a.cell(p0 + k, 1, p)
        a.cell(p0 + k, 2, fc["attainment"].get(p, {}).get("attainment", rules["capacity"]["commit_attainment_fallback"])).fill = INPUT
    _name(wb, "PodAtt", f"Assumptions!$A${p0}:$B${p0 + len(pods) - 1}")
    r = p0 + len(pods) + 1
    _hdr(a, r, ["Motion", "Mix of gap %", "Win rate (count)", "Closed n", "Median won deal (₹ Cr)"])
    m0 = r + 1
    mix = {"Expansion (pilot)": 0.40, "Outbound calling": 0.25, "LinkedIn": 0.15, "Other (inbound/partner/renewal)": 0.20}
    stats = _motion_stats(data, rules)
    for k, (name, wr, n, deal) in enumerate(stats):
        a.cell(m0 + k, 1, name)
        a.cell(m0 + k, 2, mix[name]).fill = INPUT
        a.cell(m0 + k, 3, wr).fill = INPUT
        a.cell(m0 + k, 4, n)
        a.cell(m0 + k, 5, deal).fill = INPUT
    a.cell(m0 + len(stats), 1, "Mix check (must be 100%)")
    a.cell(m0 + len(stats), 2, f"=SUM(B{m0}:B{m0 + len(stats) - 1})")
    for col, w in zip("ABCDE", (44, 14, 16, 10, 22)):
        a.column_dimensions[col].width = w

    # ---------------- Reps ----------------
    def cap_formula(row, col, start, end, quota, att, count=None):
        mc = f"{get_column_letter(col)}$1"
        k = f"((YEAR({mc})-YEAR({start}{row}))*12+MONTH({mc})-MONTH({start}{row})+1)"
        ramp = f"IF({k}>ROWS(RampCurve),1,INDEX(RampCurve,MAX(1,{k})))"
        endc = f"AND({end}{row}<>\"\",{end}{row}<{mc})" if end else "FALSE"
        body = f"{quota}{row}/12*{att}{row}*{ramp}" + (f"*{count}{row}" if count else "")
        return f"=IF(OR({start}{row}=\"\",{start}{row}>EOMONTH({mc},0),{endc}),0,{body})"

    rp = wb.create_sheet("Reps")
    _hdr(rp, 1, ["Rep ID", "Pod", "Role", "Start", "End", "Annual quota (₹ Cr)", "Attainment"])
    for j, m in enumerate(months, 8):
        c = rp.cell(1, j, m.to_pydatetime())
        c.number_format = "mmm-yy"
        c.font = HEAD
    reps = data["reps"][data["reps"]["role"].isin(rules["capacity"]["quota_roles"])].sort_values(["pod", "rep_id"])
    for i, x in enumerate(reps.itertuples(), 2):
        rp.cell(i, 1, x.rep_id)
        rp.cell(i, 2, x.pod)
        rp.cell(i, 3, x.role)
        rp.cell(i, 4, x.start_date.to_pydatetime()).number_format = "yyyy-mm-dd"
        if pd.notna(x.end_date):
            rp.cell(i, 5, x.end_date.to_pydatetime()).number_format = "yyyy-mm-dd"
        rp.cell(i, 6, round(int(x.annual_quota_paise) / 1e9, 3)).fill = INPUT
        rp.cell(i, 7, f"=IFERROR(VLOOKUP(B{i},PodAtt,2,FALSE),FallbackAtt)")
        for j in range(8, 8 + len(months)):
            rp.cell(i, j, cap_formula(i, j, "$D", "$E", "$F", "$G")).number_format = "0.00"
    n_rep = len(reps) + 1

    # ---------------- Hiring ----------------
    h = wb.create_sheet("Hiring")
    _hdr(h, 1, ["Pod", "Role", "Planned start", "Delay (months)", "Effective start", "Count", "Annual quota (₹ Cr)",
                "Attainment"])
    for j, m in enumerate(months, 9):
        c = h.cell(1, j, m.to_pydatetime())
        c.number_format = "mmm-yy"
        c.font = HEAD
    hc = 8 + len(months) + 1
    h.cell(1, hc, "FY27 capacity (₹ Cr)").font = HEAD
    h.cell(1, hc + 1, "FY27 cost (₹ Cr)").font = HEAD
    plan = rules["capacity"].get("planned_hires") or []
    for i in range(2, 2 + max(len(plan), 0) + 5):
        x = plan[i - 2] if i - 2 < len(plan) else None
        vals = [x["pod"], x["role"], pd.Timestamp(x["start"]).to_pydatetime(), 0, None, x["count"], x["annual_quota_cr"]] if x else [None] * 7
        for j, v in enumerate(vals, 1):
            if j == 5:
                continue
            c = h.cell(i, j, v)
            c.fill = INPUT
            if j == 3:
                c.number_format = "yyyy-mm-dd"
        h.cell(i, 5, f'=IF(C{i}="","",EDATE(C{i},D{i}))').number_format = "yyyy-mm-dd"
        h.cell(i, 8, f'=IF(A{i}="","",IFERROR(VLOOKUP(A{i},PodAtt,2,FALSE),FallbackAtt))')
        for j in range(9, 9 + len(months)):
            h.cell(i, j, cap_formula(i, j, "$E", None, "$G", "$H", "$F")).number_format = "0.00"
        h.cell(i, hc, f"=SUM({get_column_letter(9)}{i}:{get_column_letter(8 + len(months))}{i})").number_format = "0.00"
        h.cell(i, hc + 1, f'=IF(E{i}="",0,F{i}*CostPerHead*MAX(0,DATEDIF(E{i},DATE(YEAR({get_column_letter(8 + len(months))}$1),MONTH({get_column_letter(8 + len(months))}$1)+1,1),"m"))/12)').number_format = "0.00"
    n_h = 2 + len(plan) + 5

    # ---------------- Capacity ----------------
    cp = wb.create_sheet("Capacity")
    _hdr(cp, 1, ["Pod"] + [m.strftime("%b-%y") for m in months] + ["Commit total", "Stretch total",
                                                                    "Base projection (model)", "Headroom vs commit"])
    proj = {}
    for x in fc["scenarios"]["base"]["by_month_pod"]:
        proj[x["pod"]] = proj.get(x["pod"], 0) + x["paise"]
    pend_pod = {}
    for i, p in enumerate(pods, 2):
        cp.cell(i, 1, p)
        for j, _ in enumerate(months, 2):
            rc_ = get_column_letter(j + 6)
            hc_ = get_column_letter(j + 7)
            cp.cell(i, j, f"=SUMIFS(Reps!{rc_}$2:{rc_}${n_rep},Reps!$B$2:$B${n_rep},$A{i})"
                          f"+SUMIFS(Hiring!{hc_}$2:{hc_}${n_h},Hiring!$A$2:$A${n_h},$A{i})").number_format = "0.00"
        tcol = len(months) + 2
        cp.cell(i, tcol, f"=SUM(B{i}:{get_column_letter(tcol - 1)}{i})").number_format = "0.00"
        cp.cell(i, tcol + 1, f"={get_column_letter(tcol)}{i}*(1+Stretch)").number_format = "0.00"
        cp.cell(i, tcol + 2, cr(proj.get(p, 0)))
        cp.cell(i, tcol + 3, f"={get_column_letter(tcol)}{i}-{get_column_letter(tcol + 2)}{i}").number_format = "0.00"
    last = len(pods) + 1
    cp.cell(last + 1, 1, "Total").font = HEAD
    for j in range(2, len(months) + 6):
        L = get_column_letter(j)
        cp.cell(last + 1, j, f"=SUM({L}2:{L}{last})").number_format = "0.00"
    cp.cell(last + 3, 1, "Note: base projection includes pending bookings and is capped at commit capacity in the model; "
                         "edit Reps/Hiring/Assumptions to test capacity plans.")

    # ---------------- Targets ----------------
    tg = wb.create_sheet("Targets")
    base_m = {}
    for x in fc["scenarios"]["base"]["by_month_pod"]:
        base_m[x["month"]] = base_m.get(x["month"], 0) + x["paise"]
    tot = sum(base_m.values()) or 1
    motions = [s[0] for s in stats]
    hdr = ["Month", "Weight", "Bookings target (₹ Cr)"]
    for mname in motions:
        hdr += [f"{mname}: bookings", f"{mname}: pipeline to create", f"{mname}: opps to create"]
    _hdr(tg, 1, hdr)
    for i, m in enumerate(months, 2):
        tg.cell(i, 1, m.to_pydatetime()).number_format = "mmm-yy"
        tg.cell(i, 2, round(base_m.get(str(m.date()), 0) / tot, 4)).fill = INPUT
        tg.cell(i, 3, f"=Gap_Cr*B{i}/SUM($B$2:$B${len(months) + 1})").number_format = "0.00"
        for k, _ in enumerate(motions):
            ar = m0 + k
            c0 = 4 + 3 * k
            tg.cell(i, c0, f"=C{i}*Assumptions!$B${ar}").number_format = "0.00"
            tg.cell(i, c0 + 1, f"=IFERROR({get_column_letter(c0)}{i}/Assumptions!$C${ar},0)").number_format = "0.00"
            tg.cell(i, c0 + 2, f"=IFERROR({get_column_letter(c0 + 1)}{i}/Assumptions!$E${ar},0)").number_format = "0.0"
    end = len(months) + 2
    tg.cell(end, 1, "Total").font = HEAD
    for j in range(3, len(hdr) + 1):
        L = get_column_letter(j)
        tg.cell(end, j, f"=SUM({L}2:{L}{end - 1})").number_format = "0.00"
    tg.cell(end + 2, 1, "Pipeline must be created roughly one median sales cycle BEFORE the bookings month "
                        f"(company median {R['kpis']['company']['cycle_median_days']} days).")
    tg.cell(end + 4, 1, "Pod bookings targets (share of remaining gap = pod share of base projection, editable)").font = HEAD
    _hdr(tg, end + 5, ["Pod", "Share", "Bookings target (₹ Cr)"])
    ptot = sum(proj.values()) or 1
    for k, p in enumerate(pods):
        rr = end + 6 + k
        tg.cell(rr, 1, p)
        tg.cell(rr, 2, round(proj.get(p, 0) / ptot, 4)).fill = INPUT
        tg.cell(rr, 3, f"=Gap_Cr*B{rr}").number_format = "0.00"

    # ---------------- Ranked + SKU recs ----------------
    sheets = {"expansion": "Ranked_Expansion", "outbound_calling": "Ranked_Calling", "linkedin": "Ranked_LinkedIn"}
    for motion, sname in sheets.items():
        df = ranked[motion].head(100)
        cols = [c for c in ["rank", "account_id", "account_name", "pod", "industry", "recommended_sku", "secondary_sku",
                            "score", "owned_skus", "sku_affinity", "health", "engagement", "open_pipe_penalty",
                            "icp_fit", "channel_engagement", "days_since_touch"] if c in df.columns]
        s = wb.create_sheet(sname)
        _hdr(s, 1, cols + ["data_mode"])
        for i, rec in enumerate(df[cols].itertuples(index=False), 2):
            for j, v in enumerate(rec, 1):
                s.cell(i, j, None if (isinstance(v, float) and pd.isna(v)) else v)
            s.cell(i, len(cols) + 1, R["data_mode"])
    sk = wb.create_sheet("SKU_Recs")
    _hdr(sk, 1, ["SKU", "Expansion (top 100)", "Calling (top 100)", "LinkedIn (top 100)", "Personas"])
    for i, sku in enumerate(rules["skus"], 2):
        sk.cell(i, 1, sku)
        for j, sname in enumerate(sheets.values(), 2):  # column F = recommended_sku on every Ranked_* sheet
            sk.cell(i, j, f'=COUNTIF({sname}!$F:$F,$A{i})')
        sk.cell(i, 5, ", ".join(rules["scoring"]["personas"].get(sku, [])))
    c = R["crq"]
    sk.cell(len(rules["skus"]) + 3, 1, f"{c['sku']} evidence verdict: {c['verdict']} (win rate {c['win_rate']}, n={c['n']}). "
                                        "Primary recommendation only when verdict = supported.")
    wb.save(path)
    return path
