"""Transparent, deterministic account scoring per motion + leakage-free historical backtest.

Every feature is computed from rows dated <= as_of only. Scores = weighted percentile ranks
(weights in business_rules.yaml). Ties broken by account_id for determinism.
"""
import math

import numpy as np
import pandas as pd

from .common import stage_kinds


def _pct(s):
    return s.rank(pct=True, method="average").fillna(0.5) if s.nunique() > 1 else pd.Series(0.5, index=s.index)


def _ib(data, as_of):
    ib = data.get("installed_base")
    if ib is None:
        return pd.DataFrame(columns=["account_id", "sku", "start_date", "arr"])
    return ib[ib["start_date"] <= as_of]


def _acts(data, as_of, days):
    a = data.get("activities")
    if a is None:
        return pd.DataFrame(columns=["account_id", "activity_date", "channel"])
    return a[(a["activity_date"] <= as_of) & (a["activity_date"] > as_of - pd.Timedelta(days=days))]


def _open_at(data, rules, as_of, opp_type=None):
    kinds = stage_kinds(rules)
    o = data["opportunities"]
    o = o[o["created_date"] <= as_of]
    closed_by = o["stage"].map(kinds).isin(["won", "lost"]) & (o["close_date"] <= as_of)
    o = o[~closed_by]
    return set(o[o["opp_type"] == opp_type]["account_id"]) if opp_type else set(o["account_id"])


def sku_lift(ib):
    """Co-ownership lift(o -> s) = P(s | o) / P(s) over customers in the installed base."""
    own = ib.drop_duplicates(["account_id", "sku"])
    n = own["account_id"].nunique()
    if n == 0:
        return {}, {}
    p = own.groupby("sku")["account_id"].nunique() / n
    sets = own.groupby("account_id")["sku"].apply(set)
    lift = {}
    for o in p.index:
        holders = sets[sets.map(lambda x: o in x)]
        for s in p.index:
            if s == o:
                continue
            ps_o = holders.map(lambda x: s in x).mean() if len(holders) else 0
            lift[(o, s)] = round(float(ps_o / p[s]), 3) if p[s] else 0.0
    return lift, p.to_dict()


def expansion_features(data, rules, as_of, exclude_skus=()):
    """exclude_skus: SKUs barred as PRIMARY recommendation (e.g. candidate SKU lacking evidence)."""
    w = rules["scoring"]["expansion_weights"]
    ib = _ib(data, as_of)
    skus = rules["skus"]
    lift, _ = sku_lift(ib)
    price = ib.groupby("sku")["arr"].median().to_dict()
    owned = ib.groupby("account_id")["sku"].apply(set)
    acc = data["accounts"].set_index("account_id")
    rows = []
    inv = data["invoices"]
    inv = inv[inv["due_date"] <= as_of]
    on_time = (inv["paid_date"].notna() & (inv["paid_date"] <= inv["due_date"] + pd.Timedelta(days=15))
               & (inv["paid_date"] <= as_of))
    health = on_time.groupby(inv["account_id"]).mean()
    health_n = inv.groupby("account_id").size()
    eng = _acts(data, as_of, rules["scoring"]["engagement_window_days"]).groupby("account_id").size()
    first = ib.groupby("account_id")["start_date"].min()
    arr = ib.groupby("account_id")["arr"].sum()
    open_exp = _open_at(data, rules, as_of, "expansion")
    for a, have in owned.items():
        space = [s for s in skus if s not in have]
        if not space or a not in acc.index:
            continue
        ev = lambda s: (max([lift.get((o, s), 0) for o in have] or [0]) * price.get(s, 0), s)
        allowed = [s for s in space if s not in exclude_skus]
        best = max(allowed or space, key=ev)
        if not allowed:
            continue  # only barred SKUs left -> not eligible for a primary recommendation
        alt = max([s for s in space if s != best], key=ev, default="")
        aff = max([lift.get((o, best), 0) for o in have] or [0])
        rows.append({"account_id": a, "account_name": acc.at[a, "account_name"], "pod": acc.at[a, "pod"],
                     "industry": acc.at[a, "industry"], "owned_skus": ",".join(sorted(have)),
                     "whitespace_skus": ",".join(space), "recommended_sku": best, "secondary_sku": alt,
                     "sku_affinity": aff,
                     "rec_sku_median_arr": float(price.get(best, 0) or 0),
                     "health": float(health.get(a, np.nan)), "health_invoices_n": int(health_n.get(a, 0)),
                     "engagement": int(eng.get(a, 0)), "relationship": math.log1p(float(arr.get(a, 0) or 0)),
                     "existing_arr": float(arr.get(a, 0) or 0),
                     "tenure": (as_of - first[a]).days / 365.25, "open_pipe_penalty": int(a in open_exp)})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    score = 0
    for f, wt in w.items():
        score = score + wt * (_pct(df[f]) if f != "open_pipe_penalty" else df[f])
    df["score"] = (score * 100).round(2)
    return df.sort_values(["score", "account_id"], ascending=[False, True]).reset_index(drop=True)


