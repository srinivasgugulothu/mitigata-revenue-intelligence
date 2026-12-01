"""Derivations that map alternative input schemas onto the canonical entities.

Principles:
* Nothing is invented. A derived value is either a deterministic function of source rows
  (join, sum, latest) or it stays empty and an issue is recorded.
* Every derivation used is listed in the run manifest ('derivations').
* Issues carry entity / source row / field / rule only - never values.

Pre-validation (string level):  activities.account_id via opp join, invoice payment_status.
Post-validation (typed level):  accounts from deals, reps from monthly targets, installed base from won deals.
"""
import pandas as pd

PAYMENT_STATUSES = {"paid", "unpaid", "partial"}


def _issue(issues, entity, row, field, rule, action):
    issues.append({"entity": entity, "source_row": int(row), "field": field, "rule": rule, "action": action})


def _blank(s):
    return s.isna() | (s.astype("string").str.strip() == "")


def _paise_str(p):
    """Exact decimal string for integer paise (avoids float round-trips)."""
    p = int(p)
    sign = "-" if p < 0 else ""
    p = abs(p)
    return f"{sign}{p // 100}.{p % 100:02d}"


# ---------------------------------------------------------------- pre-validation
def derive_pre(frames, mapping, rules, issues, notes):
    ents = mapping["entities"]

    act = frames.get("activities")
    if act is not None and "account_id" in (ents["activities"].get("derived") or []):
        opp = frames["opportunities"]
        lookup = (opp.assign(_k=opp["opp_id"].astype("string").str.strip(),
                             _a=opp["account_id"].astype("string").str.strip())
                  .dropna(subset=["_k", "_a"]).drop_duplicates("_k"))
        lookup = dict(zip(lookup["_k"], lookup["_a"]))
        need = _blank(act["account_id"])
        key = act["opp_id"].astype("string").str.strip()
        act = act.copy()
        act.loc[need, "account_id"] = key[need].map(lookup)
        for i in act.index[need & act["account_id"].isna()]:  # then quarantined as required_missing
            _issue(issues, "activities", i + 2, "account_id", "opp_join_unresolved", "flagged")
        frames["activities"] = act
        notes.append("activities.account_id joined from opportunities via opp_id")

    inv = frames.get("invoices")
    if inv is not None and inv["payment_status"].notna().any():
        inv = inv.copy()
        st = inv["payment_status"].astype("string").str.strip().str.lower()
        as_of = (rules.get("invoices") or {}).get("status_as_of")
        no_amt = _blank(inv["paid_amount"])
        no_date = _blank(inv["paid_date"])
        paid, unpaid, partial = st.eq("paid"), st.eq("unpaid"), st.eq("partial")
        inv.loc[no_amt & paid, "paid_amount"] = inv.loc[no_amt & paid, "amount"]
        inv.loc[no_amt & unpaid, "paid_amount"] = "0"
        if as_of:  # paid status observed on the export date -> paid no later than that date
            inv.loc[no_date & (paid | partial), "paid_date"] = str(pd.Timestamp(as_of).date())
        for i in inv.index[no_amt & partial]:
            _issue(issues, "invoices", i + 2, "paid_amount", "partial_payment_amount_unknown", "flagged")
        if not as_of:
            for i in inv.index[no_date & paid]:
                _issue(issues, "invoices", i + 2, "paid_date", "paid_date_unknown_counted_unpaid", "flagged")
        for i in inv.index[st.notna() & ~st.isin(PAYMENT_STATUSES)]:
            _issue(issues, "invoices", i + 2, "payment_status", "unknown_payment_status", "flagged")
        frames["invoices"] = inv
        notes.append("invoices.paid_amount/paid_date derived from payment_status"
                     + (f" (status as of {as_of})" if as_of else " (no status_as_of: paid w/o date counted unpaid)"))
    return frames


