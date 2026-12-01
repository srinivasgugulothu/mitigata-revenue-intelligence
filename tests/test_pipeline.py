import subprocess
import sys

import pandas as pd
import pytest
import yaml

from core.pipeline.mapping import MappingError, load_entities, validate_mapping
from core.pipeline.validate import to_paise, validate_all, validate_entity

from .conftest import ROOT

SECRET = "ZZ-CONFIDENTIAL-VALUE-123"


def _write_multisheet(tmp_path):
    p = tmp_path / "crm.xlsx"
    with pd.ExcelWriter(p) as xw:
        pd.DataFrame({"Deal No": ["D1", "D2"], "Value": ["100", "200"], "Customer": [SECRET, SECRET],
                      "Opened": ["2026-01-01", "2026-02-01"]}).to_excel(xw, sheet_name="Deals", index=False)
        pd.DataFrame({"Acct": ["A1"], "Name": [SECRET]}).to_excel(xw, sheet_name="Accts", index=False)
    return p


def test_inspector_multisheet_never_prints_values(tmp_path):
    _write_multisheet(tmp_path)
    out = tmp_path / "m.local.yaml"
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "inspect_schema.py"), "inspect", str(tmp_path),
                        "--out", str(out)], capture_output=True, text=True)
    assert r.returncode == 0
    assert "[sheet: Deals]" in r.stdout and "[sheet: Accts]" in r.stdout
    assert SECRET not in r.stdout and SECRET not in r.stderr
    assert SECRET not in out.read_text(encoding="utf-8")


def test_validate_fails_clearly_on_unmapped_required(tmp_path):
    _write_multisheet(tmp_path)
    m = {"entities": {"opportunities": {"file": "crm.xlsx", "sheet": "Deals",
                                        "columns": {"opp_id": "Deal No", "amount": "Value"}}}}
    mp = tmp_path / "m.yaml"
    mp.write_text(yaml.safe_dump(m))
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "inspect_schema.py"), "validate", str(mp),
                        "--data", str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 1
    assert "unmapped required fields" in r.stdout and "stage" in r.stdout
    assert "required entity 'accounts' not mapped" in r.stdout
    assert SECRET not in r.stdout


def test_missing_sheet_and_column_reported(tmp_path):
    _write_multisheet(tmp_path)
    m = {"entities": {"accounts": {"file": "crm.xlsx", "sheet": "Nope", "columns": {}},
                      "reps": {"file": "crm.xlsx", "sheet": "Accts",
                               "columns": {"rep_id": "Acct", "pod": "Missing Col", "role": "Acct",
                                           "start_date": "Acct", "annual_quota": "Acct"}}}}
    probs = validate_mapping(m, tmp_path)
    assert any("sheet 'Nope' not found" in p for p in probs)
    assert any("Missing Col" in p for p in probs)
    with pytest.raises(MappingError):
        load_entities(m, tmp_path)


def test_to_paise_exact():
    assert to_paise("1,234.565") == 123456  # banker's rounding
    assert to_paise("0.1") + to_paise("0.2") == to_paise("0.3")
    assert to_paise("abc") is None


def _opps(rows):
    cols = ["opp_id", "account_id", "pod", "owner_rep_id", "opp_type", "sku", "stage", "amount", "currency",
            "created_date", "close_date", "source"]
    return pd.DataFrame(rows, columns=cols, dtype="object")


