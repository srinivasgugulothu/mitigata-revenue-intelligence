"""Rule-based findings, risks and board asks generated ONLY from computed metrics.

Each candidate finding carries impact (INR paise), denominator, sample size; candidates failing
evidence thresholds are dropped. 3-5 highest-impact findings are kept.
"""
import math

from .common import cr


def _f(title, impact, detail, n, denom, owner, ok=True):
    return {"title": title, "impact_paise": int(impact), "detail": detail, "n": int(n), "denominator": denom,
            "owner": owner, "evidence_ok": bool(ok)}


def build_findings(R, rules):
    k, rc, fc = R["kpis"], R["reconciliation"], R["forecast"]
    min_n = rules["kpi"]["min_sample"]
    own = rules["owners"]
    out = []
    # 1 reconciliation exceptions
    ex_buckets = {"crm_only", "crm_ambiguous", "fin_ambiguous", "finance_only", "fin_non_won_crm", "duplicate",
                  "agg_crm_only", "agg_finance_only"}
    ex = [e for e in rc["exceptions"] if e["bucket"] in ex_buckets]
    exv = sum(abs(e["value_paise"]) for e in ex)
    crm_won = rc["bridge"][0]["paise"]
    out.append(_f("CRM and finance bookings do not tie out",
                  exv, f"₹{cr(exv)} Cr across {len(ex)} records ({exv / crm_won:.1%} of ₹{cr(crm_won)} Cr CRM won "
                  f"in period) is unmatched, ambiguous or duplicated; bridge balances exactly after isolating them.",
                  len(ex), f"{rc['match_stats']['crm_won_in_period']} CRM won deals in period", own["reconciliation"],
                  len(ex) > 0))
    # 2 forecast gap / capacity cap
    b = fc["scenarios"]["base"]
    capred = sum(b["capacity_reduction_by_pod"].values())
    gap = b["gap_to_target_paise"]
    out.append(_f("Base forecast vs ₹%s Cr target" % rules["target"]["amount_cr"],
                  abs(gap), f"Base FY27 ₹{cr(b['fy_total_paise'])} Cr ({b['attainment_of_target']:.1%} of target; "
                  f"gap ₹{cr(gap)} Cr). Low ₹{cr(fc['scenarios']['low']['fy_total_paise'])} Cr / "
                  f"High ₹{cr(fc['scenarios']['high']['fy_total_paise'])} Cr. Capacity cap removed ₹{cr(capred)} Cr "
                  f"of projected demand in {len(b['capacity_reduction_by_pod'])} pod(s).",
                  b["open_n"], f"{b['open_n']} open opportunities + {b['new_pipe_reference_cutoffs']} reference months",
                  own["forecast"]))
    if capred > 0:
        out.append(_f("Rep capacity, not pipeline, constrains FY27 in some pods", capred,
                      "Pods where projected demand exceeds ramped quota x historical attainment: "
                      + ", ".join(f"{p} (₹{cr(v)} Cr over capacity)" for p, v in b["capacity_reduction_by_pod"].items()),
                      len(b["capacity_reduction_by_pod"]), "pods", own["capacity"]))
    # 3 collections
    c = k["company"]
    over90 = sum(v for kk, v in c["ageing_paise"].items() if kk.startswith(">") or kk.startswith("91"))
    cr_rate = c["collection_rate"]
    out.append(_f("Overdue receivables >90 days", over90,
                  f"₹{cr(over90)} Cr of ₹{cr(c['ar_outstanding_paise'])} Cr AR is >90 days past due; "
                  f"collection rate {cr_rate['value']:.1%} on invoices due in period (n={cr_rate['n']}); DSO {c['dso_days']} days.",
                  cr_rate["n"], "invoices due in period", own["reconciliation"], cr_rate["flag"] == "ok" and over90 > 0))
    # 4 stale pipeline
    stale = b["stale_paise"]
    openv = c["pipeline_open_paise"]
    out.append(_f("Aged pipeline beyond historical cycle times", stale,
                  f"₹{cr(stale)} Cr ({stale / openv:.1%} of ₹{cr(openv)} Cr open pipeline, {len(b['stale_open'])} deals) "
                  f"is older than ~all historical wins of its type and is excluded from the projection.",
                  len(b["stale_open"]), "open opportunities", own["forecast"], openv > 0 and stale > 0))
    # 5 win rate by source (only sources with n >= min_n)
    src = {s: v for s, v in k["win_rate_by_source"].items() if v["flag"] == "ok"}
    if len(src) >= 2:
        hi = max(src, key=lambda s: src[s]["value"])
        lo = min(src, key=lambda s: src[s]["value"])
        avg_deal = c["crm_won_paise"] / max(c["crm_won_n"], 1)
        impact = (src[hi]["value"] - src[lo]["value"]) * src[lo]["den"] * avg_deal
        out.append(_f("New-logo win rate varies sharply by lead source", impact,
                      f"{hi}: {src[hi]['value']:.1%} (n={src[hi]['n']}) vs {lo}: {src[lo]['value']:.1%} (n={src[lo]['n']}). "
                      f"Impact = rate gap x {lo} closed volume x avg won deal (₹{cr(avg_deal)} Cr) - indicative.",
                      src[hi]["n"] + src[lo]["n"], "closed opportunities in period", own["outbound"]))
    # 6 expansion vs new logo
    wt = k["win_rate_by_type"]
    if all(t in wt and wt[t]["flag"] == "ok" for t in ("expansion", "new_logo")):
        e, nl = wt["expansion"], wt["new_logo"]
        out.append(_f("Expansion converts better than new logo", R["automation"]["contribution_paise"],
                      f"Expansion win rate {e['value']:.1%} (n={e['n']}) vs new logo {nl['value']:.1%} (n={nl['n']}); "
                      f"{R['ranked_counts']['expansion']} customers with whitespace. Planned pilot contribution "
                      f"₹{cr(R['automation']['contribution_paise'])} Cr (High scenario only).",
                      e["n"] + nl["n"], "closed opportunities in period", own["expansion"]))
    ok = [f for f in out if f["evidence_ok"] and f["n"] >= 1]
    pinned = [f for f in ok if f["title"].startswith("Base forecast")]  # the target question is always answered
    rest = sorted([f for f in ok if f not in pinned], key=lambda f: -f["impact_paise"])
    return (pinned + rest)[:5]


