"""CRM closed-won vs finance bookings reconciliation with an exactly balancing bridge.

Rules:
* Deterministic exact matching only: (1) crm_opp_id, (2) configured exact composite key.
* Cardinality checked before accepting any match; 1:n / n:1 / n:m groups are isolated as AMBIGUOUS.
* No fuzzy auto-matching: same-account candidates are listed for MANUAL REVIEW only.
* All arithmetic in integer paise; bridge must balance with zero tolerance (asserted).
"""
import pandas as pd

from .common import add_norm, period, stage_kinds


class BridgeImbalance(AssertionError):
    pass


def _month(s):
    return s.dt.to_period("M").astype(str)


def reconcile_aggregate(data, rules, start=None, end=None):
    """CRM closed-won vs finance aggregated by (month, pod, motion). Exact, cell-level, balancing bridge.

    Cutoff control: a finance month is in period only if its MONTH END is within [start, end]; the CRM side
    uses the identical window, so a partial cutoff month is excluded from both sides (and reported).
    No deal-level matching is possible or attempted: differences are reported per cell, never allocated.
    """
    fy0, cut, _ = period(rules)
    start, end = start or fy0, end or cut
    kinds = stage_kinds(rules)
    opp, fin = add_norm(data, rules)
    first_m = start.to_period("M").to_timestamp()
    if start != first_m:  # partial first month cannot be split either
        first_m = first_m + pd.offsets.MonthBegin(1)
    last_full = (end + pd.Timedelta(days=1)).to_period("M").to_timestamp() - pd.Timedelta(days=1)
    w0, w1 = first_m, last_full
    opp["won"] = opp["stage"].map(kinds).eq("won")
    crm_p = opp[opp["won"] & opp["close_date"].between(w0, w1)].copy()
    fin["in_p"] = fin["booking_date"].between(w0, w1)
    fin_p = fin[fin["in_p"]].copy()
    key = ["month", "pod", "motion"]
    crm_p["month"] = crm_p["close_date"].dt.to_period("M").dt.to_timestamp()
    crm_p["motion"] = crm_p["opp_type"]
    if "renewal" not in set(fin["motion"]) and "expansion" in set(fin["motion"]):
        crm_p["motion"] = crm_p["motion"].replace({"renewal": "expansion"})
    cc = crm_p.groupby(key)["norm_paise"].agg(["sum", "count"]).rename(columns={"sum": "crm", "count": "crm_n"})
    fc = fin_p.groupby(key)["norm_paise"].sum().rename("fin")
    cells = cc.join(fc, how="outer")
    cells["crm"] = cells["crm"].fillna(0).astype("int64")
    cells["crm_n"] = cells["crm_n"].fillna(0).astype("int64")
    cells["fin"] = cells["fin"].fillna(0).astype("int64")
    has_c, has_f = cells["crm_n"] > 0, cells.index.isin(fc.index)
    both, c_only, f_only = cells[has_c & has_f], cells[has_c & ~has_f], cells[~has_c & has_f]

    S = lambda s: int(s.astype("int64").sum()) if len(s) else 0
    crm_reported = S(crm_p["amount_paise"])
    fin_reported = S(fin_p["amount_paise"])
    lines = [
        ("CRM closed-won in period (reported)", crm_reported, len(crm_p), "start"),
        ("CRM basis adjustment (GST normalisation)", S(crm_p["norm_paise"]) - crm_reported, len(crm_p), "adj"),
        ("Less: CRM won in cells with no finance amount", -S(c_only["crm"]), int(len(c_only)), "adj"),
        ("Net variance in cells present in both (finance - CRM)", S(both["fin"]) - S(both["crm"]),
         int((both["fin"] != both["crm"]).sum()), "adj"),
        ("Add: finance amount in cells with no CRM won", S(f_only["fin"]), int(len(f_only)), "adj"),
        ("Add: GST included in finance reported amounts", fin_reported - S(fin_p["norm_paise"]), len(fin_p), "adj"),
    ]
    computed_end = sum(v for _, v, _, _ in lines)
    lines.append(("Finance bookings in period (reported)", fin_reported, len(fin_p), "end"))
    if computed_end != fin_reported:
        raise BridgeImbalance(f"aggregate bridge off by {computed_end - fin_reported} paise")

    def ex(df, bucket, val):
        # opp_id / match_opp / account_id do not exist at aggregate level: explicit empties, never invented
        return [{"bucket": bucket, "month": str(m.date())[:7], "pod": p, "motion": t,
                 "booking_id": f"{str(m.date())[:7]}|{p}|{t}", "opp_id": "", "match_opp": "", "account_id": "",
                 "value_paise": int(v)} for (m, p, t), v in val.items()]

    exceptions = (ex(c_only, "agg_crm_only", c_only["crm"]) + ex(f_only, "agg_finance_only", f_only["fin"])
                  + ex(both, "agg_variance", (both["fin"] - both["crm"])[both["fin"] != both["crm"]]))
    excluded = [] if end == last_full else [str(end.to_period("M"))]
    return {
        "level": "aggregate",
        "period": [str(w0.date()), str(w1.date())],
        "excluded_partial_months": excluded,
        "bridge": [{"label": l, "paise": v, "count": c, "kind": k} for l, v, c, k in lines],
        "balanced": True, "residual_paise": 0,
        "match_stats": {
            "crm_won_in_period": len(crm_p), "matched_in_period": int(len(both)),
            "matched_equal_value": int((both["fin"] == both["crm"]).sum()),
            "by_method": {"aggregate_cell": int(len(both))},
            "match_rate_count": round(len(both) / int(has_c.sum()), 4) if has_c.sum() else None,
            "matched_value_paise": S(both["crm"]), "unit": "cells (month x pod x motion)",
        },
        "exceptions": exceptions,
        "manual_review_candidates": [],
        "finance_norm_excl_dups": fin,
        "finance_pod_map": dict(zip(fin["booking_id"], fin["pod"])),
        "finance_match_map": {},          # aggregate finance carries no deal links
        "finance_linked_opp_ids": [],
    }


