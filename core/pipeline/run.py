"""End-to-end, rerunnable pipeline: map -> validate -> clean -> SQLite (replace) + manifest."""
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd
import yaml

from .mapping import load_entities, load_mapping


def load_rules(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def run_pipeline(data_dir, mapping_path, rules_path, db_path, mode):
    from .validate import validate_all

    if mode not in ("synthetic", "real"):
        raise ValueError("mode must be 'synthetic' or 'real'")
    rules = load_rules(rules_path)
    mapping = load_mapping(mapping_path)
    frames = load_entities(mapping, data_dir)
    raw_counts = {e: (0 if df is None else len(df)) for e, df in frames.items()}
    notes = []
    clean, issues = validate_all(frames, rules, mapping, notes)

    files = sorted({spec["file"] for spec in mapping["entities"].values()})
    manifest = {
        "mode": mode, "run_at": datetime.now().isoformat(timespec="seconds"),
        "inputs": {f: _hash(Path(data_dir) / f) for f in files},
        "rules_hash": _hash(rules_path), "mapping_hash": _hash(mapping_path),
        "raw_rows": raw_counts,
        "clean_rows": {e: (0 if df is None else len(df)) for e, df in clean.items()},
        "issues_by_rule": issues.groupby(["entity", "rule"]).size().rename("n").reset_index().to_dict("records"),
        "missing_optional": [e for e, df in clean.items() if df is None],
        "derivations": notes,
        "unavailable_fields": {e: list(s.get("unavailable") or []) for e, s in mapping["entities"].items()
                               if s.get("unavailable")},
        "finance_level": "deal" if clean.get("finance_bookings") is not None else "aggregate",
    }
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as con:
        for e, df in clean.items():
            con.execute(f'DROP TABLE IF EXISTS "clean_{e}"')
            if df is not None:
                out = df.copy()
                for c in out.columns:
                    if c.endswith("_paise"):
                        out[c] = out[c].astype("Int64")
                out.to_sql(f"clean_{e}", con, index=False)
        issues.to_sql("validation_issues", con, index=False, if_exists="replace")
        con.execute("DROP TABLE IF EXISTS run_manifest")
        con.execute("CREATE TABLE run_manifest (json TEXT)")
        con.execute("INSERT INTO run_manifest VALUES (?)", (json.dumps(manifest, default=str),))
    return manifest


DATE_COLS = {"created_date", "close_date", "entered_date", "booking_date", "invoice_date", "due_date",
             "paid_date", "start_date", "end_date", "activity_date", "month"}


def load_clean(db_path):
    """Read cleaned tables + manifest back from SQLite."""
    from .schema import SCHEMA

    data = {}
    with sqlite3.connect(db_path) as con:
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "run_manifest" not in names:
            raise FileNotFoundError("No pipeline run found. Run: python manage.py run_pipeline ...")
        for e in SCHEMA:
            t = f"clean_{e}"
            if t in names:
                df = pd.read_sql(f'SELECT * FROM "{t}"', con)
                for c in df.columns:
                    if c in DATE_COLS:
                        df[c] = pd.to_datetime(df[c])
                    elif c.endswith("_paise"):
                        df[c] = df[c].astype("Int64")
                    elif c == "_dup_copy":
                        df[c] = df[c].astype(bool)
                data[e] = df
            else:
                data[e] = None
        data["_issues"] = pd.read_sql("SELECT * FROM validation_issues", con)
        data["_manifest"] = json.loads(con.execute("SELECT json FROM run_manifest").fetchone()[0])
    return data
