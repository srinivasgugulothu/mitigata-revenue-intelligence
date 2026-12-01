"""Expansion-motion automation economics: funnel, cost, stop/scale rules, forecast contribution.

Funnel rates are PLANNING ASSUMPTIONS from config (to be replaced by pilot data). Win rate, deal size
and cycle come from historical expansion deals. Contribution feeds forecast component (d), HIGH only.
"""
import pandas as pd

from .common import add_norm, months_between, period, stage_kinds


def automation_plan(data, rules, ranked_expansion, backtest_res):
    a = rules["automation"]
    fy0, cut, fy1 = period(rules)
    kinds = stage_kinds(rules)
    opp, _ = add_norm(data, rules)
    exp = opp[(opp["opp_type"] == "expansion") & opp["stage"].map(kinds).isin(["won", "lost"])
              & (opp["close_date"] <= cut)]
    won = exp[exp["stage"].map(kinds) == "won"]
    win_rate = len(won) / len(exp) if len(exp) else 0
    deal = float(won["norm_paise"].astype("int64").median()) if len(won) else 0
    cycle = float((won["close_date"] - won["created_date"]).dt.days.median()) if len(won) else 0
    months = months_between(cut, fy1)
    weeks = pd.date_range(cut + pd.Timedelta(days=1), periods=int(a["months_active_in_fy"] * 4.33), freq="7D")
    pool = len(ranked_expansion)
    per_week = min(a["accounts_per_week"], pool)
    meetings_w = per_week * a["connect_rate"] * a["meeting_rate_of_connects"]
    opps_w = meetings_w * a["opp_rate_of_meetings"]
    pods = ranked_expansion.head(max(per_week * len(weeks), 1))["pod"].value_counts(normalize=True)
    rows = []
    worked = 0
    for w in weeks:
        if worked + per_week > pool:
            break  # never re-contact beyond the eligible pool
        worked += per_week
        close = w + pd.Timedelta(days=cycle)
        if close > fy1:
            continue
        m = close.to_period("M").to_timestamp()
        if m not in months:
            continue
        for pod, share in pods.items():
            rows.append({"month": m, "pod": pod, "opp_type": "expansion", "paise": opps_w * win_rate * deal * share})
    cost = a["cost"]
    n_weeks = len(weeks)
    cost_total = n_weeks * cost["analyst_hours_per_week"] * cost["analyst_cost_per_hour_inr"]
    llm_optional = worked * cost["llm_cost_per_account_inr"]
    opps_total = opps_w * n_weeks
    hist_monthly = exp.groupby(exp["created_date"].dt.to_period("M")).size()
    ss = a["stop_scale"]
    meet_rate = a["connect_rate"] * a["meeting_rate_of_connects"]
    lift10 = next((x["lift_vs_random"] for x in backtest_res.get("at_k", []) if x["k"] == 10), None)
    return {
        "assumptions": {k: a[k] for k in ("accounts_per_week", "connect_rate", "meeting_rate_of_connects",
                                          "opp_rate_of_meetings", "months_active_in_fy")},
        "historical": {"expansion_win_rate": round(win_rate, 4), "closed_n": int(len(exp)),
                       "median_deal_paise": int(deal), "median_cycle_days": cycle,
                       "avg_expansion_opps_created_per_month": round(float(hist_monthly.mean()), 1) if len(hist_monthly) else 0},
        "funnel_per_week": {"accounts": per_week, "connects": round(per_week * a["connect_rate"], 1),
                            "meetings": round(meetings_w, 2), "opps": round(opps_w, 2)},
        "pool_size": pool, "accounts_worked_in_fy": worked,
        "expected_opps_in_fy": round(opps_total, 1),
        "contribution_rows": rows,
        "contribution_paise": int(sum(r["paise"] for r in rows)),
        "cost": {"deterministic_inr": int(cost_total), "optional_llm_inr": int(llm_optional),
                 "cost_per_opp_inr": int(cost_total / opps_total) if opps_total else None},
        "stop_scale": ss, "planned_meeting_rate": round(meet_rate, 4),
        "backtest_lift_at_10": lift10,
        "weekly_metrics": ["accounts worked", "connects (call) / accepts (LinkedIn)", "meetings held",
                           "opportunities created (CRM, stage Qualified+)", "pipeline value created",
                           "meeting rate = meetings / accounts worked", "opp rate = opps / accounts worked",
                           "cost per opp", "precision of top-20 (accounts with meeting) vs rest"],
    }
