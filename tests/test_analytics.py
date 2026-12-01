"""Reconciliation, KPI and forecast edge cases on small hand-built SYNTHETIC fixtures."""
import copy

import pandas as pd
import pytest

from core.analytics.common import normalize_paise, rate
from core.analytics.forecast import backtest_forecast, project, run_forecast, stage_model
from core.analytics.kpis import compute_kpis
from core.analytics.reconcile import reconcile
from core.pipeline.schema import SCHEMA
from core.pipeline.validate import validate_all


def frame(entity, rows):
    cols = list(SCHEMA[entity])
    return pd.DataFrame([dict(zip(cols, r)) for r in rows], columns=cols, dtype="object")


def mini(rules, fin_rows, opp_rows):
    acc = frame("accounts", [["A1", "n1", "Pod-North"], ["A2", "n2", "Pod-South"]])
    reps = frame("reps", [["R1", "Pod-North", "AE", "2024-01-01", None, "120000000"]])
    inv = frame("invoices", [["I1", "A1", "2026-05-01", "2026-06-15", "100", "100", "2026-06-10"]])
    frames = {"accounts": acc, "reps": reps, "invoices": inv, "opportunities": frame("opportunities", opp_rows),
              "finance_bookings": frame("finance_bookings", fin_rows),
              "stage_history": None, "installed_base": None, "activities": None}
    clean, _ = validate_all(frames, rules)
    return clean


def O(i, acc, amt, stage="Closed Won", close="2026-06-10", t="new_logo", created="2026-03-01"):
    return [i, acc, "Pod-North", "R1", t, "CRQ", stage, str(amt), "INR", created, close, "LinkedIn"]


def F(i, opp, acc, amt, d="2026-06-12"):
    return [i, opp, acc, d, str(amt), "INR"]


def test_bridge_balances_and_isolates_ambiguity(rules):
    opps = [O("O1", "A1", 1000), O("O2", "A1", 2000), O("O3", "A1", 500), O("O4", "A2", 700),
            O("O5", "A2", 700), O("O6", "A1", 300, close="2026-03-20"), O("O7", "A1", 900, stage="Proposal",
                                                                          close="2026-12-01")]
    g = 1.18
    fins = [F("B1", "O1", "A1", 1000 * g),                    # 1:1 match
            F("B2", "O2", "A1", 1000 * g), F("B3", "O2", "A1", 1000 * g),   # split -> ambiguous n:1
            F("B4", None, "A2", 700 * g),                      # composite key hits O4 and O5 -> ambiguous 1:2
            F("B5", "O6", "A1", 300 * g),                      # CRM won in FY26, booked in FY27 -> timing
            F("B6", "O7", "A1", 900 * g),                      # booked against open deal
            F("B7", None, "A1", 4444 * g),                     # finance-only
            F("B1", "O1", "A1", 1000 * g)]                     # exact duplicate row
    data = mini(rules, fins, opps)
    r = reconcile(data, rules)
    lab = {l["label"]: l for l in r["bridge"]}
    total = sum(l["paise"] for l in r["bridge"] if l["kind"] != "end")
    assert total == r["bridge"][-1]["paise"]                  # exact, zero tolerance
    assert lab["Less: CRM won, ambiguous match (isolated)"]["count"] == 3   # O2, O4, O5
    assert lab["Add: finance rows, ambiguous match (isolated)"]["count"] == 3   # B2, B3, B4
    assert lab["Less: CRM won, no finance booking"]["count"] == 1   # O3
    assert lab["Add: finance-only bookings (no CRM deal)"]["count"] == 1
    assert lab["Add: exact duplicate finance rows"]["count"] == 1
    assert lab["Add: finance booked in period, CRM won outside period (timing)"]["count"] == 1
    assert lab["Add: finance booked against non-won CRM deal"]["count"] == 1
    assert r["match_stats"]["matched_in_period"] == 1
    # never auto-matched by fuzzy logic; same-account pairs only offered for review
    assert all("booking_id" in c and "opp_id" in c for c in r["manual_review_candidates"])
    assert {"O7"} <= set(r["finance_linked_opp_ids"])


def test_composite_exact_match_only(rules):
    opps = [O("O1", "A1", 1000)]
    data = mini(rules, [F("B1", None, "A1", 1000 * 1.18 + 0.05)], opps)   # 5 paise off -> NOT matched
    r = reconcile(data, rules)
    assert r["match_stats"]["matched_in_period"] == 0
    data = mini(rules, [F("B1", None, "A1", 1000 * 1.18)], opps)
    assert reconcile(data, rules)["match_stats"]["by_method"] == {"composite": 1}


def test_split_allowed_when_configured(rules):
    rl = copy.deepcopy(rules)
    rl["reconciliation"]["allow_split_bookings"] = True
    data = mini(rl, [F("B1", "O1", "A1", 590), F("B2", "O1", "A1", 590)], [O("O1", "A1", 1000)])
    r = reconcile(data, rl)
    assert r["match_stats"]["matched_in_period"] == 1
    assert sum(l["paise"] for l in r["bridge"] if l["kind"] != "end") == r["bridge"][-1]["paise"]