def test_validation_quarantines_without_values(rules):
    good = ["O1", "A1", "Pod-North", "R1", "new_logo", "CRQ", "Proposal", "100", "INR", "2026-01-01", "2026-03-01", "x"]
    rows = [good,
            ["O2", "A1", "Pod-North", "R1", "new_logo", "CRQ", "Won-ish", "100", "INR", "2026-01-01", "2026-03-01", "x"],
            ["O3", "A1", "Pod-North", "R1", "new_logo", "CRQ", "Proposal", "-5", "INR", "2026-01-01", "2026-03-01", "x"],
            ["O4", "A1", "Pod-North", "R1", "new_logo", "CRQ", "Proposal", "5", "INR", "2026-02-30", "2026-03-01", "x"],
            ["O5", "A1", "Pod-North", "R1", "new_logo", "CRQ", "Proposal", "5", "INR", "2026-05-01", "2026-03-01", "x"],
            ["O6", "A1", "Pod-North", "R1", "new_logo", "CRQ", "Proposal", "5", "XYZ", "2026-01-01", "2026-03-01", "x"],
            ["O7", "A1", "Pod-North", "R1", "new_logo", "CRQ", "Proposal", "5", "INR", "2026-01-01", "2026-03-01", "x"],
            ["O7", "A1", "Pod-North", "R1", "new_logo", "CRQ", "Proposal", "9", "INR", "2026-01-01", "2026-03-01", "x"],
            ["O1", "A1", "Pod-North", "R1", "new_logo", "CRQ", "Proposal", "100", "INR", "2026-01-01", "2026-03-01", "x"],
            [None, "A1", "Pod-North", "R1", "new_logo", "CRQ", "Proposal", "5", "INR", "2026-01-01", "2026-03-01", "x"]]
    issues = []
    clean = validate_entity("opportunities", _opps(rows), rules, issues)
    rules_hit = {i["rule"] for i in issues}
    assert {"unknown_stage", "negative_amount", "invalid_date", "close_before_created", "unknown_currency",
            "conflicting_duplicate_key", "exact_duplicate", "required_missing"} <= rules_hit
    assert clean["opp_id"].tolist() == ["O1"]
    assert all(set(i) == {"entity", "source_row", "field", "rule", "action"} for i in issues)


def test_finance_exact_duplicates_kept_and_flagged(rules):
    df = pd.DataFrame({"booking_id": ["B1", "B1"], "crm_opp_id": ["O1", "O1"], "account_id": ["A", "A"],
                       "booking_date": ["2026-05-01"] * 2, "amount": ["118", "118"], "currency": ["INR"] * 2})
    issues = []
    out = validate_entity("finance_bookings", df, rules, issues)
    assert len(out) == 2 and out["_dup_copy"].sum() == 1


def test_synthetic_pipeline_is_deterministic(tmp_path, synth_data):
    from core.pipeline.run import load_clean, run_pipeline
    from core.pipeline.synthetic import generate

    generate(tmp_path / "d", seed=42)
    db = tmp_path / "x.sqlite3"
    m1 = run_pipeline(tmp_path / "d", ROOT / "config" / "schema_mapping.yaml",
                      ROOT / "config" / "business_rules.yaml", db, "synthetic")
    m2 = run_pipeline(tmp_path / "d", ROOT / "config" / "schema_mapping.yaml",
                      ROOT / "config" / "business_rules.yaml", db, "synthetic")  # rerun replaces
    assert m1["clean_rows"] == m2["clean_rows"] == synth_data["_manifest"]["clean_rows"]
    # CSV bytes identical (xlsx zip embeds a save timestamp, so compare its contents via row counts above)
    csvs = {k: v for k, v in m1["inputs"].items() if k.endswith(".csv")}
    assert csvs == {k: v for k, v in synth_data["_manifest"]["inputs"].items() if k.endswith(".csv")}
    again = load_clean(db)
    assert len(again["opportunities"]) == len(synth_data["opportunities"])


def test_orphan_and_pod_checks(rules):
    acc = pd.DataFrame({"account_id": ["A1"], "account_name": ["n"], "pod": ["Pod-X"], "industry": [None],
                        "segment": [None], "employee_band": [None], "region": [None]}, dtype="object")
    opp = _opps([["O1", "A9", "Pod-North", "R", "new_logo", "CRQ", "Proposal", "1", "INR", "2026-01-01",
                  "2026-02-01", "s"]])
    empty = {e: pd.DataFrame(columns=c) for e, c in {}.items()}
    frames = {"accounts": acc, "opportunities": opp, "finance_bookings": None, "invoices": None, "reps":
              pd.DataFrame({"rep_id": ["R"], "pod": ["Pod-North"], "role": ["AE"], "start_date": ["2025-01-01"],
                            "end_date": [None], "annual_quota": ["1"]}, dtype="object"), **empty}
    clean, issues = validate_all(frames, rules)
    assert len(clean["opportunities"]) == 0
    assert set(issues["rule"]) >= {"unknown_account", "pod_not_in_config"}
