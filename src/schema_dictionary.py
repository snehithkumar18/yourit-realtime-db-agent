"""Semantic Database Dictionary: business meanings, synonyms, joins, safe fake samples, drift detection, and Top-K retrieval."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.config import BASE_DIR

_DEFAULT_DICT_PATH = BASE_DIR / "config" / "catalog.json"

_SEED_DICTIONARY: dict[str, Any] = {
    "version": 1,
    "tables": {
        "establishments": {
            "means": "Physical company plant and warehouse locations (one OSHA 300 log per site).",
            "joins": [],
            "columns": {
                "id": {"type": "uuid", "means": "Unique establishment UUID primary key.", "also_called": ["establishment id", "site id"]},
                "site_code": {"type": "text", "means": "Short site code such as PLT-AUSTIN or WH-DALLAS.", "also_called": ["plant code", "hub code"]},
                "name": {"type": "text", "means": "Full facility name such as Apex Manufacturing - Austin Plant or Apex Logistics - Dallas Hub.", "also_called": ["plant name", "site name", "facility", "location"]},
                "street_address": {"type": "text", "means": "Facility street address.", "also_called": ["address"]},
                "city": {"type": "text", "means": "City where the plant or hub is located (Austin or Dallas).", "also_called": ["town", "hub city"]},
                "state_province": {"type": "text", "means": "Two-letter state code (TX).", "also_called": ["state"]},
                "naics_code": {"type": "text", "means": "6-digit NAICS industry classification code.", "also_called": ["industry code"]},
            },
            "samples": [
                {"site_code": "PLT-DEMO1", "name": "Demo Plant - Sample North", "city": "Sample North", "state_province": "TX"},
                {"site_code": "WH-DEMO2", "name": "Demo Hub - Sample South", "city": "Sample South", "state_province": "TX"},
            ],
        },
        "departments": {
            "means": "Operating departments at each site with manager name and annual budget in USD.",
            "joins": ["establishment_id -> establishments.id"],
            "columns": {
                "id": {"type": "uuid", "means": "Unique department UUID.", "also_called": []},
                "establishment_id": {"type": "uuid", "means": "Foreign key to establishments.id.", "also_called": ["site id"]},
                "dept_code": {"type": "text", "means": "Short department code.", "also_called": ["department code"]},
                "dept_name": {"type": "text", "means": "Department name such as Austin Logistics or Dallas Shipping.", "also_called": ["department", "team"]},
                "manager_name": {"type": "text", "means": "Department manager name.", "also_called": ["manager", "lead"]},
                "budget_annual_usd": {"type": "numeric", "means": "Annual department budget / cost allocation in US dollars.", "also_called": ["budget", "annual budget", "cost", "spend", "allocation"]},
            },
            "samples": [
                {"dept_code": "DEMO-OPS", "dept_name": "Demo Operations", "budget_annual_usd": 100000.00},
                {"dept_code": "DEMO-ENG", "dept_name": "Demo Engineering", "budget_annual_usd": 250000.00},
            ],
        },
        "osha_incidents": {
            "means": "One row per workplace injury or illness (OSHA Form 300/301 log).",
            "joins": ["establishment_id -> establishments.id", "employee_id -> employees.id"],
            "columns": {
                "id": {"type": "uuid", "means": "Unique incident UUID.", "also_called": []},
                "establishment_id": {"type": "uuid", "means": "Site UUID where the incident occurred.", "also_called": ["site id"]},
                "employee_id": {"type": "uuid", "means": "Employee UUID (NULL for privacy concern cases).", "also_called": []},
                "case_number": {"type": "text", "means": "Human-readable OSHA case number such as 2026-001 or 2026-002.", "also_called": ["case", "incident number", "case id"]},
                "incident_date": {"type": "date", "means": "Date the workplace injury happened.", "also_called": ["date"]},
                "location_on_site": {"type": "text", "means": "Specific area inside the site such as Loading Bay 3.", "also_called": ["area", "bay"]},
                "is_privacy_case": {"type": "boolean", "means": "True if this is an OSHA 29 CFR 1904.29 privacy concern case.", "also_called": ["privacy case"]},
                "is_recordable": {"type": "boolean", "means": "True if OSHA recordable.", "also_called": ["recordable"]},
                "injury_classification": {"type": "text", "means": "Category: Injury, Skin Disorder, Respiratory Condition, Poisoning, Hearing Loss, Other Illness.", "also_called": ["classification", "injury type"]},
                "outcome": {"type": "text", "means": "Severity outcome: Death, Days Away, Job Transfer/Restriction, Other Recordable.", "also_called": ["severity", "result"]},
                "days_away_from_work": {"type": "integer", "means": "Number of days the injured worker could not come to work.", "also_called": ["lost days", "dafw", "days away"]},
                "days_on_job_transfer": {"type": "integer", "means": "Number of days on restricted or transferred duty.", "also_called": ["restricted days", "transfer days"]},
                "injury_description": {"type": "text", "means": "Narrative cause and description of the injury (PII-redacted before display).", "also_called": ["cause", "description", "details", "what happened"]},
                "object_or_substance": {"type": "text", "means": "Equipment or substance involved in the incident.", "also_called": ["cause object", "substance"]},
                "er_treatment": {"type": "boolean", "means": "Whether emergency room treatment was required.", "also_called": ["er", "emergency room"]},
                "hospitalized_overnight": {"type": "boolean", "means": "Whether the worker was hospitalized overnight.", "also_called": ["hospitalized"]},
                "status": {"type": "text", "means": "Investigation status: Open, Under Investigation, Closed.", "also_called": ["case status"]},
            },
            "samples": [
                {"case_number": "2026-998", "outcome": "Days Away", "days_away_from_work": 5, "injury_description": "Sample slip on wet floor.", "status": "Open"},
                {"case_number": "2026-999", "outcome": "Other Recordable", "days_away_from_work": 0, "injury_description": "Sample minor bruise.", "status": "Closed"},
            ],
        },
        "osha_300a_summaries": {
            "means": "Annual aggregated OSHA Form 300A metrics per establishment and calendar year.",
            "joins": ["establishment_id -> establishments.id"],
            "columns": {
                "id": {"type": "uuid", "means": "Unique summary UUID.", "also_called": []},
                "establishment_id": {"type": "uuid", "means": "Foreign key to establishments.id.", "also_called": ["site id"]},
                "calendar_year": {"type": "integer", "means": "4-digit calendar year such as 2026.", "also_called": ["year"]},
                "avg_num_employees": {"type": "integer", "means": "Average number of workers at the site for the year.", "also_called": ["headcount", "worker count"]},
                "total_hours_worked": {"type": "numeric", "means": "Total hours worked by all employees at the site in the year.", "also_called": ["hours worked", "total hours"]},
                "total_deaths": {"type": "integer", "means": "Total fatal cases.", "also_called": ["deaths", "fatalities"]},
                "total_days_away_cases": {"type": "integer", "means": "Total count of Days Away From Work cases in the year.", "also_called": ["days away cases", "dafw cases", "lost time cases"]},
                "total_transfer_cases": {"type": "integer", "means": "Total job transfer/restriction cases.", "also_called": ["transfer cases"]},
                "total_other_recordable": {"type": "integer", "means": "Total other recordable cases.", "also_called": ["other cases"]},
                "certified_by_name": {"type": "text", "means": "Certifying plant manager name.", "also_called": ["certified by"]},
                "certified_date": {"type": "date", "means": "Date summary was certified.", "also_called": []},
            },
            "samples": [
                {"calendar_year": 2025, "avg_num_employees": 90, "total_hours_worked": 180000.00, "total_days_away_cases": 0},
                {"calendar_year": 2026, "avg_num_employees": 100, "total_hours_worked": 200000.00, "total_days_away_cases": 1},
            ],
        },
        "corrective_actions": {
            "means": "Corrective and Preventive Actions (CAPAs) and safety fixes linked to OSHA incidents.",
            "joins": ["incident_id -> osha_incidents.id"],
            "columns": {
                "id": {"type": "uuid", "means": "Unique CAPA UUID.", "also_called": []},
                "incident_id": {"type": "uuid", "means": "Foreign key to osha_incidents.id.", "also_called": []},
                "action_title": {"type": "text", "means": "Short title of the corrective action.", "also_called": ["capa", "action", "task"]},
                "description": {"type": "text", "means": "Detailed description of the safety fix.", "also_called": ["details"]},
                "due_date": {"type": "date", "means": "Target due date.", "also_called": ["deadline"]},
                "completed_date": {"type": "date", "means": "Actual completion date (NULL if not completed).", "also_called": []},
                "priority": {"type": "text", "means": "Priority level: Low, Medium, High, Critical.", "also_called": ["severity", "urgency"]},
                "status": {"type": "text", "means": "CAPA status: Pending, In Progress, Completed, Overdue.", "also_called": ["state"]},
            },
            "samples": [
                {"action_title": "Sample safety guard fix", "priority": "High", "status": "Pending"},
                {"action_title": "Sample floor tape", "priority": "Medium", "status": "Completed"},
            ],
        },
        "chemical_inventory": {
            "means": "Hazardous chemicals stored at each site with quantities and NFPA safety ratings.",
            "joins": ["establishment_id -> establishments.id"],
            "columns": {
                "id": {"type": "uuid", "means": "Unique chemical record UUID.", "also_called": []},
                "establishment_id": {"type": "uuid", "means": "Foreign key to establishments.id.", "also_called": []},
                "chemical_name": {"type": "text", "means": "Name of the chemical substance.", "also_called": ["chemical", "substance"]},
                "cas_number": {"type": "text", "means": "CAS registry number.", "also_called": ["cas"]},
                "storage_location": {"type": "text", "means": "Where the chemical is stored on site.", "also_called": ["storage"]},
                "quantity_gallons": {"type": "numeric", "means": "Stored volume in gallons.", "also_called": ["quantity", "gallons", "volume"]},
                "hazard_class": {"type": "text", "means": "Hazard classification (e.g., Flammable, Corrosive).", "also_called": ["hazard"]},
                "nfpa_health_rating": {"type": "integer", "means": "NFPA health rating (0-4).", "also_called": ["health rating"]},
                "nfpa_flammability_rating": {"type": "integer", "means": "NFPA flammability rating (0-4).", "also_called": ["flammability"]},
                "sds_last_reviewed": {"type": "date", "means": "Last Safety Data Sheet review date.", "also_called": ["sds date"]},
            },
            "samples": [
                {"chemical_name": "Sample Solvent", "quantity_gallons": 50.0, "hazard_class": "Flammable"},
                {"chemical_name": "Sample Cleaner", "quantity_gallons": 20.0, "hazard_class": "Corrosive"},
            ],
        },
        "site_inspections": {
            "means": "Periodic safety inspections at each site with audit scores and violation counts.",
            "joins": ["establishment_id -> establishments.id"],
            "columns": {
                "id": {"type": "uuid", "means": "Unique inspection UUID.", "also_called": []},
                "establishment_id": {"type": "uuid", "means": "Foreign key to establishments.id.", "also_called": []},
                "inspection_code": {"type": "text", "means": "Inspection identifier code.", "also_called": ["inspection id"]},
                "inspection_date": {"type": "date", "means": "Date of inspection.", "also_called": ["date"]},
                "inspector_name": {"type": "text", "means": "Name of the safety inspector.", "also_called": ["inspector"]},
                "inspection_type": {"type": "text", "means": "Type of inspection.", "also_called": ["type"]},
                "area_inspected": {"type": "text", "means": "Facility area inspected.", "also_called": ["area"]},
                "score_percent": {"type": "integer", "means": "Audit score percentage (0-100).", "also_called": ["score"]},
                "violations_found": {"type": "integer", "means": "Count of safety violations found.", "also_called": ["violations"]},
                "summary_notes": {"type": "text", "means": "Inspection summary notes.", "also_called": ["notes"]},
            },
            "samples": [
                {"inspection_code": "INSP-DEMO-1", "score_percent": 94, "violations_found": 1},
                {"inspection_code": "INSP-DEMO-2", "score_percent": 98, "violations_found": 0},
            ],
        },
        "safety_training_records": {
            "means": "Worker safety training course completions and certificate expiry dates.",
            "joins": ["employee_id -> employees.id"],
            "columns": {
                "id": {"type": "uuid", "means": "Unique training record UUID.", "also_called": []},
                "course_code": {"type": "text", "means": "Training course code.", "also_called": ["course id"]},
                "course_name": {"type": "text", "means": "Safety course name.", "also_called": ["course", "training"]},
                "completion_date": {"type": "date", "means": "Date course was completed.", "also_called": []},
                "expiry_date": {"type": "date", "means": "Certificate expiration date.", "also_called": ["expires"]},
                "status": {"type": "text", "means": "Training status (e.g., Valid, Expired).", "also_called": []},
                "certificate_id": {"type": "text", "means": "Certificate identifier.", "also_called": ["certificate"]},
            },
            "samples": [
                {"course_code": "SAFE-101", "course_name": "Sample Forklift Safety", "status": "Valid"},
                {"course_code": "SAFE-102", "course_name": "Sample Hazard Comm", "status": "Valid"},
            ],
        },
        "employees": {
            "means": "HR employee directory (HR Admin only; SSNs are masked as ***-**-XXXX).",
            "joins": ["establishment_id -> establishments.id"],
            "columns": {
                "id": {"type": "uuid", "means": "Unique employee UUID.", "also_called": []},
                "establishment_id": {"type": "uuid", "means": "Foreign key to establishments.id.", "also_called": []},
                "employee_code": {"type": "text", "means": "Employee ID code such as EMP-101 or EMP-102.", "also_called": ["emp code", "employee id code"]},
                "full_name": {"type": "text", "means": "Employee full name.", "also_called": ["name", "worker"]},
                "job_title": {"type": "text", "means": "Employee job role.", "also_called": ["role", "title", "designation"]},
                "department": {"type": "text", "means": "Department name.", "also_called": ["dept"]},
                "hire_date": {"type": "date", "means": "Date hired.", "also_called": []},
                "ssn_encrypted_or_raw": {"type": "text", "means": "Social Security Number (always masked as ***-**-XXXX).", "also_called": ["ssn"]},
            },
            "samples": [
                {"employee_code": "EMP-000", "full_name": "Sample Worker A", "job_title": "Technician", "ssn_encrypted_or_raw": "***-**-0000"},
                {"employee_code": "EMP-001", "full_name": "Sample Worker B", "job_title": "Operator", "ssn_encrypted_or_raw": "***-**-0001"},
            ],
        },
        "privacy_case_registry": {
            "means": "Confidential OSHA 29 CFR 1904.29 privacy case registry (HR Admin only).",
            "joins": ["incident_id -> osha_incidents.id", "employee_id -> employees.id"],
            "columns": {
                "id": {"type": "uuid", "means": "Unique privacy registry UUID.", "also_called": []},
                "incident_id": {"type": "uuid", "means": "UUID FK to osha_incidents.id (never compare to case string).", "also_called": []},
                "employee_id": {"type": "uuid", "means": "UUID FK to employees.id.", "also_called": []},
                "confidential_case_number": {"type": "text", "means": "String privacy case number such as 2026-PRIV-01.", "also_called": ["case number", "privacy case"]},
                "privacy_reason": {"type": "text", "means": "OSHA privacy classification reason.", "also_called": ["reason"]},
                "confidential_medical_notes": {"type": "text", "means": "Confidential medical notes.", "also_called": ["medical notes"]},
                "logged_by": {"type": "text", "means": "HR officer who logged the record.", "also_called": []},
            },
            "samples": [
                {"confidential_case_number": "2026-PRIV-98", "privacy_reason": "Sample Privacy Reason A"},
                {"confidential_case_number": "2026-PRIV-99", "privacy_reason": "Sample Privacy Reason B"},
            ],
        },
        "v_osha_300_public": {
            "means": "Pre-joined public-safe OSHA 300 incident view with establishment_name, site_code, and sanitized_description.",
            "joins": [],
            "columns": {
                "site_code": {"type": "text", "means": "Site code (PLT-AUSTIN or WH-DALLAS).", "also_called": []},
                "establishment_name": {"type": "text", "means": "Full site name.", "also_called": ["site", "plant"]},
                "case_number": {"type": "text", "means": "Case number (2026-001, etc.).", "also_called": ["case"]},
                "sanitized_description": {"type": "text", "means": "Sanitized injury narrative.", "also_called": ["description", "cause"]},
            },
            "samples": [
                {"site_code": "PLT-DEMO", "case_number": "2026-999", "sanitized_description": "Sample sanitized note"},
            ],
        },
        "v_corrective_actions_public": {
            "means": "Pre-joined public-safe CAPA view with case_number, site_code, action_title, priority, and status.",
            "joins": [],
            "columns": {
                "case_number": {"type": "text", "means": "Related incident case number.", "also_called": []},
                "site_code": {"type": "text", "means": "Site code (PLT-AUSTIN or WH-DALLAS).", "also_called": []},
                "action_title": {"type": "text", "means": "CAPA title.", "also_called": ["capa", "action"]},
                "priority": {"type": "text", "means": "Low, Medium, High, Critical.", "also_called": []},
                "status": {"type": "text", "means": "Pending, In Progress, Completed, Overdue.", "also_called": []},
            },
            "samples": [
                {"site_code": "PLT-DEMO", "action_title": "Sample CAPA", "priority": "High", "status": "Pending"},
            ],
        },
        "v_employees_hr_masked": {
            "means": "Pre-masked HR employee view with masked_ssn (***-**-XXXX).",
            "joins": ["establishment_id -> establishments.id"],
            "columns": {
                "employee_code": {"type": "text", "means": "Employee code (EMP-101, etc.).", "also_called": []},
                "full_name": {"type": "text", "means": "Employee full name.", "also_called": ["name"]},
                "masked_ssn": {"type": "text", "means": "Pre-masked SSN (***-**-XXXX).", "also_called": ["ssn"]},
            },
            "samples": [
                {"employee_code": "EMP-000", "full_name": "Sample Worker", "masked_ssn": "***-**-0000"},
            ],
        },
    },
    "sql_examples": [
        {
            "q": "How many days away cases happened at the Austin plant in 2026?",
            "sql": "SELECT SUM(s.total_days_away_cases) AS total_days_away_cases FROM osha_300a_summaries s JOIN establishments e ON s.establishment_id = e.id WHERE e.name ILIKE '%Austin%' AND s.calendar_year = 2026",
        },
        {
            "q": "Compare total hours worked across both sites in 2026.",
            "sql": "SELECT e.name AS site_name, SUM(s.total_hours_worked) AS total_hours_worked FROM osha_300a_summaries s JOIN establishments e ON s.establishment_id = e.id WHERE s.calendar_year = 2026 GROUP BY e.name",
        },
        {
            "q": "List all open or pending corrective actions and their priority.",
            "sql": "SELECT action_title, priority, status FROM corrective_actions WHERE LOWER(status) <> 'completed'",
        },
        {
            "q": "What is the privacy reason for case 2026-PRIV-01?",
            "sql": "SELECT privacy_reason FROM privacy_case_registry WHERE confidential_case_number = '2026-PRIV-01'",
        },
    ],
}


def load_dictionary(path: Path | None = None) -> dict[str, Any]:
    target = path or _DEFAULT_DICT_PATH
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(_SEED_DICTIONARY, indent=2), encoding="utf-8")
        return json.loads(json.dumps(_SEED_DICTIONARY))
    return json.loads(target.read_text(encoding="utf-8"))


def sync_dictionary_with_live_schema(
    live_schema: dict[str, list[str]],
    col_types: dict[tuple[str, str], str] | None = None,
    fks: list[tuple[str, str, str, str]] | None = None,
    table_oids: dict[str, int] | None = None,
    col_attnums: dict[tuple[str, str], int] | None = None,
    path: Path | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """
    Compare live DB schema against catalog.json.
    - Tracks renames via PostgreSQL `table_oid` (pg_class.oid) and `attnum` (pg_attribute.attnum),
      keeping the old name in `also_called` and preserving hand-written `means`.
    - New or renamed tables/columns are added with `approved: false` and `review_status: "draft"`.
    - Deleted columns/tables are flagged as `removed: true` while preserving aliases.
    Returns (dictionary, drift_notes).
    """
    target = path or _DEFAULT_DICT_PATH
    data = load_dictionary(target)
    tables = data.setdefault("tables", {})
    drift: list[str] = []
    changed = False

    # Map existing table_oid -> table_name for rename detection
    oid_to_tbl: dict[int, str] = {}
    for etbl, emeta in tables.items():
        if isinstance(emeta.get("table_oid"), int):
            oid_to_tbl[emeta["table_oid"]] = etbl

    live_tbl_set = {t.lower() for t in live_schema}

    for tbl, cols in live_schema.items():
        tlow = tbl.lower()
        live_oid = (table_oids or {}).get(tlow)
        if tlow not in tables and live_oid and live_oid in oid_to_tbl:
            old_tbl = oid_to_tbl[live_oid]
            if old_tbl in tables and old_tbl not in live_tbl_set:
                moved = tables.pop(old_tbl)
                moved["approved"] = False
                moved["review_status"] = "draft"
                moved_aliases = list(moved.get("also_called") or [])
                if old_tbl not in moved_aliases:
                    moved_aliases.append(old_tbl)
                moved["also_called"] = moved_aliases
                tables[tlow] = moved
                drift.append(f"Table renamed '{old_tbl}' -> '{tbl}' (oid={live_oid}, pending_approval)")
                changed = True

        if tlow not in tables:
            tables[tlow] = {
                "means": f"Draft description for '{tbl}' (pending admin review).",
                "review_status": "draft",
                "approved": False,
                "table_oid": live_oid,
                "joins": [],
                "columns": {
                    c.lower(): {
                        "type": (col_types or {}).get((tlow, c.lower()), "text"),
                        "means": c.replace("_", " "),
                        "also_called": [],
                        "attnum": (col_attnums or {}).get((tlow, c.lower())),
                        "review_status": "draft",
                        "approved": False,
                    }
                    for c in cols
                },
                "samples": [],
            }
            drift.append(f"New table '{tbl}' detected (pending_approval)")
            changed = True
            continue

        tentry = tables[tlow]
        if live_oid is not None and tentry.get("table_oid") != live_oid:
            tentry["table_oid"] = live_oid
            changed = True
        tcols = tentry.setdefault("columns", {})
        live_set = {c.lower() for c in cols}

        # Map attnum -> old column name for column rename detection
        att_to_col: dict[int, str] = {}
        for ec, ecmeta in tcols.items():
            if isinstance(ecmeta.get("attnum"), int):
                att_to_col[ecmeta["attnum"]] = ec

        for c in cols:
            clow = c.lower()
            live_att = (col_attnums or {}).get((tlow, clow))
            if clow not in tcols and live_att and live_att in att_to_col:
                old_col = att_to_col[live_att]
                if old_col in tcols and old_col not in live_set:
                    moved_col = tcols.pop(old_col)
                    moved_aliases = list(moved_col.get("also_called") or [])
                    if old_col not in moved_aliases:
                        moved_aliases.append(old_col)
                    moved_col["also_called"] = moved_aliases
                    moved_col["approved"] = False
                    moved_col["review_status"] = "draft"
                    moved_col.pop("removed", None)
                    tcols[clow] = moved_col
                    drift.append(f"Column renamed '{tbl}.{old_col}' -> '{tbl}.{c}' (attnum={live_att}, pending_approval)")
                    changed = True

            if clow not in tcols:
                tcols[clow] = {
                    "type": (col_types or {}).get((tlow, clow), "text"),
                    "means": clow.replace("_", " "),
                    "also_called": [],
                    "attnum": live_att,
                    "review_status": "draft",
                    "approved": False,
                }
                drift.append(f"New column '{tbl}.{c}' detected (pending_approval)")
                changed = True
            else:
                if live_att is not None and tcols[clow].get("attnum") != live_att:
                    tcols[clow]["attnum"] = live_att
                    changed = True
                if col_types and (tlow, clow) in col_types:
                    new_t = col_types[(tlow, clow)]
                    if tcols[clow].get("type") != new_t:
                        tcols[clow]["type"] = new_t
                        changed = True

        for existing_c in list(tcols.keys()):
            if existing_c.lower() not in live_set and not tcols[existing_c].get("removed"):
                tcols[existing_c]["removed"] = True
                drift.append(f"Column '{tbl}.{existing_c}' no longer in live schema")
                changed = True

        if fks:
            fk_strs = [f"{sc} -> {tt}.{tc}" for st, sc, tt, tc in fks if st.lower() == tlow]
            if fk_strs:
                existing_j = set(tentry.get("joins") or [])
                for fs in fk_strs:
                    if fs not in existing_j:
                        tentry.setdefault("joins", []).append(fs)
                        changed = True

    for existing_t in list(tables.keys()):
        if existing_t.lower() not in live_tbl_set and not tables[existing_t].get("removed"):
            tables[existing_t]["removed"] = True
            drift.append(f"Table '{existing_t}' no longer in live schema")
            changed = True

    if changed:
        target.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data, drift


def retrieve_relevant_context(
    question: str,
    live_schema: dict[str, list[str]],
    dictionary: dict[str, Any] | None = None,
    enum_hints: dict[tuple[str, str], list[str]] | None = None,
    top_k: int = 3,
) -> tuple[str, list[str]]:
    """
    Vanna-style Top-K table retrieval: pick only the most relevant role-approved tables
    plus their FK join tables, and format them as compact JSON.
    """
    d = dictionary or load_dictionary()
    tables_meta = d.get("tables", {})
    q_tokens = set(re.findall(r"[a-z0-9_]+", question.lower()))

    scored: list[tuple[int, str]] = []
    for tbl, cols in live_schema.items():
        tlow = tbl.lower()
        tmeta = tables_meta.get(tlow, {})
        if tmeta.get("approved") is False:
            continue
        score = 0
        if tlow in q_tokens or any(part in q_tokens for part in tlow.split("_")):
            score += 6
        means_toks = set(re.findall(r"[a-z0-9_]+", str(tmeta.get("means", "")).lower()))
        score += 2 * len(q_tokens & means_toks)

        tcols = tmeta.get("columns", {})
        for c in cols:
            clow = c.lower()
            cmeta = tcols.get(clow, {})
            if cmeta.get("approved") is False:
                continue
            if clow in q_tokens or any(part in q_tokens for part in clow.split("_") if len(part) > 2):
                score += 4
            for alias in cmeta.get("also_called", []):
                alias_low = str(alias).lower()
                if alias_low in question.lower() or (set(re.findall(r"[a-z0-9_]+", alias_low)) & q_tokens):
                    score += 5
            c_means = set(re.findall(r"[a-z0-9_]+", str(cmeta.get("means", "")).lower()))
            score += len(q_tokens & c_means)
        scored.append((score, tbl))

    scored.sort(key=lambda x: x[0], reverse=True)
    selected: list[str] = [t for _, t in scored[:top_k]]

    # Automatically include FK join neighbor tables that are role-approved
    live_by_low = {t.lower(): t for t in live_schema}
    for tbl in list(selected):
        tmeta = tables_meta.get(tbl.lower(), {})
        for j in tmeta.get("joins") or []:
            m = re.search(r"->\s*([a-zA-Z0-9_]+)\.", str(j))
            if m:
                target_low = m.group(1).lower()
                if target_low in live_by_low:
                    real_t = live_by_low[target_low]
                    if tables_meta.get(target_low, {}).get("approved") is not False and real_t not in selected:
                        selected.append(real_t)

    compact_tables: dict[str, Any] = {}
    for tbl in selected:
        tlow = tbl.lower()
        tmeta = tables_meta.get(tlow, {})
        tcols = tmeta.get("columns", {})
        approved_cols = [c for c in live_schema[tbl] if tcols.get(c.lower(), {}).get("approved") is not False]
        cols_obj: dict[str, Any] = {}
        for c in approved_cols:
            cmeta = tcols.get(c.lower(), {})
            c_entry: dict[str, Any] = {"type": cmeta.get("type", "text")}
            if cmeta.get("also_called"):
                c_entry["aka"] = cmeta["also_called"][:3]
            vals = (enum_hints or {}).get((tlow, c.lower()))
            if vals:
                c_entry["values"] = vals
            cols_obj[c] = c_entry
        t_obj: dict[str, Any] = {"means": tmeta.get("means", ""), "columns": cols_obj}
        if tmeta.get("joins"):
            t_obj["joins"] = tmeta["joins"]
        if tmeta.get("samples"):
            t_obj["samples"] = tmeta["samples"][:2]
        compact_tables[tbl] = t_obj

    ex_list = []
    for ex in d.get("sql_examples", []):
        ex_toks = set(re.findall(r"[a-z0-9_]+", ex["q"].lower()))
        if len(q_tokens & ex_toks) >= 2:
            ex_list.append(ex)
        if len(ex_list) >= 2:
            break

    payload: dict[str, Any] = {"tables": compact_tables}
    if ex_list:
        payload["examples"] = ex_list
    return json.dumps(payload, separators=(",", ":")), selected
