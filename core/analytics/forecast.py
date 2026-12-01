"""FY forecast = YTD actuals + projection (Nov..Mar) by month x pod.

Projection components (mutually exclusive by construction - no double counting):
  (a) open pipeline at as-of date  x learned stage win-prob x empirical remaining-time curve
  (b) pipeline NOT YET CREATED at as-of date: historical yield of deals created after a reference
      cutoff and won within N months (learned only from outcomes observable before as-of)
  (c) CRM won before cutoff but not yet booked in finance (only when bookings_source=finance)
  (d) optional automation uplift (HIGH scenario only; unvalidated assumptions)
(a)+(b)+(d) are capped per pod at ramped capacity. Scenarios are explicit assumption sets, not percentiles.
"""
import numpy as np
import pandas as pd

from .capacity import attainment, capacity_table
from .common import add_norm, months_between, period, stage_kinds


# ---------- learned inputs (strictly as-of) ----------
def stage_model(data, rules, as_of):
    kinds = stage_kinds(rules)
    min_n = rules["kpi"]["min_sample"]
    opp = data["opportunities"]
    open_stages = [s["name"] for s in rules["stages"] if s["kind"] == "open"]
    fallback = {s["name"]: s.get("fallback_p", 0.0) for s in rules["stages"] if s["kind"] == "open"}
    res = {}
    hist = data.get("stage_history")
    closed = opp[opp["stage"].map(kinds).isin(["won", "lost"]) & (opp["close_date"] <= as_of)]
    if hist is None or hist.empty:
        for s in open_stages:
            res[("*", s)] = {"p": fallback[s], "n": 0, "source": "configured (no stage history)"}
        return res
    h = hist[hist["opp_id"].isin(closed["opp_id"]) & hist["stage"].isin(open_stages)
             & (hist["entered_date"] <= as_of)].drop_duplicates(["opp_id", "stage"])
    h = h.merge(closed[["opp_id", "opp_type", "stage"]].rename(columns={"stage": "final"}), on="opp_id")
    h["won"] = h["final"].map(kinds).eq("won")
    for s in open_stages:
        g = h[h["stage"] == s]
        n = len(g)
        if n >= min_n:
            res[("*", s)] = {"p": round(float(g["won"].mean()), 4), "n": n, "source": "learned"}
        else:
            res[("*", s)] = {"p": fallback[s], "n": n, "source": f"configured (n<{min_n})"}
        for t, gt in g.groupby("opp_type"):
            if len(gt) >= min_n:
                res[(t, s)] = {"p": round(float(gt["won"].mean()), 4), "n": len(gt), "source": "learned"}
    return res


def p_of(stage_p, t, s):
    return stage_p.get((t, s), stage_p.get(("*", s), {"p": 0.0}))["p"]


def snapshot(data, rules, as_of):
    """Opportunities as known at as_of (created <= as_of; stage reconstructed from history if as_of < cutoff)."""
    kinds = stage_kinds(rules)
    opp, _ = add_norm(data, rules)
    opp = opp[opp["created_date"] <= as_of].copy()
    if as_of >= pd.Timestamp(rules["cutoff"]):
        opp["stage_at"] = opp["stage"]
    else:
        hist = data.get("stage_history")
        if hist is None:
            raise ValueError("stage history required to reconstruct a past snapshot")
        last = (hist[hist["entered_date"] <= as_of].sort_values("entered_date")
                .groupby("opp_id")["stage"].last())
        opp["stage_at"] = opp["opp_id"].map(last).fillna(rules["stages"][0]["name"])
        opp.loc[opp["stage"].map(kinds).isin(["won", "lost"]) & (opp["close_date"] <= as_of), "stage_at"] = opp["stage"]
    opp["kind_at"] = opp["stage_at"].map(kinds)
    opp["v"] = opp["norm_paise"].astype("int64")
    return opp