def _smoothed_rate(closed, key, m=10):
    won = closed["won"]
    prior = won.mean() if len(won) else 0
    g = closed.groupby(key)["won"].agg(["sum", "count"])
    return ((g["sum"] + m * prior) / (g["count"] + m)).to_dict(), prior


def new_logo_features(data, rules, as_of, channel):
    """channel: 'call' (outbound calling) or 'linkedin'."""
    w = rules["scoring"]["new_logo_weights"]
    kinds = stage_kinds(rules)
    o = data["opportunities"]
    closed = o[(o["opp_type"] == "new_logo") & o["stage"].map(kinds).isin(["won", "lost"]) & (o["close_date"] <= as_of)]
    acc = data["accounts"]
    closed = closed.merge(acc[["account_id", "industry", "segment", "employee_band"]], on="account_id", how="left")
    closed["won"] = closed["stage"].map(kinds).eq("won")
    ind_rate, prior = _smoothed_rate(closed, ["industry", "segment"])
    band_rate, _ = _smoothed_rate(closed, "employee_band")
    sku_ind = closed[closed["won"]].groupby(["industry", "sku"]).size()
    customers = set(_ib(data, as_of)["account_id"]) | set(
        o[(o["stage"].map(kinds) == "won") & (o["close_date"] <= as_of)]["account_id"])
    busy = _open_at(data, rules, as_of)
    pros = acc[~acc["account_id"].isin(customers | busy)].copy()
    a90 = _acts(data, as_of, rules["scoring"]["engagement_window_days"])
    ch = a90[a90["channel"] == channel].groupby("account_id").size()
    acts = data.get("activities")
    last = (acts[acts["activity_date"] <= as_of].groupby("account_id")["activity_date"].max()
            if acts is not None else pd.Series(dtype="datetime64[ns]"))
    pros["icp_fit"] = [ind_rate.get((i, s), prior) for i, s in zip(pros["industry"], pros["segment"])]
    pros["segment_fit"] = pros["employee_band"].map(band_rate).fillna(prior)
    pros["channel_engagement"] = pros["account_id"].map(ch).fillna(0).astype(int)
    pros["days_since_touch"] = pros["account_id"].map(lambda a: (as_of - last[a]).days if a in last.index else 9999)
    pros["recency"] = -pros["days_since_touch"]
    pros["recommended_sku"] = pros["industry"].map(
        lambda i: sku_ind.loc[i].idxmax() if i in sku_ind.index.get_level_values(0) else rules["skus"][0])
    score = sum(wt * _pct(pros[f]) for f, wt in w.items())
    pros["score"] = (score * 100).round(2)
    return pros.sort_values(["score", "account_id"], ascending=[False, True]).reset_index(drop=True)


# ---------------- backtest ----------------
def _outcomes(data, rules, t0, t1, opp_type):
    kinds = stage_kinds(rules)
    o = data["opportunities"]
    won = o[(o["opp_type"] == opp_type) & (o["stage"].map(kinds) == "won") & (o["created_date"] > t0)
            & (o["close_date"] <= t1)]
    return won.groupby("account_id")["norm_paise" if "norm_paise" in won else "amount_paise"].sum()


