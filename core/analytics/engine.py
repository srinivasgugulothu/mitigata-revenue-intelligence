"""Compute every analytic once; results are JSON-serialisable (plus ranked DataFrames)."""
import json
import math

import pandas as pd

from .automation import automation_plan
from .findings import build_asks, build_findings, build_risks
from .forecast import run_forecast, stage_model
from .kpis import compute_kpis
from .reconcile import reconcile
from .scoring import backtest, crq_evidence, rank_all


def compute_all(data, rules):
    from .common import apply_data_overrides

    rules = apply_data_overrides(rules, data)
    cut = pd.Timestamp(rules["cutoff"])
    recon = reconcile(data, rules)
    sp = stage_model(data, rules, cut)
    kpis = compute_kpis(data, rules, recon, sp)
    ranked, notes = rank_all(data, rules)
    bts = {m: backtest(data, rules, m) for m in ranked}
    auto = automation_plan(data, rules, ranked["expansion"], bts["expansion"])
    fc = run_forecast(data, rules, recon, kpis, automation_rows=auto["contribution_rows"])
    recon.pop("finance_norm_excl_dups", None)
    R = {
        "data_mode": data["_manifest"]["mode"], "manifest": data["_manifest"],
        "issues": data["_issues"].groupby(["entity", "rule", "action"]).size().rename("n").reset_index().to_dict("records"),
        "rules": rules, "reconciliation": recon, "kpis": kpis, "forecast": fc,
        "backtests": bts, "automation": auto, "crq": crq_evidence(data, rules),
        "ranked_counts": {k: len(v) for k, v in ranked.items()}, "ranked_notes": notes,
    }
    R["findings"] = build_findings(R, rules)
    R["risks"] = build_risks(R, rules)
    R["asks"] = build_asks(R, rules)
    return R, ranked


def _default(o):
    if isinstance(o, (pd.Timestamp,)):
        return str(o.date())
    if hasattr(o, "isoformat"):
        return o.isoformat()
    if hasattr(o, "item"):
        return o.item()
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    return str(o)


def _clean(o):
    if isinstance(o, float) and (math.isnan(o) or math.isinf(o)):
        return None
    if isinstance(o, dict):
        return {str(k) if not isinstance(k, tuple) else "|".join(map(str, k)): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def to_json(R, path):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(_clean(json.loads(json.dumps(R, default=_default))), fh, indent=1, ensure_ascii=False)
