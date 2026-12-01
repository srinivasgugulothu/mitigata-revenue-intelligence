"""Alternative input schemas (SYNTHETIC fixtures only): aggregate finance, derived accounts / reps /
installed base / activity accounts, invoice payment status, monthly targets, hiring plan, ramp, FX,
column aliases and unavailable fields."""
import copy

import pandas as pd
import pytest
import yaml

from core.analytics.capacity import ramped_quota
from core.analytics.reconcile import reconcile
from core.pipeline.mapping import validate_mapping

FX_USD = 83.0


def _amt(p):
    p = int(p)
    return f"{p // 100}.{p % 100:02d}"


def _d(s):
    return s.dt.strftime("%Y-%m-%d")


@pytest.fixture(scope="module")
def alt(tmp_path_factory, synth_data, rules):
    """Write alternative-schema files derived from the clean synthetic data, then run the pipeline."""
    from core.pipeline.run import load_clean, run_pipeline

    d = tmp_path_factory.mktemp("alt")
    src = d / "input"
    src.mkdir()
    opp = synth_data["opportunities"]
    kinds = {s["name"]: s["kind"] for s in rules["stages"]}
    won = opp[opp["stage"].map(kinds) == "won"]

    # deals (aliased headers; no accounts file)
    pd.DataFrame({"Deal Ref": opp["opp_id"], "Customer Code": opp["account_id"], "Team": opp["pod"],
                  "Owner": opp["owner_rep_id"], "Motion": opp["opp_type"], "Product": opp["sku"],
                  "Stage": opp["stage"], "Value": opp["amount_paise"].map(_amt), "Created": _d(opp["created_date"]),
                  "Closed": _d(opp["close_date"])}).to_csv(src / "deals.csv", index=False)
    pd.DataFrame({"Deal Ref": won["opp_id"], "Product": won["sku"], "Line Value": won["amount_paise"].map(_amt)}
                 ).to_csv(src / "line_items.csv", index=False)

    # aggregate finance = CRM won per (month, pod, motion), with deliberate, known perturbations
    w = won[won["close_date"] >= pd.Timestamp(rules["fiscal_year"]["start"])].copy()
    w["Month"] = w["close_date"].dt.strftime("%Y-%m")
    agg = w.groupby(["Month", "pod", "opp_type"])["amount_paise"].sum().reset_index()
    in_p = agg[agg["Month"] <= "2026-10"].sort_values(["Month", "pod", "opp_type"]).reset_index(drop=True)
    dropped, bumped = tuple(in_p.iloc[0][["Month", "pod", "opp_type"]]), tuple(in_p.iloc[1][["Month", "pod", "opp_type"]])
    keys = list(zip(agg["Month"], agg["pod"], agg["opp_type"]))
    agg = agg[[k != dropped for k in keys]].copy()
    agg.loc[[k == bumped for k in zip(agg["Month"], agg["pod"], agg["opp_type"])], "amount_paise"] += 100_000
    agg["Currency"] = "INR"
    existing = set(keys)
    fin_only = next((m, p, t) for m in ["2026-04", "2026-05", "2026-06"] for p in rules["pods"]
                    for t in rules["opp_types"] if (m, p, t) not in existing)
    extra = pd.DataFrame([{"Month": fin_only[0], "pod": fin_only[1], "opp_type": fin_only[2],
                           "amount_paise": 1_000_000, "Currency": "USD"},          # 10,000 USD
                          {"Month": "2026-11", "pod": rules["pods"][0], "opp_type": "new_logo",
                           "amount_paise": 5_000_000, "Currency": "INR"}])       # after cutoff
    agg = pd.concat([agg, extra], ignore_index=True)
    pd.DataFrame({"Period": agg["Month"], "Pod": agg["pod"], "Motion": agg["opp_type"],
                  "Booked": agg["amount_paise"].map(_amt), "Currency": agg["Currency"]}
                 ).to_csv(src / "finance_agg.csv", index=False)

    # invoices with payment status only
    inv = synth_data["invoices"]
    paid = inv["paid_amount_paise"].fillna(0).astype("int64")
    status = ["paid" if p == a else ("unpaid" if p == 0 else "partial") for p, a in zip(paid, inv["amount_paise"])]
    pd.DataFrame({"Invoice No": inv["invoice_id"], "Customer ID": inv["account_id"],
                  "Invoice Date": _d(inv["invoice_date"]), "Due Date": _d(inv["due_date"]),
                  "Invoice Amount": inv["amount_paise"].map(_amt), "Status": status}).to_csv(src / "invoices.csv", index=False)

    # monthly targets (no reps file), hiring plan, ramp
    reps = synth_data["reps"]
    months = pd.date_range(rules["fiscal_year"]["start"], rules["fiscal_year"]["end"], freq="MS")
    rows = [{"Rep": r.rep_id, "Pod": r.pod, "Role": r.role, "Month": m.strftime("%Y-%m"),
             "Target": _amt(int(r.annual_quota_paise) // 12)}
            for r in reps.itertuples() for m in months if m >= r.start_date.to_period("M").to_timestamp()]
    pd.DataFrame(rows).to_csv(src / "targets.csv", index=False)
    pd.DataFrame([{"Pod": rules["pods"][1], "Role": "AE", "Start": "2027-01-01", "Heads": 2, "Quota": "40000000.00"}]
                 ).to_csv(src / "hiring.csv", index=False)
    pd.DataFrame({"M": [1, 2, 3], "P": [0.3, 0.6, 0.9]}).to_csv(src / "ramp.csv", index=False)

    # activities keyed by deal only
    acts = synth_data["activities"]
    first_opp = opp.sort_values("opp_id").drop_duplicates("account_id").set_index("account_id")["opp_id"]
    pd.DataFrame({"Deal Ref": acts["account_id"].map(first_opp), "When": _d(acts["activity_date"]),
                  "Channel": acts["channel"]}).to_csv(src / "activities.csv", index=False)

    mapping = {
        "derive": {"accounts_from_deals": True, "reps_from_targets": True, "installed_base_from_won": True},
        "entities": {
            "opportunities": {"file": "deals.csv", "columns": {
                "opp_id": ["Opportunity ID", "Deal Ref"], "account_id": ["Account ID", "Customer Code"],
                "pod": "Team", "owner_rep_id": "Owner", "opp_type": "Motion", "sku": "Product", "stage": "Stage",
                "amount": "Value", "created_date": "Created", "close_date": "Closed"},
                "constants": {"currency": "INR"}, "unavailable": ["source"]},
            "deal_line_items": {"file": "line_items.csv",
                                "columns": {"opp_id": "Deal Ref", "sku": "Product", "amount": "Line Value"}},
            "finance_aggregate": {"file": "finance_agg.csv", "columns": {
                "month": "Period", "pod": "Pod", "motion": "Motion", "amount": "Booked", "currency": "Currency"}},
            "invoices": {"file": "invoices.csv", "columns": {
                "invoice_id": "Invoice No", "account_id": "Customer ID", "invoice_date": "Invoice Date",
                "due_date": "Due Date", "amount": "Invoice Amount", "payment_status": "Status"},
                "unavailable": ["paid_amount", "paid_date"]},
            "rep_targets": {"file": "targets.csv", "columns": {
                "rep_id": "Rep", "pod": "Pod", "role": "Role", "month": "Month", "target": "Target"}},
            "hiring_plan": {"file": "hiring.csv", "columns": {
                "pod": "Pod", "role": "Role", "start_date": "Start", "count": "Heads", "annual_quota": "Quota"}},
            "ramp": {"file": "ramp.csv", "columns": {"month_index": "M", "productivity": "P"}},
            "activities": {"file": "activities.csv", "columns": {
                "opp_id": "Deal Ref", "activity_date": "When", "channel": "Channel"}, "derived": ["account_id"]},
        },
    }
    r = copy.deepcopy(rules)
    r["basis"]["finance_amount_includes_gst"] = False
    r["currency"]["fx_to_inr"]["USD"] = FX_USD
    r["invoices"] = {"status_as_of": rules["cutoff"]}
    (d / "mapping.yaml").write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
    (d / "rules.yaml").write_text(yaml.safe_dump(r, sort_keys=False), encoding="utf-8")
    man = run_pipeline(src, d / "mapping.yaml", d / "rules.yaml", d / "alt.sqlite3", "synthetic")
    return {"data": load_clean(d / "alt.sqlite3"), "rules": r, "manifest": man, "dir": src, "mapping": mapping,
            "db": d / "alt.sqlite3", "rules_path": d / "rules.yaml",
            "dropped": dropped, "bumped": bumped, "fin_only": fin_only, "src": synth_data}


def test_mapping_valid_with_aliases_and_alternatives(alt):
    assert validate_mapping(alt["mapping"], alt["dir"]) == []
    m = alt["manifest"]
    assert m["finance_level"] == "aggregate"
    assert m["unavailable_fields"] == {"opportunities": ["source"], "invoices": ["paid_amount", "paid_date"]}
    assert len(m["derivations"]) >= 5


def test_mapping_rejects_unavailable_required_and_missing_alternatives(alt):
    bad = copy.deepcopy(alt["mapping"])
    bad["entities"]["opportunities"]["unavailable"] = ["stage"]
    bad["derive"]["reps_from_targets"] = False
    del bad["entities"]["finance_aggregate"]
    p = "\n".join(validate_mapping(bad, alt["dir"]))
    assert "'stage' cannot be marked unavailable" in p
    assert "required entity 'reps' not mapped" in p and "required entity 'finance_bookings' not mapped" in p


def test_unavailable_fields_stay_empty(alt):
    d = alt["data"]
    assert d["opportunities"]["source"].isna().all()
    assert d["accounts"][["industry", "segment", "employee_band", "region"]].isna().all().all()


def test_aggregate_bridge_balances_and_isolates_known_differences(alt):
    rc = reconcile(alt["data"], alt["rules"])
    assert rc["level"] == "aggregate" and rc["period"] == ["2026-04-01", "2026-10-31"]
    assert sum(b["paise"] for b in rc["bridge"][:-1]) == rc["bridge"][-1]["paise"]
    ex = {(e["bucket"], e["month"], e["pod"], e["motion"]): e["value_paise"] for e in rc["exceptions"]}
    opp = alt["data"]["opportunities"]
    won = opp[(opp["stage"] == "Closed Won")]
    m, p, t = alt["dropped"]
    exp_drop = int(won[(won["close_date"].dt.strftime("%Y-%m") == m) & (won["pod"] == p)
                       & (won["opp_type"] == t)]["amount_paise"].sum())
    assert ex[("agg_crm_only", m, p, t)] == exp_drop
    assert ex[("agg_variance",) + tuple(alt["bumped"])] == 100_000
    assert ex[("agg_finance_only",) + tuple(alt["fin_only"])] == int(1_000_000 * FX_USD)  # FX applied exactly
    assert len(ex) == 3  # nothing else differs
    assert not any(k[1] == "2026-11" for k in ex)  # post-cutoff month excluded


def test_aggregate_partial_cutoff_month_excluded_both_sides(alt):
    r = copy.deepcopy(alt["rules"])
    r["cutoff"] = "2026-10-15"
    rc = reconcile(alt["data"], r)
    assert rc["period"][1] == "2026-09-30" and rc["excluded_partial_months"] == ["2026-10"]
    assert sum(b["paise"] for b in rc["bridge"][:-1]) == rc["bridge"][-1]["paise"]
    from core.analytics.kpis import _bookings_frame

    assert _bookings_frame(alt["data"], r, rc)["date"].max() <= pd.Timestamp("2026-09-30")


def test_derived_accounts_activities_installed_base(alt):
    d, s = alt["data"], alt["src"]
    assert set(d["accounts"]["account_id"]) == set(d["opportunities"]["account_id"])
    assert len(d["opportunities"]) == len(s["opportunities"])  # no orphans dropped
    # activity account IDs via deal join equal the original account IDs
    has_opp = s["activities"]["account_id"].isin(set(s["opportunities"]["account_id"]))
    assert len(d["activities"]) == int(has_opp.sum())
    assert sorted(d["activities"]["account_id"]) == sorted(s["activities"].loc[has_opp, "account_id"])
    won = d["opportunities"][d["opportunities"]["stage"] == "Closed Won"]
    ib = d["installed_base"]
    assert len(ib) == len(won) and int(ib["arr_paise"].sum()) == int(won["amount_paise"].sum())
    assert (ib.sort_values(["account_id", "start_date"])["start_date"].values
            == won.sort_values(["account_id", "close_date"])["close_date"].values).all()


def test_payment_status_cutoff_aware(alt):
    d, s = alt["data"], alt["src"]
    inv = d["invoices"].set_index("invoice_id")
    src = s["invoices"].set_index("invoice_id")
    full = src["paid_amount_paise"].fillna(-1).astype("int64") == src["amount_paise"].astype("int64")
    assert (inv.loc[full[full].index, "paid_amount_paise"] == inv.loc[full[full].index, "amount_paise"]).all()
    assert (inv.loc[full[full].index, "paid_date"] == pd.Timestamp(alt["rules"]["cutoff"])).all()
    partial = inv["payment_status"] == "partial"
    assert inv.loc[partial, "paid_amount_paise"].isna().all()  # partial amount never guessed
    iss = d["_issues"]
    assert int((iss["rule"] == "partial_payment_amount_unknown").sum()) == int(partial.sum())


def test_targets_hiring_plan_ramp(alt):
    from core.analytics.common import apply_data_overrides

    d = alt["data"]
    reps = d["reps"].set_index("rep_id")
    t = d["rep_targets"]
    assert (reps["annual_quota_paise"] == t.groupby("rep_id")["target_paise"].sum().reindex(reps.index)).all()
    r = apply_data_overrides(alt["rules"], d)
    assert r["capacity"]["ramp_curve"] == [0.3, 0.6, 0.9]
    assert r["capacity"]["planned_hires"] == [{"pod": alt["rules"]["pods"][1], "role": "AE", "start": "2027-01-01",
                                               "count": 2, "annual_quota_cr": 4.0}]
    assert alt["rules"]["capacity"]["ramp_curve"] != [0.3, 0.6, 0.9]  # original rules untouched
    m = [pd.Timestamp("2026-11-01")]
    rq = ramped_quota(d["reps"], r, m, include_planned=False, targets=t)
    roles = set(r["capacity"]["quota_roles"])
    exp = t[(t["month"] == m[0]) & t["rep_id"].isin(d["reps"].loc[d["reps"]["role"].isin(roles), "rep_id"])]
    assert int(rq["paise"].sum()) == int(exp["target_paise"].sum())


def test_full_engine_and_outputs_on_alt_schema(alt, tmp_path):
    from core.analytics.engine import compute_all, to_json

    R, ranked = compute_all(alt["data"], alt["rules"])
    assert R["reconciliation"]["level"] == "aggregate"
    assert R["rules"]["capacity"]["ramp_curve"] == [0.3, 0.6, 0.9]
    for s in R["forecast"]["scenarios"].values():
        assert sum(s["by_component"].values()) == s["projection_paise"]
    to_json(R, tmp_path / "r.json")


@pytest.mark.parametrize("url", ["/", "/reconciliation/", "/kpis/", "/forecast/", "/capacity/", "/accounts/",
                                 "/quality/", "/downloads/"])
def test_deliverables_and_dashboard_on_alt_schema(alt, tmp_path_factory, client, settings, url):
    from pathlib import Path

    from core.services import build_outputs

    out = Path(tmp_path_factory.getbasetemp()) / "alt_out"
    settings.DATABASES["default"]["NAME"] = str(alt["db"])
    settings.OUTPUT_DIR = out
    if not (out / "results.json").exists():
        res = build_outputs(rules_path=alt["rules_path"], out_dir=out)
        for k, f in res["files"].items():
            assert Path(f).exists(), k
    r = client.get(url)
    assert r.status_code == 200 and b"SYNTHETIC" in r.content