def cycle_days(snap, as_of, lookback_days=550):
    w = snap[(snap["kind_at"] == "won") & (snap["close_date"] <= as_of)
             & (snap["close_date"] > as_of - pd.Timedelta(days=lookback_days))]
    return {t: (g["close_date"] - g["created_date"]).dt.days.to_numpy() for t, g in w.groupby("opp_type")}


def new_pipe_yield(snap, as_of, months, history_months, data_start):
    """Average value won per (lag, pod, type) from deals created after reference cutoffs."""
    won = snap[(snap["kind_at"] == "won") & (snap["close_date"] <= as_of)]
    H = len(months)
    last_ref = (as_of - pd.DateOffset(months=H)) + pd.offsets.MonthEnd(0)
    refs = [r for r in pd.date_range(end=last_ref, periods=history_months, freq="ME")
            if r >= data_start + pd.offsets.MonthEnd(0) and r + pd.DateOffset(months=H) <= as_of + pd.offsets.MonthEnd(0)]
    acc = {}
    for c in refs:
        nw = won[won["created_date"] > c]
        for l in range(1, H + 1):
            m0 = (c + pd.offsets.MonthBegin(1)) + pd.DateOffset(months=l - 1)
            sel = nw[(nw["close_date"] >= m0) & (nw["close_date"] <= m0 + pd.offsets.MonthEnd(0))]
            for (pod, t), v in sel.groupby(["pod", "opp_type"])["v"].sum().items():
                acc[(l, pod, t)] = acc.get((l, pod, t), 0) + int(v)
    n = len(refs)
    return ({k: v / n for k, v in acc.items()} if n else {}), n


# ---------- projection ----------
def project(data, rules, as_of, months, scenario, stage_p=None, exclude_ids=frozenset()):
    """Uncapped (a)+(b) rows for one scenario: list of dicts month,pod,opp_type,component,paise.

    exclude_ids: open CRM deals already booked in finance (counted in actuals) - never projected again.
    """
    snap = snapshot(data, rules, as_of)
    already = snap[(snap["kind_at"] == "open") & snap["opp_id"].isin(exclude_ids)]
    snap = snap[~((snap["kind_at"] == "open") & snap["opp_id"].isin(exclude_ids))]
    stage_p = stage_p or stage_model(data, rules, as_of)
    cyc = cycle_days(snap, as_of)
    min_c = rules["forecast"]["min_cycle_sample"]
    rows, stale, slipped = [], [], 0
    mkeys = [m.to_period("M") for m in months]
    horizon_end = months[-1] + pd.offsets.MonthEnd(0)
    for o in snap[snap["kind_at"] == "open"].itertuples():
        p = min(1.0, p_of(stage_p, o.opp_type, o.stage_at) * scenario["conversion_mult"])
        age = (as_of - o.created_date).days
        D = cyc.get(o.opp_type, np.array([]))
        Dc = D[D > age]
        if len(Dc) < min_c:
            stale.append({"opp_id": o.opp_id, "pod": o.pod, "paise": int(o.v), "age_days": int(age)})
            continue
        close = as_of + pd.to_timedelta(Dc - age + scenario.get("slip_days", 0), unit="D")
        per = pd.Series(close).dt.to_period("M").value_counts() / len(Dc)
        ev = o.v * p
        for m, mk in zip(months, mkeys):
            share = float(per.get(mk, 0.0))
            if share:
                rows.append({"month": m, "pod": o.pod, "opp_type": o.opp_type, "component": "a_open_pipeline",
                             "paise": ev * share})
        slipped += ev * float(per[[k for k in per.index if k.to_timestamp() > horizon_end]].sum())
    start = snap["created_date"].min()
    yld, nref = new_pipe_yield(snap, as_of, months, rules["forecast"]["history_months_for_new_pipe"], start)
    for (l, pod, t), v in yld.items():
        rows.append({"month": months[l - 1], "pod": pod, "opp_type": t, "component": "b_new_pipeline",
                     "paise": v * scenario["new_pipe_mult"]})
    meta = {"stale_open": stale, "stale_paise": int(sum(s["paise"] for s in stale)),
            "slipped_beyond_horizon_paise": int(round(slipped)), "new_pipe_reference_cutoffs": nref,
            "open_n": int((snap["kind_at"] == "open").sum()),
            "excluded_open_already_booked_n": int(len(already)),
            "excluded_open_already_booked_paise": int(already["v"].sum()) if len(already) else 0}
    return rows, meta


