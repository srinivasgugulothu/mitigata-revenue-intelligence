import pandas as pd
import pytest

from core.analytics.engine import compute_all
from core.analytics.scoring import backtest, expansion_features, new_logo_features, rank_all
from core.exports.assets import write_assets


@pytest.fixture(scope="module")
def engine(synth_data, rules):
    return compute_all(synth_data, rules)


def test_rankings_deterministic_and_sized(synth_data, rules):
    a, notes = rank_all(synth_data, rules)
    b, _ = rank_all(synth_data, rules)
    for m in a:
        pd.testing.assert_frame_equal(a[m], b[m])
    assert len(a["expansion"]) >= 50
    assert not set(a["outbound_calling"]["account_id"]) & set(a["linkedin"]["account_id"])  # one primary motion


def test_insufficient_accounts_reported_honestly(synth_data, rules):
    import copy
    r = copy.deepcopy(rules)
    r["scoring"]["min_eligible"] = 10_000
    ranked, notes = rank_all(synth_data, r)
    assert all("ONLY" in n and "not padded" in n for n in notes.values())
    assert len(ranked["expansion"]) < 10_000


def test_backtest_features_ignore_future_rows(synth_data, rules):
    """Deleting every row dated after T0 must not change T0 features (leakage guard)."""
    t0 = pd.Timestamp(rules["scoring"]["as_of_backtest"])
    full = expansion_features(synth_data, rules, t0)
    cut = dict(synth_data)
    cut["installed_base"] = synth_data["installed_base"][synth_data["installed_base"]["start_date"] <= t0]
    cut["activities"] = synth_data["activities"][synth_data["activities"]["activity_date"] <= t0]
    inv = synth_data["invoices"].copy()
    inv = inv[inv["invoice_date"] <= t0]
    inv.loc[inv["paid_date"] > t0, ["paid_date", "paid_amount"]] = [pd.NaT, None]
    cut["invoices"] = inv
    o = synth_data["opportunities"]
    cut["opportunities"] = o[o["created_date"] <= t0].copy()
    co = cut["opportunities"]
    co.loc[co["close_date"] > t0, "stage"] = "Proposal"
    trunc = expansion_features(cut, rules, t0)
    pd.testing.assert_frame_equal(full, trunc)
    nl_full = new_logo_features(synth_data, rules, t0, "call")
    nl_trunc = new_logo_features(cut, rules, t0, "call")
    pd.testing.assert_frame_equal(nl_full.reset_index(drop=True), nl_trunc.reset_index(drop=True))


def test_backtest_structure(synth_data, rules):
    bt = backtest(synth_data, rules, "expansion")
    assert bt["available"] and bt["eligible_n"] > 0 and bt["positives_n"] > 0
    assert {x["k"] for x in bt["at_k"]} <= {10, 20, 50}
    assert all(x["naive_precision"] is not None for x in bt["at_k"])


def test_candidate_sku_policy(engine, rules):
    R, ranked = engine
    if R["crq"]["verdict"] != "supported":
        assert rules["candidate_sku"] not in set(ranked["expansion"]["recommended_sku"])


def test_findings_have_evidence(engine):
    R, _ = engine
    f = R["findings"]
    assert 3 <= len(f) <= 5
    assert f[0]["title"].startswith("Base forecast")
    for x in f:
        assert x["n"] >= 1 and x["denominator"] and x["impact_paise"] >= 0 and x["owner"]


def test_automation_never_exceeds_pool(engine):
    R, ranked = engine
    a = R["automation"]
    assert a["accounts_worked_in_fy"] <= a["pool_size"] == len(ranked["expansion"])
    assert R["forecast"]["scenarios"]["base"]["by_component"].get("d_automation", 0) == 0  # high only


def test_assets_no_email_and_labelled(engine, rules, tmp_path):
    R, ranked = engine
    n = write_assets(ranked, rules, R["crq"], "synthetic", tmp_path)
    assert n == 20
    txt = (tmp_path / "top20_expansion_assets.md").read_text(encoding="utf-8")
    assert "SYNTHETIC DEMO" in txt and "@" not in txt and "subject:" not in txt.lower()
    assert txt.count("### Call script") == 20 and txt.count("### LinkedIn sequence") == 20
    for m in ("expansion", "outbound_calling", "linkedin"):
        df = pd.read_csv(tmp_path / f"ranked_accounts_{m}.csv")
        assert (df["data_mode"] == "synthetic").all()
