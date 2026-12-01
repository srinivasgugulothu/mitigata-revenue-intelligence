"""Shared SYNTHETIC fixtures only."""
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def rules():
    with open(ROOT / "config" / "business_rules.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


@pytest.fixture(scope="session")
def synth_db(tmp_path_factory):
    """Full synthetic dataset -> pipeline -> SQLite (session-scoped, deterministic)."""
    from core.pipeline.run import run_pipeline
    from core.pipeline.synthetic import generate

    d = tmp_path_factory.mktemp("synth")
    generate(d / "data", seed=42)
    db = d / "t.sqlite3"
    run_pipeline(d / "data", ROOT / "config" / "schema_mapping.yaml", ROOT / "config" / "business_rules.yaml",
                 db, "synthetic")
    return db


@pytest.fixture(scope="session")
def synth_data(synth_db):
    from core.pipeline.run import load_clean

    return load_clean(synth_db)