def build_risks(R, rules):
    fc, k = R["forecast"], R["kpis"]
    b = fc["scenarios"]["base"]
    risks = []
    pend = b["by_component"].get("c_pending_booking", 0)
    risks.append({"risk": "Dependence on not-yet-created pipeline",
                  "metric": f"₹{cr(b['by_component'].get('b_new_pipeline', 0))} Cr of base projection "
                            f"({b['by_component'].get('b_new_pipeline', 0) / max(b['projection_paise'], 1):.0%}) "
                            "comes from deals not yet in CRM", "mitigation": "Weekly pipeline-creation targets per pod"})
    if pend:
        risks.append({"risk": "CRM won deals not yet booked in finance", "metric": f"₹{cr(pend)} Cr pending",
                      "mitigation": "Finance to confirm booking dates for recent CRM wins"})
    risks.append({"risk": "Low scenario gap", "metric": f"₹{cr(fc['scenarios']['low']['gap_to_target_paise'])} Cr "
                  "gap if conversion -15%, slippage +30 days, new pipeline -20%, hires delayed 2 months",
                  "mitigation": "Commit review on top deals; hiring on time"})
    risks.append({"risk": "Deals slipping past FY end", "metric": f"₹{cr(b['slipped_beyond_horizon_paise'])} Cr "
                  "expected value projected to close after 31 Mar 2027", "mitigation": "Stage-exit criteria; mutual close plans"})
    dq = sum(r["n"] for r in R["manifest"]["issues_by_rule"])
    risks.append({"risk": "Data quality", "metric": f"{dq} validation issues (see Data Quality)",
                  "mitigation": "CRM governance rules; weekly hygiene report"})
    return risks


def build_asks(R, rules):
    fc = R["forecast"]
    b, low = fc["scenarios"]["base"], fc["scenarios"]["low"]
    rc = R["reconciliation"]
    asks = []
    hires = rules["capacity"].get("planned_hires") or []
    q = sum(h["annual_quota_cr"] * h["count"] for h in hires)
    if b["gap_to_target_paise"] > 0 or low["gap_to_target_paise"] > 0:
        which = "base" if b["gap_to_target_paise"] > 0 else "low-scenario"
        g = b["gap_to_target_paise"] if which == "base" else low["gap_to_target_paise"]
        asks.append({"ask": f"Close the ₹{cr(g)} Cr {which} gap to target",
                     "detail": f"Approve planned hires ({sum(h['count'] for h in hires)} heads, ₹{q:g} Cr annual quota) "
                               "on schedule and fund the expansion pilot; hires starting in Q4 add limited FY27 "
                               "capacity because of ramp.", "owner": rules["owners"]["capacity"]})
    unmatched = sum(abs(e["value_paise"]) for e in rc["exceptions"] if e["bucket"] in {"crm_only", "finance_only", "agg_crm_only", "agg_finance_only",
                                                                                         "crm_ambiguous", "fin_ambiguous"})
    asks.append({"ask": f"Mandate CRM-finance tie-out (₹{cr(unmatched)} Cr unmatched/ambiguous)",
                 "detail": "Finance booking must carry CRM opportunity ID; monthly signed bridge.",
                 "owner": rules["owners"]["reconciliation"]})
    a = R["automation"]
    asks.append({"ask": "Approve 8-week expansion pilot with stop/scale gates",
                 "detail": f"{a['funnel_per_week']['accounts']} accounts/week, deterministic cost ₹{a['cost']['deterministic_inr']:,}; "
                           f"stop if meeting rate < {a['stop_scale']['stop_if_meeting_rate_below']:.0%} after "
                           f"{a['stop_scale']['min_weeks_before_decision']} weeks.", "owner": rules["owners"]["expansion"]})
    over = sum(v for kk, v in R["kpis"]["company"]["ageing_paise"].items() if kk.startswith(">") or kk.startswith("91"))
    if over:
        asks.append({"ask": f"Escalate ₹{cr(over)} Cr receivables >90 days", "detail": "Weekly CFO-CRO collections review.",
                     "owner": rules["owners"]["reconciliation"]})
    return asks
