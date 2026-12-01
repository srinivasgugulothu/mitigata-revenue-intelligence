"""Shared helpers: periods, basis normalisation (exact integer paise), formatting."""
from decimal import ROUND_HALF_EVEN, Decimal

import pandas as pd


def ts(x):
    return pd.Timestamp(x)


def period(rules):
    """FY27 YTD actuals window [FY start, cutoff] and projection months after cutoff."""
    fy0, fy1, cut = ts(rules["fiscal_year"]["start"]), ts(rules["fiscal_year"]["end"]), ts(rules["cutoff"])
    return fy0, cut, fy1


def months_between(start_excl, end_incl):
    """Month-start timestamps for months strictly after start_excl's month up to end_incl's month."""
    first = (start_excl + pd.offsets.MonthBegin(1)).normalize()
    return list(pd.date_range(first, end_incl, freq="MS"))


def stage_kinds(rules):
    return {s["name"]: s["kind"] for s in rules["stages"]}


def normalize_paise(paise, includes_gst, rules):
    """Convert reported integer paise to the configured reporting basis (exact, row-level rounding)."""
    b = rules["basis"]
    rate = Decimal(str(b["gst_rate"]))
    if b["exclude_gst"] and includes_gst:
        f = lambda p: int((Decimal(int(p)) / (1 + rate)).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
    elif not b["exclude_gst"] and not includes_gst:
        f = lambda p: int((Decimal(int(p)) * (1 + rate)).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
    else:
        f = lambda p: int(p)
    return paise.map(lambda p: None if pd.isna(p) else f(p)).astype("Int64")


def cr(paise, rules=None, nd=2):
    """Integer paise -> INR crore (float, for display only)."""
    if paise is None or pd.isna(paise):
        return None
    return round(int(paise) / 100 / 1e7, nd)


def rate(num, den, n, min_n):
    """Ratio with explicit numerator/denominator/sample size and small-sample flag."""
    val = None if not den else num / den
    flag = "ok" if n >= min_n else ("no data" if n == 0 else "insufficient data")
    return {"value": None if val is None else round(val, 4), "num": num, "den": den, "n": int(n), "flag": flag}


def finance_frame(data):
    """Finance bookings at deal level, or - when only aggregate finance exists - one row per
    (month, pod, motion) cell dated at MONTH END, so a month counts only once fully on/before cutoff.
    Aggregate cells carry no CRM IDs (none are invented)."""
    fb = data.get("finance_bookings")
    if fb is not None:
        return fb
    agg = data.get("finance_aggregate")
    if agg is None:
        raise ValueError("no finance data: map finance_bookings or finance_aggregate")
    f = agg.copy()
    f["booking_id"] = ("AGG|" + f["month"].dt.strftime("%Y-%m") + "|" + f["pod"].astype(str) + "|"
                       + f["motion"].astype(str))
    f["crm_opp_id"] = pd.Series(pd.NA, index=f.index, dtype="object")
    f["account_id"] = pd.Series(pd.NA, index=f.index, dtype="object")
    f["booking_date"] = f["month"] + pd.offsets.MonthEnd(0)
    f["_dup_copy"] = False
    return f


def apply_data_overrides(rules, data):
    """Hiring plan / ramp supplied as data replace the rule-file placeholders (copy; idempotent)."""
    hp, rp = data.get("hiring_plan"), data.get("ramp")
    if hp is None and rp is None:
        return rules
    import copy

    r = copy.deepcopy(rules)
    if hp is not None:
        r["capacity"]["planned_hires"] = [
            {"pod": x["pod"], "role": x["role"], "start": str(pd.Timestamp(x["start_date"]).date()),
             "count": int(x["count"]), "annual_quota_cr": int(x["annual_quota_paise"]) / 1e9}
            for _, x in hp.sort_values(["start_date", "pod", "role"]).iterrows()]
    if rp is not None:
        r["capacity"]["ramp_curve"] = [float(v) for v in rp.sort_values("month_index")["productivity"]]
    return r


def add_norm(data, rules):
    """Attach normalised paise columns to opportunities and finance bookings."""
    b = rules["basis"]
    opp = data["opportunities"].copy()
    opp["norm_paise"] = normalize_paise(opp["amount_paise"], b["crm_amount_includes_gst"], rules)
    fin = finance_frame(data).copy()
    fin["norm_paise"] = normalize_paise(fin["amount_paise"], b["finance_amount_includes_gst"], rules)
    return opp, fin
