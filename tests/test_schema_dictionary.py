"""Tests for semantic schema_dictionary: zero real PII, drift approval gate, synonym matching, and Top-K retrieval."""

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


def test_dictionary_contains_no_real_pii_or_phi() -> None:
    d = load_dictionary()
    raw = json.dumps(d).lower()
    for forbidden in ("marcus vance", "priya sharma", "sofia alverez", "david miller", "000-12-3456", "000-98-7654", "hiv", "hepatitis"):
        assert forbidden not in raw, f"Real PII/PHI '{forbidden}' must never be in schema_dictionary.json"


def test_schema_drift_flags_new_tables_and_columns_as_unapproved(tmp_path: Path) -> None:
    dict_file = tmp_path / "schema_dictionary.json"
    load_dictionary(dict_file)
    live = {
        "establishments": ["id", "site_code", "name", "new_secret_col"],
        "new_unreviewed_table": ["id", "secret_val"],
    }
    updated, drift = sync_dictionary_with_live_schema(live, path=dict_file)
    assert any("new_secret_col" in d for d in drift)
    assert any("new_unreviewed_table" in d for d in drift)
    assert updated["tables"]["establishments"]["columns"]["new_secret_col"]["approved"] is False
    assert updated["tables"]["new_unreviewed_table"]["approved"] is False

    # Top-K retrieval must hide unapproved tables and unapproved columns from the LLM
    ctx, selected = retrieve_relevant_context("Show me new_unreviewed_table and new_secret_col", live, dictionary=updated, top_k=4)
    assert "new_unreviewed_table" not in selected
    assert "new_secret_col" not in ctx


def test_top_k_retrieval_matches_synonyms_and_shrinks_prompt() -> None:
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
    ctx, selected = retrieve_relevant_context("How many lost days or DAFW happened in Austin?", live, top_k=3)
    assert "osha_incidents" in selected or "osha_300a_summaries" in selected
    assert "establishments" in selected
    assert len(selected) <= 4
    assert "days_away_from_work" in ctx or "total_days_away_cases" in ctx
