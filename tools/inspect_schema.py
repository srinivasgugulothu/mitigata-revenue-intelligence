"""Standalone schema inspector & mapping validator (no Django, no network).

Prints ONLY structure: file/sheet names, column names, inferred type, null %, distinct count
and min/max for date-like columns. Row values are never printed or written.

Usage (Windows, from project root):
  python tools\\inspect_schema.py inspect <data_dir> [--out data\\real\\mapping.local.yaml]
  python tools\\inspect_schema.py validate <mapping.yaml> --data <data_dir>
Exit codes: 0 ok, 1 mapping invalid / unmapped required fields, 2 usage or read error.
"""
import argparse
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import yaml  # noqa: E402

from core.pipeline.mapping import MappingError, load_mapping, validate_mapping  # noqa: E402
from core.pipeline.schema import SCHEMA, norm, required_fields  # noqa: E402

SUPPORTED = {".csv", ".xlsx", ".xlsm"}


def _infer(series):
    s = series.dropna().astype(str).str.strip()
    s = s[s != ""]
    if s.empty:
        return "empty", None
    num = pd.to_numeric(s.str.replace(",", "", regex=False), errors="coerce")
    if num.notna().mean() >= 0.95:
        return "numeric", None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        dt = pd.to_datetime(s, errors="coerce", format="mixed", dayfirst=False)
    if dt.notna().mean() >= 0.95:
        return "date", (dt.min().date().isoformat(), dt.max().date().isoformat())
    return "text", None


def iter_tables(path):
    path = Path(path)
    files = [path] if path.is_file() else sorted(p for p in path.iterdir() if p.suffix.lower() in SUPPORTED)
    for f in files:
        try:
            if f.suffix.lower() == ".csv":
                yield f, None, pd.read_csv(f, dtype=str, encoding="utf-8-sig")
            else:
                xl = pd.ExcelFile(f)
                for sh in xl.sheet_names:
                    yield f, sh, pd.read_excel(xl, sheet_name=sh, dtype=str)
        except Exception as exc:
            print(f"[skip] {f.name}: unreadable ({type(exc).__name__})")


def profile(df):
    rows = []
    for c in df.columns:
        kind, rng = _infer(df[c])
        rows.append({"column": str(c), "type": kind, "null_pct": round(float(df[c].isna().mean() * 100), 1),
                     "distinct": int(df[c].nunique(dropna=True)), "date_range": rng})
    return rows


def suggest(tables):
    """Template mapping: exact normalised-name matches only (no fuzzy guessing)."""
    ents = {}
    for e, fields in SCHEMA.items():
        best = None
        for f, sh, df in tables:
            normed = {norm(c): str(c) for c in df.columns}
            hits = {fld: normed[norm(fld)] for fld in fields if norm(fld) in normed}
            if best is None or len(hits) > len(best[2]):
                best = (f, sh, hits)
        f, sh, hits = best if best else (None, None, {})
        ents[e] = {"file": f.name if f else "TODO", "sheet": sh,
                   "columns": {fld: hits.get(fld) for fld in fields}}
    return {"entities": ents}


def cmd_inspect(args):
    src = Path(args.path)
    if not src.exists():
        print(f"path not found: {src}")
        return 2
    tables = list(iter_tables(src))
    for f, sh, df in tables:
        print(f"\n== {f.name}" + (f" [sheet: {sh}]" if sh else "") + f"  rows={len(df)} cols={df.shape[1]}")
        for r in profile(df):
            rng = f"  range={r['date_range'][0]}..{r['date_range'][1]}" if r["date_range"] else ""
            print(f"   - {r['column']:<32} {r['type']:<8} null={r['null_pct']:>5}%  distinct={r['distinct']}{rng}")
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            fh.write("# Generated template - review every field. Keep real mappings out of Git (*.local.yaml).\n")
            fh.write("# Required fields per entity: " + "; ".join(f"{e}={required_fields(e)}" for e in SCHEMA) + "\n")
            yaml.safe_dump(suggest(tables), fh, sort_keys=False, allow_unicode=True)
        print(f"\nTemplate mapping written: {out}")
    return 0


def cmd_validate(args):
    try:
        mapping = load_mapping(args.mapping)
        problems = validate_mapping(mapping, args.data)
    except MappingError as me:
        problems = me.problems
    except FileNotFoundError:
        print(f"mapping file not found: {args.mapping}")
        return 2
    if problems:
        print("MAPPING INVALID:")
        for p in problems:
            print("  -", p)
        return 1
    print("Mapping OK: all required entities and fields are mapped and present.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("inspect")
    a.add_argument("path")
    a.add_argument("--out")
    b = sub.add_parser("validate")
    b.add_argument("mapping")
    b.add_argument("--data", required=True)
    args = ap.parse_args(argv)
    return cmd_inspect(args) if args.cmd == "inspect" else cmd_validate(args)


if __name__ == "__main__":
    sys.exit(main())
