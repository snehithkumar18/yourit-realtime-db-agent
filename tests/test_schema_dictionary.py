"""Tests for catalog.json, OID/attnum rename tracking, drift approval gate, compact JSON, and FK join selection."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.schema_dictionary import (  # noqa: E402
    load_dictionary,
    retrieve_relevant_context,
    sync_dictionary_with_live_schema,
)


def test_catalog_has_fake_samples_and_no_real_pii() -> None:
    d = load_dictionary()
    raw = json.dumps(d).lower()
    for forbidden in ("marcus vance", "priya sharma", "sofia alverez", "david miller", "000-12-3456", "000-98-7654", "hiv", "hepatitis"):
        assert forbidden not in raw, f"Real PII/PHI '{forbidden}' must never be in catalog.json"
    for tbl, tmeta in d["tables"].items():
        if not tbl.startswith("v_") and tmeta.get("approved") is not False:
            assert len(tmeta.get("samples", [])) >= 2, f"Expected 2-3 fake samples for {tbl}"


def test_schema_drift_and_oid_attnum_rename_tracking(tmp_path: Path) -> None:
    cat_file = tmp_path / "catalog.json"
    d = load_dictionary(cat_file)
    # Seed initial OID / attnum and a 'cost' column
    d["tables"]["departments"]["table_oid"] = 1001
    d["tables"]["departments"]["columns"]["cost"] = {
        "type": "numeric",
        "means": "Department annual cost in USD.",
        "also_called": ["total cost"],
        "attnum": 7,
        "approved": True,
    }
    cat_file.write_text(json.dumps(d, indent=2), encoding="utf-8")

    # Simulate: rename table departments -> cost_centers (same oid=1001), rename cost -> invoice (same attnum=7),
    # add column new_secret_col, drop manager_name
    live = {
        "establishments": ["id", "site_code", "name"],
        "cost_centers": ["id", "establishment_id", "dept_code", "dept_name", "invoice", "new_secret_col"],
    }
    oids = {"establishments": 1000, "cost_centers": 1001}
    attnums = {
        ("cost_centers", "invoice"): 7,
        ("cost_centers", "new_secret_col"): 8,
    }
    updated, drift = sync_dictionary_with_live_schema(
        live, table_oids=oids, col_attnums=attnums, path=cat_file
    )

    assert any("Table renamed 'departments' -> 'cost_centers'" in note for note in drift)
    assert any("Column renamed 'cost_centers.cost' -> 'cost_centers.invoice'" in note for note in drift)
    assert any("new_secret_col" in note for note in drift)
    assert any("manager_name" in note for note in drift)

    cc = updated["tables"]["cost_centers"]
    assert "departments" in cc["also_called"]
    assert cc["approved"] is False
    assert cc["review_status"] == "draft"
    assert "cost" in cc["columns"]["invoice"]["also_called"]
    assert cc["columns"]["invoice"]["means"] == "Department annual cost in USD."
    assert cc["columns"]["invoice"]["approved"] is False
    assert cc["columns"]["new_secret_col"]["approved"] is False
    assert cc["columns"]["manager_name"]["removed"] is True


def test_top_k_returns_compact_json_and_includes_fk_join_tables() -> None:
    live = {
        "establishments": ["id", "site_code", "name", "city"],
        "osha_incidents": ["id", "establishment_id", "case_number", "days_away_from_work", "injury_description"],
        "osha_300a_summaries": ["id", "establishment_id", "calendar_year", "total_days_away_cases", "total_hours_worked"],
        "chemical_inventory": ["id", "establishment_id", "chemical_name", "quantity_gallons"],
        "site_inspections": ["id", "establishment_id", "inspection_code", "score_percent"],
        "departments": ["id", "establishment_id", "dept_name", "budget_annual_usd"],
        "corrective_actions": ["id", "incident_id", "action_title", "priority", "status"],
        "safety_training_records": ["id", "course_code", "course_name", "status"],
    }
    ctx_json, selected = retrieve_relevant_context("How many lost days or DAFW happened?", live, top_k=2)
    parsed = json.loads(ctx_json)
    assert "tables" in parsed
    assert "osha_incidents" in selected or "osha_300a_summaries" in selected
    # Dynamic FK join inclusion must bring in establishments automatically
    assert "establishments" in selected
    assert "establishments" in parsed["tables"]
