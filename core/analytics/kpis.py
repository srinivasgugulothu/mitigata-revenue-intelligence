"""Company and pod KPIs. Every rate carries numerator, denominator, n and a sample-size flag."""
import pandas as pd

from .common import add_norm, period, rate, stage_kinds


def _bookings_frame(data, rules, recon):
    """Bookings on configured source/basis, attributed to pods."""
    fy0, cut, _ = period(rules)
    kinds = stage_kinds(rules)
    opp, fin = add_norm(data, rules)
    if rules["basis"]["bookings_source"] == "finance":
        f = fin[~fin["_dup_copy"]].copy()
        acct_pod = dict(zip(data["accounts"]["account_id"], data["accounts"]["pod"]))
        f["pod"] = f["booking_id"].map(recon["finance_pod_map"]).fillna(f["account_id"].map(acct_pod)).fillna("Unassigned")
        f = f.rename(columns={"booking_date": "date"})
    else:
        f = opp[opp["stage"].map(kinds) == "won"].rename(columns={"close_date": "date"})
    f = f[f["date"].between(fy0, cut)]
    return f[["date", "pod", "norm_paise"]].assign(norm_paise=lambda d: d["norm_paise"].astype("int64"))


def compute_kpis(data, rules, recon, stage_p):
    fy0, cut, fy1 = period(rules)
    kinds = stage_kinds(rules)
    min_n = rules["kpi"]["min_sample"]
    opp, _ = add_norm(data, rules)
    opp["kind"] = opp["stage"].map(kinds)
    opp["v"] = opp["norm_paise"].astype("int64")
    bk = _bookings_frame(data, rules, recon)

    closed = opp[opp["kind"].isin(["won", "lost"]) & opp["close_date"].between(fy0, cut)]
    won = closed[closed["kind"] == "won"]
    openp = opp[opp["kind"] == "open"].copy()
    openp["p"] = [stage_p.get((t, s), stage_p.get(("*", s), {"p": 0}))["p"] for t, s in zip(openp["opp_type"], openp["stage"])]
    openp["w"] = (openp["v"] * openp["p"]).round().astype("int64")

    inv = data["invoices"].copy()
    inv["amt"] = inv["amount_paise"].astype("int64")
    inv["paid"] = inv["paid_amount_paise"].fillna(0).astype("int64")
    inv.loc[inv["paid_date"].isna() | (inv["paid_date"] > cut), "paid"] = 0
    acct_pod = dict(zip(data["accounts"]["account_id"], data["accounts"]["pod"]))
    inv["pod"] = inv["account_id"].map(acct_pod).fillna("Unassigned")
    inv = inv[inv["invoice_date"] <= cut]

    def block(sel_pod=None):
        f = (lambda d: d if sel_pod is None else d[d["pod"] == sel_pod])
        c, w, o, b, iv = f(closed), f(won), f(openp), f(bk), f(inv)
        cyc = (w["close_date"] - w["created_date"]).dt.days
        due = iv[iv["due_date"].between(fy0, cut)]
        ar = iv["amt"] - iv["paid"]
        last90 = iv[iv["invoice_date"] > cut - pd.Timedelta(days=90)]["amt"].sum()
        dpd = (cut - iv["due_date"]).dt.days
        edges = rules["kpi"]["ageing_buckets"]  # e.g. [0,30,60,90,180] days past due
        ageing = {"not yet due": int(ar[(ar > 0) & (dpd <= edges[0])].sum())}
        for lo, hi in zip(edges, edges[1:] + [None]):
            sel = (ar > 0) & (dpd > lo) & ((dpd <= hi) if hi is not None else True)
            ageing[f"{lo + 1}-{hi} dpd" if hi is not None else f">{lo} dpd"] = int(ar[sel].sum())
        return {
            "bookings_paise": int(b["norm_paise"].sum()), "bookings_n": int(len(b)),
            "crm_won_paise": int(w["v"].sum()), "crm_won_n": int(len(w)),
            "pipeline_open_paise": int(o["v"].sum()), "pipeline_open_n": int(len(o)),
            "pipeline_weighted_paise": int(o["w"].sum()),
            "win_rate_count": rate(len(w), len(c), len(c), min_n),
            "win_rate_value": rate(int(w["v"].sum()), int(c["v"].sum()), len(c), min_n),
            "cycle_median_days": None if cyc.empty else float(cyc.median()),
            "cycle_p75_days": None if cyc.empty else float(cyc.quantile(0.75)),
            "cycle_n": int(len(cyc)), "cycle_flag": "ok" if len(cyc) >= min_n else "insufficient data",
            "collection_rate": rate(int(due["paid"].sum()), int(due["amt"].sum()), len(due), min_n),
            "ar_outstanding_paise": int(ar.sum()),
            "dso_days": None if not last90 else round(float(ar.sum() / last90 * 90), 1),
            "ageing_paise": ageing,
        }

    pods = sorted(set(rules["pods"]) | set(opp["pod"].dropna()) | set(bk["pod"]))
    by_month = bk.assign(month=bk["date"].dt.to_period("M").astype(str)).groupby(["month", "pod"])["norm_paise"].sum()
    by_type = won.groupby("opp_type")["v"].agg(["sum", "count"]).reset_index().to_dict("records")
    wr_type = {t: rate(int((g["kind"] == "won").sum()), len(g), len(g), min_n) for t, g in closed.groupby("opp_type")}
    nl = closed[closed["opp_type"] == "new_logo"]  # sources compared within new logo only (like for like)
    by_source = {s: rate(int((g["kind"] == "won").sum()), len(g), len(g), min_n)
                 for s, g in nl.groupby("source")}  # empty when source is unavailable
    return {
        "company": block(), "pods": {p: block(p) for p in pods},
        "bookings_by_month_pod": [{"month": m, "pod": p, "paise": int(v)} for (m, p), v in by_month.items()],
        "won_by_type": [{"opp_type": r["opp_type"], "paise": int(r["sum"]), "n": int(r["count"])} for r in by_type],
        "win_rate_by_type": wr_type, "win_rate_by_source": by_source,
        "definitions": {
            "bookings": f"{rules['basis']['bookings_source']} bookings dated {fy0.date()}..{cut.date()}, "
                        f"{'excl.' if rules['basis']['exclude_gst'] else 'incl.'} GST; exact duplicate finance rows excluded; "
                        f"value type: {rules['basis']['value_type']}",
            "pipeline": "open CRM opportunities at cutoff; weighted = value x learned stage win probability",
            "win_rate": "won / (won + lost) for opportunities closed in period (count and value)",
            "sales_cycle": "days from created to close for deals won in period (median, P75)",
            "collections": "cash received by cutoff / invoiced amount, invoices due in period; "
                           "DSO = AR at cutoff / invoiced last 90 days x 90",
        },
    }