def test_gst_normalisation_exact(rules):
    s = pd.Series([118000, 1], dtype="Int64")
    assert normalize_paise(s, True, rules).tolist() == [100000, 1]
    assert normalize_paise(s, False, rules).tolist() == [118000, 1]


def test_rate_zero_denominator_and_small_n():
    assert rate(0, 0, 0, 20) == {"value": None, "num": 0, "den": 0, "n": 0, "flag": "no data"}
    assert rate(3, 5, 5, 20)["flag"] == "insufficient data"


def test_kpis_small_sample_flags(rules):
    data = mini(rules, [F("B1", "O1", "A1", 1180)], [O("O1", "A1", 1000), O("O2", "A1", 500, stage="Closed Lost")])
    r = reconcile(data, rules)
    k = compute_kpis(data, rules, r, stage_model(data, rules, pd.Timestamp(rules["cutoff"])))
    c = k["company"]
    assert c["win_rate_count"]["value"] == 0.5 and c["win_rate_count"]["flag"] == "insufficient data"
    assert c["bookings_paise"] == 100000   # GST excluded
    assert c["collection_rate"]["value"] == 1.0


# ---------------- forecast on full synthetic dataset ----------------
@pytest.fixture(scope="module")
def fc(synth_data, rules):
    r = reconcile(synth_data, rules)
    k = compute_kpis(synth_data, rules, r, stage_model(synth_data, rules, pd.Timestamp(rules["cutoff"])))
    return r, k, run_forecast(synth_data, rules, r, k)


def test_synthetic_bridge_balances(fc):
    r = fc[0]
    assert sum(l["paise"] for l in r["bridge"] if l["kind"] != "end") == r["bridge"][-1]["paise"]


def test_scenarios_ordered_and_capped(fc):
    s = fc[2]["scenarios"]
    assert s["low"]["fy_total_paise"] <= s["base"]["fy_total_paise"] <= s["high"]["fy_total_paise"]
    for sc in s.values():
        capped = {}
        for row in sc["by_month_pod"]:
            capped[row["pod"]] = capped.get(row["pod"], 0) + row["paise"]
        pend = 0  # pending bookings are already won -> not subject to cap
        for pod, cap in sc["capacity_by_pod"].items():
            assert capped.get(pod, 0) - pend <= cap + sc["by_component"].get("c_pending_booking", 0) + 5


def test_no_double_count_booked_open_deals(fc, synth_data, rules):
    r = fc[0]
    meta = fc[2]["scenarios"]["base"]
    assert meta["excluded_open_already_booked_n"] >= 1
    rows, _ = project(synth_data, rules, pd.Timestamp(rules["cutoff"]), [pd.Timestamp("2026-11-01")],
                      rules["forecast"]["scenarios"]["base"], exclude_ids=frozenset(r["finance_linked_opp_ids"]))
    assert all(row["component"] in ("a_open_pipeline", "b_new_pipeline") for row in rows)


def test_new_pipeline_term_uses_only_post_reference_deals(synth_data, rules):
    """(b) at a past as-of date must not change when post-as-of rows are deleted (no leakage)."""
    as_of = pd.Timestamp("2026-05-31")
    months = list(pd.date_range("2026-06-01", "2026-10-01", freq="MS"))
    sc = rules["forecast"]["scenarios"]["base"]
    full, _ = project(synth_data, rules, as_of, months, sc)
    cut = dict(synth_data)
    o = synth_data["opportunities"]
    keep = o["created_date"] <= as_of
    cut["opportunities"] = o[keep].copy()
    # remove any knowledge of outcomes after as_of: closes after as_of become unknown/open in history
    h = synth_data["stage_history"]
    cut["stage_history"] = h[h["entered_date"] <= as_of]
    co = cut["opportunities"]
    later = co["close_date"] > as_of
    co.loc[later & co["stage"].isin(["Closed Won", "Closed Lost"]), "stage"] = "Prospecting"
    co.loc[later, "close_date"] = as_of + pd.Timedelta(days=30)
    trunc, _ = project(cut, rules, as_of, months, sc)
    tot = lambda rows, c: round(sum(x["paise"] for x in rows if x["component"] == c))
    assert tot(full, "b_new_pipeline") == tot(trunc, "b_new_pipeline")
    assert tot(full, "a_open_pipeline") == tot(trunc, "a_open_pipeline")


def test_stage_model_ignores_future_closes(synth_data, rules):
    early = stage_model(synth_data, rules, pd.Timestamp("2025-09-30"))
    late = stage_model(synth_data, rules, pd.Timestamp("2026-10-31"))
    assert early[("*", "Proposal")]["n"] < late[("*", "Proposal")]["n"]


def test_forecast_backtest_reports_error(synth_data, rules):
    bt = backtest_forecast(synth_data, rules)
    assert bt["available"] and bt["actual_total_paise"] > 0 and bt["error_pct"] is not None
