"""Ramped quota capacity by pod x month, historical attainment, commit/stretch capacity."""
import pandas as pd

from .common import period


def _ramp(k, curve):
    return curve[k - 1] if 1 <= k <= len(curve) else (1.0 if k > len(curve) else 0.0)


def ramped_quota(reps, rules, months, hiring_delay_months=0, include_planned=True, targets=None):
    """DataFrame [pod, month, role, source, paise] of ramped monthly quota.

    If monthly rep targets are supplied, a rep who has targets uses them as-is for each month
    (they already embed the business's ramp); months without a target row contribute 0 - never
    extrapolated. Reps without targets and planned hires use annual quota / 12 x ramp curve."""
    curve = rules["capacity"]["ramp_curve"]
    roles = set(rules["capacity"]["quota_roles"])
    rows = []
    people = []
    tgt = {}
    if targets is not None and len(targets):
        tgt = {(r, m): int(p) for r, m, p in zip(targets["rep_id"], targets["month"], targets["target_paise"])}
    has_tgt = {r for r, _ in tgt}
    for r in reps.itertuples():
        if r.role not in roles:
            continue
        if r.rep_id in has_tgt:
            for m in months:
                if (r.rep_id, m) in tgt:
                    rows.append({"pod": r.pod, "month": m, "role": r.role, "source": "current_target",
                                 "paise": tgt[(r.rep_id, m)]})
            continue
        people.append((r.pod, r.role, r.start_date, r.end_date, int(r.annual_quota_paise), "current"))
    if include_planned:
        for h in rules["capacity"].get("planned_hires") or []:
            start = pd.Timestamp(h["start"]) + pd.DateOffset(months=hiring_delay_months)
            for _ in range(int(h["count"])):
                people.append((h["pod"], h["role"], start, None, int(round(h["annual_quota_cr"] * 1e9)), "planned"))
    for pod, role, start, end, q, src in people:
        for m in months:
            m_end = m + pd.offsets.MonthEnd(0)
            if start > m_end or (end is not None and pd.notna(end) and end < m):
                continue
            k = (m.year - start.year) * 12 + (m.month - start.month) + 1
            rows.append({"pod": pod, "month": m, "role": role, "source": src,
                         "paise": int(round(q / 12 * _ramp(k, curve)))})
    return pd.DataFrame(rows, columns=["pod", "month", "role", "source", "paise"])


def attainment(won_by_pod_paise, reps, rules, targets=None):
    """Historical attainment per pod = CRM won (FY YTD) / ramped quota (FY YTD). Fallback if no quota."""
    fy0, cut, _ = period(rules)
    months = list(pd.date_range(fy0, cut, freq="MS"))
    rq = ramped_quota(reps, rules, months, include_planned=False, targets=targets).groupby("pod")["paise"].sum()
    fb = rules["capacity"]["commit_attainment_fallback"]
    out = {}
    for pod in sorted(set(rq.index) | set(won_by_pod_paise)):
        q = int(rq.get(pod, 0))
        w = int(won_by_pod_paise.get(pod, 0))
        out[pod] = {"won_paise": w, "ramped_quota_paise": q,
                    "attainment": round(w / q, 4) if q else fb, "source": "historical" if q else "fallback"}
    return out


def capacity_table(reps, rules, months, att, scenario, targets=None):
    """Commit and stretch capacity (paise) per pod x month for a scenario."""
    rq = ramped_quota(reps, rules, months, hiring_delay_months=scenario.get("hiring_delay_months", 0),
                      targets=targets)
    if rq.empty:
        return rq.assign(commit=0, stretch=0)
    g = rq.groupby(["pod", "month"])["paise"].sum().reset_index()
    up = rules["capacity"]["stretch_uplift"]
    g["attain"] = g["pod"].map(lambda p: att.get(p, {}).get("attainment", rules["capacity"]["commit_attainment_fallback"]))
    g["commit"] = (g["paise"] * g["attain"]).round().astype("int64")
    g["stretch"] = (g["commit"] * (1 + up)).round().astype("int64")
    return g