def run_forecast(data, rules, recon, kpis, automation_rows=None):
    fy0, cut, fy1 = period(rules)
    months = months_between(cut, fy1)
    kinds = stage_kinds(rules)
    stage_p = stage_model(data, rules, cut)
    opp, _ = add_norm(data, rules)
    won_p = opp[(opp["stage"].map(kinds) == "won") & opp["close_date"].between(fy0, cut)]
    won_by_pod = won_p.groupby("pod")["norm_paise"].sum().astype("int64").to_dict()
    att = attainment(won_by_pod, data["reps"], rules, targets=data.get("rep_targets"))
    ytd = kpis["company"]["bookings_paise"]
    target = int(round(rules["target"]["amount_cr"] * 1e9))

    # (c) pending finance booking: CRM won in last 30 days before cutoff with no finance record
    pending = []
    if rules["basis"]["bookings_source"] == "finance":
        ids = {e["opp_id"] for e in recon["exceptions"] if e["bucket"] == "crm_only"}
        pend = opp[opp["opp_id"].isin(ids) & (opp["close_date"] > cut - pd.Timedelta(days=30))]
        first = months[0]
        pending = [{"month": first, "pod": r.pod, "opp_type": r.opp_type, "component": "c_pending_booking",
                    "paise": float(r.norm_paise)} for r in pend.itertuples()]

    out = {"months": [str(m.date()) for m in months], "ytd_actual_paise": ytd, "target_paise": target,
           "stage_model": [{"opp_type": k[0], "stage": k[1], **v} for k, v in stage_p.items()],
           "attainment": att, "scenarios": {}}
    booked_ids = booked_opp_ids(data, recon, cut)
    for name, sc in rules["forecast"]["scenarios"].items():
        rows, meta = project(data, rules, cut, months, sc, stage_p, exclude_ids=booked_ids)
        if sc.get("include_automation") and automation_rows:
            rows += [dict(r, component="d_automation") for r in automation_rows]
        df = pd.DataFrame(rows, columns=["month", "pod", "opp_type", "component", "paise"])
        cap = capacity_table(data["reps"], rules, months, att, sc, targets=data.get("rep_targets"))
        cap_col = sc.get("capacity", "commit")
        cap_pod = cap.groupby("pod")[cap_col].sum() if len(cap) else pd.Series(dtype="int64")
        proj_pod = df.groupby("pod")["paise"].sum()
        reductions = {}
        for pod, v in proj_pod.items():
            c = float(cap_pod.get(pod, 0))
            if v > c:
                f = c / v if v else 0
                df.loc[df["pod"] == pod, "paise"] *= f
                reductions[pod] = int(round(v - c))
        df = pd.concat([df, pd.DataFrame(pending, columns=df.columns)], ignore_index=True)
        df["paise"] = df["paise"].round().astype("int64")
        proj = int(df["paise"].sum())
        fy_total = ytd + proj
        mp = df.groupby(["month", "pod"])["paise"].sum()
        out["scenarios"][name] = {
            "assumptions": sc,
            "projection_paise": proj, "fy_total_paise": fy_total, "gap_to_target_paise": target - fy_total,
            "attainment_of_target": round(fy_total / target, 4),
            "by_component": {k: int(v) for k, v in df.groupby("component")["paise"].sum().items()},
            "by_type": {k: int(v) for k, v in df.groupby("opp_type")["paise"].sum().items()},
            "by_month_pod": [{"month": str(m.date()), "pod": p, "paise": int(v)} for (m, p), v in mp.items()],
            "capacity_by_pod": {p: int(v) for p, v in cap_pod.items()},
            "capacity_reduction_by_pod": reductions, **meta,
        }
    b = out["scenarios"]["base"]
    remaining = max(0, target - ytd - b["by_component"].get("c_pending_booking", 0))
    wr = kpis["company"]["win_rate_value"]["value"] or 0
    open_raw = kpis["company"]["pipeline_open_paise"]
    out["coverage"] = {
        "remaining_target_paise": remaining, "open_pipeline_paise": open_raw,
        "coverage_ratio": round(open_raw / remaining, 2) if remaining else None,
        "required_pipeline_at_hist_win_rate_paise": int(remaining / wr) if wr else None,
        "historical_value_win_rate": wr,
    }
    learned = all(v["source"] == "learned" for k, v in stage_p.items() if k[0] == "*")
    out["confidence"] = {
        "a_open_pipeline": "High" if learned else "Medium",
        "b_new_pipeline": "Medium" if b["new_pipe_reference_cutoffs"] >= 6 else "Low",
        "c_pending_booking": "Medium", "d_automation": "Low (unvalidated planning assumptions)",
    }
    o = rules["owners"]
    out["owners"] = {"a_open_pipeline": o["forecast"], "b_new_pipeline": o["outbound"],
                     "c_pending_booking": o["reconciliation"], "d_automation": o["expansion"]}
    out["backtest"] = backtest_forecast(data, rules)
    return out