# ---------------------------------------------------------------- post-validation
def accounts_from_deals(opp):
    """One row per account seen on a deal; pod = pod of the latest deal (close date, then opp_id)."""
    o = opp.dropna(subset=["account_id"]).sort_values(["account_id", "close_date", "opp_id"])
    last = o.groupby("account_id", as_index=False).tail(1)
    df = pd.DataFrame({"account_id": last["account_id"].values, "account_name": last["account_id"].values,
                       "pod": last["pod"].values})
    for c in ("industry", "segment", "employee_band", "region"):
        df[c] = pd.NA
    df["_row"] = range(2, len(df) + 2)
    df["_dup_copy"] = False
    return df.reset_index(drop=True)


def reps_from_targets(targets, reps, rules, issues):
    """annual_quota = sum of monthly targets inside the fiscal year. pod/role/start from the reps file
    when mapped, else from the targets (latest month for pod/role, first month for start)."""
    fy0, fy1 = pd.Timestamp(rules["fiscal_year"]["start"]), pd.Timestamp(rules["fiscal_year"]["end"])
    t = targets.sort_values(["rep_id", "month"])
    fy = t[t["month"].between(fy0, fy1)]
    quota = fy.groupby("rep_id")["target_paise"].sum()
    rows = []
    if reps is not None:
        for _, r in reps.iterrows():
            if r["rep_id"] not in quota.index:
                _issue(issues, "reps", r["_row"], "annual_quota", "no_monthly_targets", "quarantined")
                continue
            rows.append({"rep_id": r["rep_id"], "pod": r["pod"], "role": r["role"], "start_date": r["start_date"],
                         "end_date": r["end_date"], "annual_quota_paise": int(quota[r["rep_id"]]),
                         "_row": int(r["_row"])})
    else:
        for rid, g in t.groupby("rep_id"):
            last = g.dropna(subset=["pod", "role"]).tail(1)
            if last.empty or rid not in quota.index:
                _issue(issues, "rep_targets", int(g["_row"].iloc[0]), "pod/role", "rep_attributes_missing",
                       "quarantined")
                continue
            rows.append({"rep_id": rid, "pod": last["pod"].iloc[0], "role": last["role"].iloc[0],
                         "start_date": g["month"].min(), "end_date": pd.NaT,
                         "annual_quota_paise": int(quota[rid]), "_row": int(g["_row"].iloc[0])})
    df = pd.DataFrame(rows, columns=["rep_id", "pod", "role", "start_date", "end_date", "annual_quota_paise", "_row"])
    df["annual_quota"] = df["annual_quota_paise"] / 100.0
    df["annual_quota_paise"] = df["annual_quota_paise"].astype("Int64")
    df["start_date"] = pd.to_datetime(df["start_date"])
    df["end_date"] = pd.to_datetime(df["end_date"])
    df["_dup_copy"] = False
    return df


def installed_base_from_won(opp, line_items, rules):
    """Raw (string) installed-base rows from won deals; one row per won line item when line items exist.
    start_date = deal close date, so scoring's as_of filter keeps it leakage-free."""
    kinds = {s["name"]: s["kind"] for s in rules["stages"]}
    won = opp[opp["stage"].map(kinds) == "won"]
    if line_items is not None and len(line_items):
        li = line_items.merge(won[["opp_id", "account_id", "close_date"]], on="opp_id", how="inner")
        arr = [None if pd.isna(p) else _paise_str(p) for p in li["amount_paise"]]
        df = pd.DataFrame({"account_id": li["account_id"], "sku": li["sku"], "arr": arr})
        df["start_date"] = li["close_date"].dt.strftime("%Y-%m-%d").values
    else:
        df = pd.DataFrame({"account_id": won["account_id"], "sku": won["sku"],
                           "arr": [_paise_str(p) for p in won["amount_paise"]]})
        df["start_date"] = won["close_date"].dt.strftime("%Y-%m-%d").values
    df["currency"] = rules["currency"]["reporting"]  # amounts already converted to INR paise
    return df[["account_id", "sku", "start_date", "arr", "currency"]].reset_index(drop=True)
