"""Type coercion + validation. Bad rows are quarantined (never silently fixed).

Issues record entity, source row number, field and rule - never the offending value.
"""
import warnings
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

import pandas as pd

from .schema import PRIMARY_KEYS, SCHEMA


def to_paise(x, fx=1.0):
    """Exact INR paise from a numeric string. Returns None if unparsable."""
    if x is None or (isinstance(x, float) and pd.isna(x)) or x is pd.NA:
        return None
    try:
        d = Decimal(str(x).replace(",", "").strip()) * Decimal(str(fx)) * 100
    except (InvalidOperation, ValueError):
        return None
    return int(d.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def _issue(issues, entity, row, field, rule, action="quarantined"):
    issues.append({"entity": entity, "source_row": int(row), "field": field, "rule": rule, "action": action})


def validate_entity(entity, df, rules, issues, derived=()):
    """Return clean DataFrame for one entity; append issues. Fields in `derived` are filled later."""
    if df is None:
        return None
    df = df.copy()
    df["_row"] = range(2, len(df) + 2)  # spreadsheet-style row number (header = row 1)
    bad = pd.Series(False, index=df.index)
    schema = SCHEMA[entity]
    fx = rules["currency"]["fx_to_inr"]

    for f, (typ, req) in schema.items():
        col = df[f]
        if typ == "str":
            df[f] = col.astype("string").str.strip()
            df.loc[df[f] == "", f] = pd.NA
        missing = df[f].isna()
        if req and f not in derived:
            for r in df.loc[missing & ~bad, "_row"]:
                _issue(issues, entity, r, f, "required_missing")
            bad |= missing
        if typ == "date":
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                parsed = pd.to_datetime(col, errors="coerce", format="mixed")
            badparse = parsed.isna() & col.notna()
            for r in df.loc[badparse & ~bad, "_row"]:
                _issue(issues, entity, r, f, "invalid_date")
            bad |= badparse
            df[f] = parsed.dt.normalize()
        elif typ == "num":
            if f in ("amount", "paid_amount", "annual_quota", "arr", "target"):
                cur = df["currency"] if "currency" in df else pd.Series("INR", index=df.index)
                cur = cur.fillna(rules["currency"]["reporting"])
                unknown = ~cur.isin(list(fx))
                for r in df.loc[unknown & col.notna() & ~bad, "_row"]:
                    _issue(issues, entity, r, "currency", "unknown_currency")
                bad |= unknown & col.notna()
                paise = [to_paise(v, fx.get(c, 1.0)) if pd.notna(v) else None for v, c in zip(col, cur)]
                ps = pd.Series(paise, index=df.index, dtype="object")
                badnum = ps.isna() & col.notna()
                neg = ps.map(lambda p: p is not None and p < 0)
                for r in df.loc[badnum & ~bad, "_row"]:
                    _issue(issues, entity, r, f, "invalid_number")
                for r in df.loc[neg & ~bad, "_row"]:
                    _issue(issues, entity, r, f, "negative_amount")
                bad |= badnum | neg
                df[f + "_paise"] = ps
                df[f] = ps.map(lambda p: None if p is None else p / 100.0).astype("float64")
            else:
                df[f] = pd.to_numeric(col, errors="coerce")

    # entity-specific rules
    if entity == "opportunities":
        stages = {s["name"] for s in rules["stages"]}
        unk = df["stage"].notna() & ~df["stage"].isin(stages)
        for r in df.loc[unk & ~bad, "_row"]:
            _issue(issues, entity, r, "stage", "unknown_stage")
        bad |= unk
        unk_t = df["opp_type"].notna() & ~df["opp_type"].isin(rules["opp_types"])
        for r in df.loc[unk_t & ~bad, "_row"]:
            _issue(issues, entity, r, "opp_type", "unknown_opp_type")
        bad |= unk_t
        order = df["close_date"] < df["created_date"]
        for r in df.loc[order & ~bad, "_row"]:
            _issue(issues, entity, r, "close_date", "close_before_created")
        bad |= order
    if entity == "stage_history":
        stages = {s["name"] for s in rules["stages"]}
        unk = df["stage"].notna() & ~df["stage"].isin(stages)
        for r in df.loc[unk & ~bad, "_row"]:
            _issue(issues, entity, r, "stage", "unknown_stage")
        bad |= unk
    if entity in ("finance_aggregate", "rep_targets"):  # month cells are calendar months
        df["month"] = df["month"].dt.to_period("M").dt.to_timestamp()
    if entity == "finance_aggregate":
        unk = df["motion"].notna() & ~df["motion"].isin(rules["opp_types"])
        for r in df.loc[unk & ~bad, "_row"]:
            _issue(issues, entity, r, "motion", "unknown_motion")
        bad |= unk
    if entity == "invoices":
        order = df["due_date"] < df["invoice_date"]
        for r in df.loc[order & ~bad, "_row"]:
            _issue(issues, entity, r, "due_date", "due_before_invoice")
        bad |= order

    # primary-key duplicates: identical copies flagged; conflicting copies quarantined
    df["_dup_copy"] = False
    pk = PRIMARY_KEYS.get(entity)
    if pk:
        content = [c for c in schema]
        keyed = df[~bad]
        dupkey = keyed.duplicated(pk, keep=False)
        if dupkey.any():
            grp = keyed[dupkey].groupby(pk, dropna=False)
            for _, g in grp:
                identical = len(g.drop_duplicates(subset=content)) == 1
                if identical:
                    extra = g.index[1:]
                    if entity == "finance_bookings":  # keep for reconciliation 'duplicates' bucket
                        df.loc[extra, "_dup_copy"] = True
                        for r in df.loc[extra, "_row"]:
                            _issue(issues, entity, r, pk[0], "exact_duplicate", action="flagged")
                    else:
                        for r in df.loc[extra, "_row"]:
                            _issue(issues, entity, r, pk[0], "exact_duplicate", action="dropped")
                        bad.loc[extra] = True
                else:
                    for r in df.loc[g.index, "_row"]:
                        _issue(issues, entity, r, pk[0], "conflicting_duplicate_key")
                    bad.loc[g.index] = True
    return df[~bad].reset_index(drop=True)


def validate_all(frames, rules, mapping=None, notes=None):
    from . import derive as D

    issues = []
    notes = [] if notes is None else notes
    mapping = mapping or {"entities": {e: {} for e, df in frames.items() if df is not None}}
    ents, dflags = mapping["entities"], mapping.get("derive") or {}
    frames = D.derive_pre(dict(frames), mapping, rules, issues, notes)
    derived = {e: set((ents.get(e) or {}).get("derived") or []) for e in frames}
    derived.get("activities", set()).discard("account_id")  # filled pre-validation; unresolved rows quarantined
    clean = {e: validate_entity(e, df, rules, issues, derived.get(e, ())) for e, df in frames.items()}

    # post-validation derivations (typed, exact paise)
    if dflags.get("accounts_from_deals"):
        clean["accounts"] = D.accounts_from_deals(clean["opportunities"])
        notes.append("accounts derived from deals (pod = latest deal's pod; account_name = account_id; "
                     "industry/segment/employee_band/region unavailable)")
    if clean.get("rep_targets") is not None and (dflags.get("reps_from_targets") or "annual_quota" in derived.get("reps", ())):
        clean["reps"] = D.reps_from_targets(clean["rep_targets"], clean.get("reps"), rules, issues)
        notes.append("reps.annual_quota = sum of monthly targets in fiscal year; capacity uses monthly targets as-is")
    if dflags.get("installed_base_from_won"):
        raw = D.installed_base_from_won(clean["opportunities"], clean.get("deal_line_items"), rules)
        clean["installed_base"] = validate_entity("installed_base", raw, rules, issues)
        notes.append("installed_base derived from won deals" +
                     (" via deal line items" if clean.get("deal_line_items") is not None else " (deal-level SKU)"))
    if clean.get("finance_bookings") is None and clean.get("finance_aggregate") is not None:
        notes.append("finance reconciled at aggregate level (month x pod x motion)")

    # referential checks (flag only; orphan opportunities quarantined since pod/account are needed)
    acc = set(clean["accounts"]["account_id"]) if clean.get("accounts") is not None else set()
    opp = clean["opportunities"]
    orphan = ~opp["account_id"].isin(acc)
    for r in opp.loc[orphan, "_row"]:
        _issue(issues, "opportunities", r, "account_id", "unknown_account")
    clean["opportunities"] = opp[~orphan].reset_index(drop=True)
    pods = set(rules["pods"])
    for e in ("accounts", "opportunities", "reps", "finance_aggregate"):
        d = clean.get(e)
        if d is None:
            continue
        for r in d.loc[~d["pod"].isin(pods), "_row"]:
            _issue(issues, e, r, "pod", "pod_not_in_config", action="flagged")
    issues_df = pd.DataFrame(issues, columns=["entity", "source_row", "field", "rule", "action"])
    return clean, issues_df
