"""Tasks 2 & 3 tests: Approved-column allowlist & validated external policy config."""

from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db_adapter import SQLiteAdapter
from src.governance import TENANT_POLICIES, load_policy_config
from src.sql_guard import validate_and_rewrite_sql


def test_unapproved_columns_health_status_and_mobile_no_stay_hidden(tmp_path: Path) -> None:
    dbp = tmp_path / "extra_cols.db"
    conn = sqlite3.connect(dbp)
    conn.executescript(
        """
        CREATE TABLE patients (
            patient_id INTEGER PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            city TEXT NOT NULL,
            registered_date TEXT NOT NULL,
            health_status TEXT NOT NULL,
            mobile_no TEXT NOT NULL
        );
        """
    )
    conn.close()

    adapter = SQLiteAdapter(str(dbp), timeout_s=5.0, max_rows=50)
    scoped = asyncio.run(adapter.introspect("hospital_alpha"))
    assert "patients" in scoped
    assert "health_status" not in scoped["patients"]
    assert "mobile_no" not in scoped["patients"]

    policy = TENANT_POLICIES["hospital_alpha"]
    for hidden in ("health_status", "mobile_no"):
        ok, _, err = validate_and_rewrite_sql(f"SELECT {hidden} FROM patients", policy, scoped)
        assert not ok and "Access Denied" in err


def test_invalid_policy_config_refuses_to_load(tmp_path: Path) -> None:
    bad_cfg = tmp_path / "bad_policies.json"
    bad_cfg.write_text('{"tenants": {"t1": {"display_name": "X", "description": "Y", "allowed_tables": ["a"], "forced_filters": {}}}}')
    with pytest.raises(RuntimeError, match="Invalid policy config"):
        load_policy_config(bad_cfg)

    with pytest.raises(RuntimeError, match="not found"):
        load_policy_config(tmp_path / "missing.json")
