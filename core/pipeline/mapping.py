"""Load, validate and apply column mappings. Never echoes data values."""
from pathlib import Path

import pandas as pd
import yaml

from .schema import ALTERNATIVES, DERIVABLE_FIELDS, OPTIONAL_ENTITIES, REQUIRED_ENTITIES, SCHEMA, required_fields


class MappingError(Exception):
    """Raised with a list of human-readable problems (no data values)."""

    def __init__(self, problems):
        self.problems = problems
        super().__init__("Mapping invalid:\n  - " + "\n  - ".join(problems))


def load_mapping(path):
    with open(path, encoding="utf-8") as fh:
        m = yaml.safe_load(fh) or {}
    if "entities" not in m or not isinstance(m["entities"], dict):
        raise MappingError([f"{path}: top-level 'entities' section missing"])
    return m


def read_source(data_dir, spec, nrows=None):
    """Read one sheet/file as all-text DataFrame. Errors are re-raised without values."""
    path = Path(data_dir) / spec["file"]
    if not path.exists():
        raise MappingError([f"file not found: {spec['file']}"])
    try:
        if path.suffix.lower() in (".xlsx", ".xlsm", ".xls"):
            sheet = spec.get("sheet")
            if sheet is None:
                raise MappingError([f"{spec['file']}: 'sheet' is required for Excel sources"])
            xl = pd.ExcelFile(path)
            if sheet not in xl.sheet_names:
                raise MappingError([f"{spec['file']}: sheet '{sheet}' not found (sheets: {xl.sheet_names})"])
            return pd.read_excel(xl, sheet_name=sheet, dtype=str, nrows=nrows)
        return pd.read_csv(path, dtype=str, nrows=nrows, keep_default_na=True, encoding="utf-8-sig")
    except MappingError:
        raise
    except Exception as exc:  # do not leak parser messages that may quote cell contents
        raise MappingError([f"{spec['file']}: could not be read ({type(exc).__name__})"]) from None


def _alternative_ok(mapping, entity):
    """True when a required entity is legitimately replaced by an alternative input or derivation."""
    alt = ALTERNATIVES.get(entity)
    if not alt:
        return False
    if alt.startswith("derive."):
        return bool((mapping.get("derive") or {}).get(alt.split(".", 1)[1]))
    return alt in mapping["entities"]


def resolve_columns(spec, header):
    """Canonical field -> source column. A field may list several aliases; the first present wins.
    Fields listed under 'unavailable' resolve to None (left empty - never fabricated)."""
    out = {}
    for f, src in (spec.get("columns") or {}).items():
        cands = src if isinstance(src, list) else [src]
        cands = [c for c in cands if c]
        out[f] = next((c for c in cands if c in header), cands[0] if cands else None)
    for f in spec.get("unavailable") or []:
        out[f] = None
    return out


def validate_mapping(mapping, data_dir):
    """Return list of problems; empty list == valid. Checks files, sheets, columns, required fields."""
    problems = []
    ents = mapping["entities"]
    derive = mapping.get("derive") or {}
    for e in REQUIRED_ENTITIES:
        if e not in ents and not _alternative_ok(mapping, e):
            problems.append(f"required entity '{e}' not mapped")
    if derive.get("accounts_from_deals") and "accounts" in ents:
        problems.append("derive.accounts_from_deals is set but 'accounts' is also mapped (choose one)")
    if derive.get("reps_from_targets") and "rep_targets" not in ents:
        problems.append("derive.reps_from_targets requires the 'rep_targets' entity")
    if derive.get("installed_base_from_won") and "installed_base" in ents:
        problems.append("derive.installed_base_from_won is set but 'installed_base' is also mapped (choose one)")
    for e, spec in ents.items():
        if e not in SCHEMA:
            problems.append(f"unknown entity '{e}' (allowed: {sorted(SCHEMA)})")
            continue
        if not spec or "file" not in spec:
            problems.append(f"{e}: 'file' missing")
            continue
        cols = spec.get("columns") or {}
        consts = spec.get("constants") or {}
        unavailable = spec.get("unavailable") or []
        derived = spec.get("derived") or []
        for f in list(cols) + list(unavailable) + list(derived):
            if f not in SCHEMA[e]:
                problems.append(f"{e}: unknown canonical field '{f}'")
        for f in unavailable:
            if f in required_fields(e):
                problems.append(f"{e}: required field '{f}' cannot be marked unavailable")
        for f in derived:
            if (e, f) not in DERIVABLE_FIELDS:
                problems.append(f"{e}: field '{f}' is not derivable (derivable: {sorted(DERIVABLE_FIELDS)})")
        if e == "activities" and "account_id" in derived and not cols.get("opp_id"):
            problems.append("activities: deriving account_id requires activities.opp_id to be mapped")
        if e == "reps" and "annual_quota" in derived and "rep_targets" not in ents:
            problems.append("reps: deriving annual_quota requires the 'rep_targets' entity")
        missing = [f for f in required_fields(e) if not cols.get(f) and f not in consts and f not in derived]
        if missing:
            problems.append(f"{e}: unmapped required fields {missing}")
        try:
            header = read_source(data_dir, spec, nrows=0).columns
        except MappingError as me:
            problems.extend(f"{e}: {p}" for p in me.problems)
            continue
        resolved = resolve_columns(spec, header)
        absent = [src for f, src in resolved.items() if src and src not in header]
        if absent:
            problems.append(f"{e}: source columns not found in file: {absent}")
    return problems


def apply_mapping(df, spec, entity):
    """Rename source columns to canonical names, add constants, apply value maps."""
    resolved = resolve_columns(spec, df.columns)
    cols = {src: f for f, src in resolved.items() if src}
    out = df[list(cols)].rename(columns=cols).copy()
    for f, v in (spec.get("constants") or {}).items():
        out[f] = str(v)
    for f in SCHEMA[entity]:
        if f not in out.columns:
            out[f] = pd.NA
    for f, vmap in (spec.get("value_maps") or {}).items():
        if f in out.columns:
            out[f] = out[f].map(lambda x, vm=vmap: vm.get(x, x) if isinstance(x, str) else x)
    return out[list(SCHEMA[entity])]


def load_entities(mapping, data_dir):
    """Validate then load every mapped entity. Raises MappingError if anything is unmapped."""
    problems = validate_mapping(mapping, data_dir)
    if problems:
        raise MappingError(problems)
    frames = {}
    for e, spec in mapping["entities"].items():
        frames[e] = apply_mapping(read_source(data_dir, spec), spec, e)
    for e in list(OPTIONAL_ENTITIES) + list(REQUIRED_ENTITIES):
        frames.setdefault(e, None)
    return frames