def booked_opp_ids(data, recon, as_of):
    """CRM deals referenced by a finance booking dated on/before as_of (respects each historical cutoff)."""
    from .common import finance_frame

    fin = finance_frame(data)
    fin = fin[fin["booking_date"] <= as_of]
    link = recon.get("finance_match_map", {})
    ids = set(fin["crm_opp_id"].dropna()) | {link[b] for b in fin["booking_id"] if b in link}
    return frozenset(ids)


def backtest_forecast(data, rules, as_of="2026-05-31"):
    """Leakage-free check: forecast as of an earlier date, compare with actual CRM won afterwards."""
    as_of = pd.Timestamp(as_of)
    cut = pd.Timestamp(rules["cutoff"])
    if data.get("stage_history") is None:
        return {"available": False, "reason": "no stage history to reconstruct past pipeline"}
    months = months_between(as_of, cut)
    trunc = dict(data)
    from .reconcile import reconcile

    excl = booked_opp_ids(data, reconcile(data, rules), as_of)  # only bookings known at as_of
    rows, meta = project(trunc, rules, as_of, months, rules["forecast"]["scenarios"]["base"], exclude_ids=excl)
    pred = pd.DataFrame(rows, columns=["month", "pod", "opp_type", "component", "paise"]).groupby("month")["paise"].sum()
    kinds = stage_kinds(rules)
    opp, _ = add_norm(data, rules)
    w = opp[(opp["stage"].map(kinds) == "won") & (opp["close_date"] > as_of) & (opp["close_date"] <= cut)]
    act = w.groupby(w["close_date"].dt.to_period("M").dt.to_timestamp())["norm_paise"].sum().astype("int64")
    res = [{"month": str(m.date()), "pred_paise": int(round(pred.get(m, 0))), "actual_paise": int(act.get(m, 0))}
           for m in months]
    tp, ta = sum(r["pred_paise"] for r in res), sum(r["actual_paise"] for r in res)
    return {"available": True, "as_of": str(as_of.date()), "basis": "CRM won (normalised), uncapped base",
            "months": res, "pred_total_paise": tp, "actual_total_paise": ta,
            "error_pct": round((tp - ta) / ta * 100, 1) if ta else None,
            "mape_monthly_pct": round(float(np.mean([abs(r["pred_paise"] - r["actual_paise"]) / r["actual_paise"]
                                                     for r in res if r["actual_paise"]]) * 100), 1)}
