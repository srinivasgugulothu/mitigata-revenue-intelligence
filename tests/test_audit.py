"""Final-audit regression tests (synthetic data only)."""
import pandas as pd
from openpyxl import load_workbook

from core.analytics.forecast import booked_opp_ids
from core.analytics.reconcile import reconcile


def test_booked_exclusions_respect_historical_cutoff(synth_data, rules):
    r = reconcile(synth_data, rules)
    early, late = pd.Timestamp("2026-05-31"), pd.Timestamp(rules["cutoff"])
    e, l_ = booked_opp_ids(synth_data, r, early), booked_opp_ids(synth_data, r, late)
    assert e < l_  # strictly fewer bookings known earlier
    fin = synth_data["finance_bookings"]
    future_only = set(fin.loc[fin["booking_date"] > early, "crm_opp_id"].dropna()) - set(
        fin.loc[fin["booking_date"] <= early, "crm_opp_id"].dropna())
    assert future_only and not (future_only & e)  # no post-as-of booking leaks into the exclusion set


def test_exclusion_set_unchanged_when_future_bookings_deleted(synth_data, rules):
    as_of = pd.Timestamp("2026-05-31")
    r = reconcile(synth_data, rules)
    cut = dict(synth_data)
    cut["finance_bookings"] = synth_data["finance_bookings"][synth_data["finance_bookings"]["booking_date"] <= as_of]
    assert booked_opp_ids(synth_data, r, as_of) == booked_opp_ids(cut, reconcile(cut, rules), as_of)


def test_forecast_totals_add_up(synth_data, rules):
    from core.analytics.engine import compute_all

    R, ranked = compute_all(synth_data, rules)
    fc = R["forecast"]
    for s in fc["scenarios"].values():
        assert sum(s["by_component"].values()) == s["projection_paise"] == sum(x["paise"] for x in s["by_month_pod"])
        assert s["fy_total_paise"] == fc["ytd_actual_paise"] + s["projection_paise"]
        pend = {}
        for x in s["by_month_pod"]:
            pend[x["pod"]] = pend.get(x["pod"], 0) + x["paise"]
        for pod, cap in s["capacity_by_pod"].items():  # capped parts <= capacity (+ pending, which is uncapped)
            assert pend.get(pod, 0) <= cap + s["by_component"].get("c_pending_booking", 0) + len(fc["months"]) * 10
    assert len(ranked["expansion"]) >= 50 and len(ranked["outbound_calling"]) >= 50 and len(ranked["linkedin"]) >= 50


def test_workbook_values_deterministic(synth_data, rules, tmp_path):
    from core.analytics.engine import compute_all
    from core.exports.excel import write_workbook

    vals = []
    for i in range(2):
        R, ranked = compute_all(synth_data, rules)
        p = tmp_path / f"m{i}.xlsx"
        write_workbook(R, ranked, synth_data, rules, p)
        wb = load_workbook(p)
        vals.append({(ws.title, c.coordinate): c.value for ws in wb for row in ws.iter_rows() for c in row})
    assert vals[0] == vals[1]