def reconcile(data, rules, start=None, end=None):
    if data.get("finance_bookings") is None and data.get("finance_aggregate") is not None:
        return reconcile_aggregate(data, rules, start, end)
    fy0, cut, _ = period(rules)
    start, end = start or fy0, end or cut
    kinds = stage_kinds(rules)
    opp, fin = add_norm(data, rules)
    opp["won"] = opp["stage"].map(kinds).eq("won")
    opp["in_p"] = opp["won"] & opp["close_date"].between(start, end)
    fin["in_p"] = fin["booking_date"].between(start, end)
    allow_split = rules["reconciliation"].get("allow_split_bookings", False)

    base = fin[~fin["_dup_copy"]].copy()
    dups = fin[fin["_dup_copy"]].copy()
    base["status"] = None
    base["method"] = None
    base["match_opp"] = None
    opp_status = pd.Series(None, index=opp.index, dtype="object")
    opp_idx = pd.Series(opp.index, index=opp["opp_id"])

    # ---- 1) primary key: crm_opp_id ----
    keyed = base[base["crm_opp_id"].notna()]
    nf = keyed.groupby("crm_opp_id").size()
    for key, n in nf.items():
        rows = keyed.index[keyed["crm_opp_id"] == key]
        if key not in opp_idx.index:
            base.loc[rows, "status"] = "crm_id_not_found"
            continue
        oi = opp_idx[key]
        if n > 1 and not allow_split:
            base.loc[rows, "status"] = "ambiguous"
            base.loc[rows, "method"] = "opp_id_n:1"
            opp_status[oi] = "ambiguous"
            continue
        base.loc[rows, ["status", "method", "match_opp"]] = ["matched", "opp_id", key]
        opp_status[oi] = "matched"

    # ---- 2) exact composite key fallback for rows without crm_opp_id ----
    unk = base[base["crm_opp_id"].isna()].copy()
    cands = opp[opp["won"] & opp_status.isna()].copy()
    if len(unk) and len(cands):
        unk["k"] = list(zip(unk["account_id"], unk["norm_paise"].astype("int64"), _month(unk["booking_date"])))
        cands["k"] = list(zip(cands["account_id"], cands["norm_paise"].astype("int64"), _month(cands["close_date"])))
        fc, cc = unk.groupby("k").size(), cands.groupby("k").size()
        for k, n in fc.items():
            rows = unk.index[unk["k"] == k]
            m = int(cc.get(k, 0))
            if m == 0:
                continue
            oix = cands.index[cands["k"] == k]
            if n == 1 and m == 1:
                base.loc[rows, ["status", "method", "match_opp"]] = ["matched", "composite", opp.at[oix[0], "opp_id"]]
                opp_status[oix[0]] = "matched"
            else:
                base.loc[rows, ["status", "method"]] = ["ambiguous", f"composite_{n}:{m}"]
                opp_status[oix] = "ambiguous"
    base.loc[base["status"].isna(), "status"] = "finance_only"

    # ---- classify ----
    m = base[base["status"] == "matched"].merge(
        opp[["opp_id", "won", "in_p", "norm_paise", "close_date", "pod"]].rename(
            columns={"norm_paise": "crm_paise", "in_p": "crm_in_p"}),
        left_on="match_opp", right_on="opp_id", how="left")
    if allow_split:  # aggregate split rows per CRM deal (only when explicitly allowed)
        m = m.groupby("match_opp", as_index=False).agg(
            norm_paise=("norm_paise", "sum"), amount_paise=("amount_paise", "sum"), in_p=("in_p", "max"),
            crm_paise=("crm_paise", "first"), crm_in_p=("crm_in_p", "first"), won=("won", "first"),
            booking_id=("booking_id", "first"), opp_id=("opp_id", "first"), pod=("pod", "first"),
            close_date=("close_date", "first"), booking_date=("booking_date", "min"), method=("method", "first"))

    won_m = m[m["won"]]
    both = won_m[won_m["crm_in_p"] & won_m["in_p"]]
    crm_timing = won_m[won_m["crm_in_p"] & ~won_m["in_p"]]
    fin_timing = won_m[~won_m["crm_in_p"] & won_m["in_p"]]
    fin_nonwon = m[~m["won"] & m["in_p"]]

    crm_p = opp[opp["in_p"]]
    crm_only = crm_p[opp_status[crm_p.index].isna()]
    crm_amb = crm_p[opp_status[crm_p.index] == "ambiguous"]
    bp = base[base["in_p"]]
    fin_amb = bp[bp["status"] == "ambiguous"]
    fin_only = bp[bp["status"].isin(["finance_only", "crm_id_not_found"])]
    dups_p = dups[dups["in_p"]]

    S = lambda df, c="norm_paise": int(df[c].astype("int64").sum()) if len(df) else 0
    crm_reported = S(crm_p, "amount_paise")
    fin_reported = int(fin.loc[fin["in_p"], "amount_paise"].astype("int64").sum())
    variance = S(both) - S(both, "crm_paise")
    gst_fin = int((fin.loc[fin["in_p"], "amount_paise"].astype("int64") - fin.loc[fin["in_p"], "norm_paise"].astype("int64")).sum())

    lines = [
        ("CRM closed-won in period (reported)", crm_reported, len(crm_p), "start"),
        ("CRM basis adjustment (GST normalisation)", S(crm_p) - crm_reported, len(crm_p), "adj"),
        ("Less: CRM won, no finance booking", -S(crm_only), len(crm_only), "adj"),
        ("Less: CRM won in period, booked outside period (timing)", -S(crm_timing, "crm_paise"), len(crm_timing), "adj"),
        ("Less: CRM won, ambiguous match (isolated)", -S(crm_amb), len(crm_amb), "adj"),
        ("Amount variance on matched deals", variance, int((both["norm_paise"] != both["crm_paise"]).sum()), "adj"),
        ("Add: finance booked in period, CRM won outside period (timing)", S(fin_timing), len(fin_timing), "adj"),
        ("Add: finance booked against non-won CRM deal", S(fin_nonwon), len(fin_nonwon), "adj"),
        ("Add: finance rows, ambiguous match (isolated)", S(fin_amb), len(fin_amb), "adj"),
        ("Add: finance-only bookings (no CRM deal)", S(fin_only), len(fin_only), "adj"),
        ("Add: exact duplicate finance rows", S(dups_p), len(dups_p), "adj"),
        ("Add: GST included in finance reported amounts", gst_fin, int(fin["in_p"].sum()), "adj"),
    ]
    computed_end = sum(v for _, v, _, _ in lines)
    lines.append(("Finance bookings in period (reported)", fin_reported, int(fin["in_p"].sum()), "end"))
    if computed_end != fin_reported:
        raise BridgeImbalance(f"bridge off by {computed_end - fin_reported} paise")

    def ex(df, bucket, idcol):
        if not len(df):
            return []
        cols = [c for c in ["opp_id", "booking_id", "match_opp", "account_id", "pod"] if c in df.columns]
        out = df[cols].copy()
        out["bucket"] = bucket
        val = df["crm_paise"] if "crm_paise" in df.columns and bucket.startswith("crm") else df["norm_paise"]
        out["value_paise"] = val.astype("int64").values
        return out.to_dict("records")

    exceptions = (ex(crm_only, "crm_only", "opp_id") + ex(crm_timing, "crm_timing", "opp_id")
                  + ex(crm_amb, "crm_ambiguous", "opp_id") + ex(fin_timing, "fin_timing", "booking_id")
                  + ex(fin_nonwon, "fin_non_won_crm", "booking_id") + ex(fin_amb, "fin_ambiguous", "booking_id")
                  + ex(fin_only, "finance_only", "booking_id") + ex(dups_p, "duplicate", "booking_id")
                  + ex(both[both["norm_paise"] != both["crm_paise"]].assign(
                      norm_paise=lambda d: d["norm_paise"] - d["crm_paise"]), "amount_variance", "booking_id"))

    # manual-review candidates only (never auto-matched): finance-only & CRM-only on same account
    review = []
    if len(fin_only) and len(crm_only):
        j = fin_only[["booking_id", "account_id", "norm_paise"]].merge(
            crm_only[["opp_id", "account_id", "norm_paise"]], on="account_id", suffixes=("_fin", "_crm"))
        review = j.head(200).astype({"norm_paise_fin": "int64", "norm_paise_crm": "int64"}).to_dict("records")

    matched_value = S(both)
    return {
        "period": [str(start.date()), str(end.date())],
        "bridge": [{"label": l, "paise": v, "count": c, "kind": k} for l, v, c, k in lines],
        "balanced": True, "residual_paise": 0,
        "match_stats": {
            "crm_won_in_period": len(crm_p), "matched_in_period": len(both),
            "matched_equal_value": int((both["norm_paise"] == both["crm_paise"]).sum()),
            "by_method": base.loc[base["status"] == "matched", "method"].value_counts().to_dict(),
            "match_rate_count": round(len(both) / len(crm_p), 4) if len(crm_p) else None,
            "matched_value_paise": matched_value,
        },
        "exceptions": exceptions,
        "manual_review_candidates": review,
        "finance_norm_excl_dups": fin[~fin["_dup_copy"]],  # used downstream (dropped before JSON)
        "finance_pod_map": dict(zip(m["booking_id"], m["pod"])),
        # any CRM deal referenced by a finance row (any date) - used to stop pipeline double counting
        "finance_match_map": dict(zip(base.loc[base["match_opp"].notna(), "booking_id"],
                                      base.loc[base["match_opp"].notna(), "match_opp"])),
        "finance_linked_opp_ids": sorted(set(base["match_opp"].dropna()) | set(base["crm_opp_id"].dropna())),
    }
