"""Load, validate and apply column mappings. Never echoes data values."""
from pathlib import Path

import pandas as pd
import yaml

from .schema import OPTIONAL_ENTITIES, REQUIRED_ENTITIES, SCHEMA, required_fields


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


def validate_mapping(mapping, data_dir):
    """Return list of problems; empty list == valid. Checks files, sheets, columns, required fields."""
    problems = []
    ents = mapping["entities"]
    for e in REQUIRED_ENTITIES:
        if e not in ents:
            problems.append(f"required entity '{e}' not mapped")
    for e, spec in ents.items():
        if e not in SCHEMA:
            problems.append(f"unknown entity '{e}' (allowed: {sorted(SCHEMA)})")
            continue
        if not spec or "file" not in spec:
            problems.append(f"{e}: 'file' missing")
            continue
        cols = spec.get("columns") or {}
        consts = spec.get("constants") or {}
        for f in cols:
            if f not in SCHEMA[e]:
                problems.append(f"{e}: unknown canonical field '{f}'")
        missing = [f for f in required_fields(e) if not cols.get(f) and f not in consts]
        if missing:
            problems.append(f"{e}: unmapped required fields {missing}")
        try:
            header = read_source(data_dir, spec, nrows=0).columns
        except MappingError as me:
            problems.extend(f"{e}: {p}" for p in me.problems)
            continue
        absent = [src for f, src in cols.items() if src and src not in header]
        if absent:
            problems.append(f"{e}: source columns not found in file: {absent}")
    return problems


def apply_mapping(df, spec, entity):
    """Rename source columns to canonical names, add constants, apply value maps."""
    cols = {src: f for f, src in (spec.get("columns") or {}).items() if src}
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
    for e in OPTIONAL_ENTITIES:
        frames.setdefault(e, None)
    return frames