def backtest(data, rules, motion):
    t0 = pd.Timestamp(rules["scoring"]["as_of_backtest"])
    t1 = pd.Timestamp(rules["cutoff"])
    if motion == "expansion":
        ranked = expansion_features(data, rules, t0)
        y = _outcomes(data, rules, t0, t1, "expansion")
        naive_col = "existing_arr"
    else:
        ranked = new_logo_features(data, rules, t0, "call" if motion == "outbound_calling" else "linkedin")
        y = _outcomes(data, rules, t0, t1, "new_logo")
        naive_col = "icp_fit"
    if ranked.empty:
        return {"motion": motion, "available": False, "reason": "no eligible accounts at T0"}
    ranked["hit"] = ranked["account_id"].isin(y.index)
    base = float(ranked["hit"].mean())
    naive = ranked.sort_values([naive_col, "account_id"], ascending=[False, True])
    res = {"motion": motion, "available": True, "t0": str(t0.date()), "outcome_window": f"{t0.date()}..{t1.date()}",
           "outcome": f"{'expansion' if motion == 'expansion' else 'new-logo'} deal created after T0 and won by cutoff",
           "eligible_n": int(len(ranked)), "positives_n": int(ranked["hit"].sum()),
           "base_rate": round(base, 4), "naive_baseline": naive_col, "at_k": []}
    for k in (10, 20, 50):
        if k > len(ranked):
            continue
        p = float(ranked["hit"].head(k).mean())
        pn = float(naive["hit"].head(k).mean())
        res["at_k"].append({"k": k, "precision": round(p, 3), "lift_vs_random": round(p / base, 2) if base else None,
                            "naive_precision": round(pn, 3), "hits": int(ranked["hit"].head(k).sum())})
    res["leakage_guard"] = "features use rows dated <= T0 only; outcomes use deals created after T0"
    return res


def crq_evidence(data, rules):
    """Is the candidate SKU (CRQ) supported for expansion by historical evidence?"""
    sku = rules["candidate_sku"]
    kinds = stage_kinds(rules)
    cut = pd.Timestamp(rules["cutoff"])
    o = data["opportunities"]
    c = o[(o["opp_type"] == "expansion") & o["stage"].map(kinds).isin(["won", "lost"]) & (o["close_date"] <= cut)]
    c = c.assign(won=c["stage"].map(kinds).eq("won"))
    g = c.groupby("sku")["won"].agg(["mean", "count"])
    min_n = rules["kpi"]["min_sample"]
    if sku not in g.index or g.at[sku, "count"] < min_n:
        verdict = "insufficient evidence"
    else:
        others = g.drop(index=sku)
        others = others[others["count"] >= min_n]["mean"]
        verdict = "supported" if others.empty or g.at[sku, "mean"] >= others.median() else "not supported"
    lift, prev = sku_lift(_ib(data, cut))
    return {"sku": sku, "verdict": verdict,
            "win_rate": None if sku not in g.index else round(float(g.at[sku, "mean"]), 3),
            "n": 0 if sku not in g.index else int(g.at[sku, "count"]),
            "other_sku_win_rates": {k: {"win_rate": round(float(v["mean"]), 3), "n": int(v["count"])}
                                    for k, v in g.drop(index=sku, errors="ignore").iterrows()},
            "installed_prevalence": round(float(prev.get(sku, 0)), 3),
            "top_lift_from": sorted([(k[0], v) for k, v in lift.items() if k[1] == sku], key=lambda x: -x[1])[:3]}


def rank_all(data, rules):
    cut = pd.Timestamp(rules["cutoff"])
    ev = crq_evidence(data, rules)
    barred = () if ev["verdict"] == "supported" else (rules["candidate_sku"],)
    exp = expansion_features(data, rules, cut, exclude_skus=barred)
    call = new_logo_features(data, rules, cut, "call")
    li = new_logo_features(data, rules, cut, "linkedin")
    # each prospect assigned to ONE primary new-logo motion (higher score; ties -> calling)
    both = call[["account_id", "score"]].merge(li[["account_id", "score"]], on="account_id", suffixes=("_c", "_l"))
    primary_li = set(both.loc[both["score_l"] > both["score_c"], "account_id"])
    # Controlled LinkedIn pilot when score-only allocation is insufficient.
    if len(primary_li) < 50:
        pilot = both.assign(
            advantage=both["score_l"] - both["score_c"]
        ).sort_values(
            ["advantage", "score_l", "account_id"],
            ascending=[False, False, True]
        )
        primary_li.update(pilot.head(min(50, len(pilot)))["account_id"])
    primary_li.update(set(li["account_id"]) - set(call["account_id"]))
    call = call[~call["account_id"].isin(primary_li)].reset_index(drop=True)
    li = li[li["account_id"].isin(primary_li)].reset_index(drop=True)
    out = {}
    for name, df in (("expansion", exp), ("outbound_calling", call), ("linkedin", li)):
        df = df.copy()
        df.insert(0, "rank", range(1, len(df) + 1))
        out[name] = df
    minimum = rules["scoring"]["min_eligible"]
    notes = {k: (f"{len(v)} eligible accounts (>= {minimum} required)" if len(v) >= minimum
                 else f"ONLY {len(v)} eligible accounts - below the {minimum} target; list is complete, not padded")
             for k, v in out.items()}
    return out, notes
