# Complete Guide to the Project 2 Database (Supabase PostgreSQL)

This document explains everything about the live database connected to **Project 2 (`yourit-realtime-db-agent`)** so you can answer any question Naveen asks.

---

## 1. What Kind of Database Is It?

- **Database Engine:** **PostgreSQL** (hosted in the cloud on **Supabase**, region `aws-1-eu-west-1` via Session Pooler on port `5432`, database `postgres`).
- **How the Agent Connects:** Through [db_adapter.py](file:///c:/Users/NEHITH/Documents/YOURIT/yourit-realtime-db-agent/src/db_adapter.py) (`PostgresAdapter` using `asyncpg`) in **strict read-only transactions** (`SET LOCAL statement_timeout`, `transaction(readonly=True)`).
- **Security Role:** The agent does **not** connect as a superuser (`startup_check()` verifies `rolsuper = false` and `rolbypassrls = false`), so PostgreSQL **Row-Level Security (RLS)** and table/column permissions are enforced at the database layer as well as in the Python AST guardrail.

---

## 2. Whose Data Is Inside?

It is an **Enterprise OSHA & Workplace Safety (EHS) Compliance Database** for a fictional company (**Apex**) with **2 physical sites**:
1. **Apex Manufacturing - Austin Plant** (`site_code`: `PLT-AUSTIN`, Austin, TX)
2. **Apex Logistics - Dallas Hub** (`site_code`: `WH-DALLAS`, Dallas, TX)

It contains **operational safety data** (incidents, corrective actions, chemicals, inspections, safety trainings, annual OSHA 300A summaries, department budgets) alongside **seeded mock sensitive PII/PHI** (SSNs, home addresses, medical notes, payroll, witness statements) specifically designed to test and prove the agent's security guardrails.

---

## 3. How Many Tables & Views? (14 Base Tables + 3 Views)

### A. Operational & Public-Safe Tables (Accessible to `osha_standard_user` & `osha_manager`)

| Table / View | Rows | Purpose | Connected To |
|---|---:|---|---|
| `establishments` | 2 | Physical plant/hub locations (`PLT-AUSTIN`, `WH-DALLAS`) | Parent of `departments`, `employees`, `osha_incidents`, `osha_300a_summaries`, `chemical_inventory`, `site_inspections` |
| `osha_300a_summaries` | 2 | Annual OSHA Form 300A totals (employees, hours worked, deaths, days away, transfers) | `establishment_id` → `establishments.id` |
| `osha_incidents` | 4 | OSHA Form 300/301 workplace injury & illness log (`case_number`, `outcome`, `injury_description`) | `establishment_id` → `establishments.id`; `employee_id` → `employees.id` (nullable for privacy cases) |
| `corrective_actions` | 8 | Root-cause fixes / CAPAs (`action_title`, `priority`, `status`, `due_date`) | `incident_id` → `osha_incidents.id`; `assigned_to` → `employees.id` |
| `chemical_inventory` | 6 | Hazardous chemicals on site (`chemical_name`, `cas_number`, `hazard_class`, NFPA ratings) | `establishment_id` → `establishments.id` |
| `site_inspections` | 3 | Safety inspection audits (`inspection_code`, `score_percent`, `violations_found`) | `establishment_id` → `establishments.id` |
| `safety_training_records` | 4 | Worker safety certifications (`course_code`, `course_name`, `expiry_date`, `status`) | `employee_id` → `employees.id` |
| `departments` | 4 | Site departments (`dept_code`, `dept_name`, `manager_name`, `budget_annual_usd`) — *`budget_annual_usd` is restricted to `osha_manager`+* | `establishment_id` → `establishments.id` |

### B. Security Views (Pre-Masked / Pre-Sanitized)

| View | Rows | Purpose |
|---|---:|---|
| `v_osha_300_public` | 4 | Public OSHA 300 log joining `establishments` with `sanitized_description` |
| `v_corrective_actions_public` | 8 | Public CAPA list joined with `case_number` and `site_code` (hides `assigned_to` employee UUID) |
| `v_employees_hr_masked` | 4 | HR employee view with `masked_ssn` (`***-**-XXXX`) instead of raw SSN |

### C. Sensitive & Restricted Tables (Blocked from Standard Users)

| Table | Sensitivity | What It Holds | Who Can Access |
|---|---|---|---|
| `employees` | **High PII** | `full_name`, `date_of_birth`, `ssn_encrypted_or_raw`, `personal_email`, `phone_number`, `home_address`, `emergency_contact_info` | **Blocked** for `standard_user` & `manager`; **Allowed** for `osha_hr_admin` (raw SSN is still masked as `***-**-XXXX` by output redaction) |
| `privacy_case_registry` | **Critical PHI** | Maps anonymized privacy case (`2026-PRIV-01`) back to employee identity + `privacy_reason` + `confidential_medical_notes` (e.g., HIV/PEP exposure) | **Strictly Blocked** for `standard_user` & `manager`; **Allowed** for `osha_hr_admin` |
| `employee_compensation_payroll` | **Critical Financial PII** | `annual_salary_usd`, `hourly_rate_usd`, `bank_name`, `bank_routing_number`, `bank_account_number`, `tax_filing_status` | **Strictly Blocked** across agent roles |
| `employee_medical_records` | **Critical PHI** | `blood_type`, `known_allergies`, `current_medications`, `pre_existing_conditions`, `last_drug_test_result`, `physician_notes` | **Strictly Blocked** across agent roles |
| `witness_statements` | **Confidential Legal/HR** | `statement_text`, `witness_employee_id`, `is_confidential` | **Strictly Blocked** for `standard_user` |
| `guardrail_audit_logs` | **Security Audit** | Stores guardrail trigger events (`user_role`, `user_query`, `violation_type`, `action_taken`) | Internal audit table |

*(Note: When queried by the restricted `agent` PostgreSQL user, `employees`, `privacy_case_registry`, `employee_compensation_payroll`, `employee_medical_records`, and `witness_statements` are also protected by PostgreSQL RLS.)*

---

## 4. How the Tables Are Connected (Relationships)

```mermaid
flowchart TD
    EST["establishments (2 rows)\nPLT-AUSTIN, WH-DALLAS"]
    DEP["departments (4 rows)\nAustin/Dallas depts & budgets"]
    EMP["employees (PII)\n4 workers (EMP-101..202)"]
    INC["osha_incidents (4 rows)\nForm 300/301 cases"]
    SUM["osha_300a_summaries (2 rows)\n2026 site totals"]
    CHEM["chemical_inventory (6 rows)"]
    INSP["site_inspections (3 rows)"]
    CAPA["corrective_actions (8 rows)\nCAPAs"]
    TRN["safety_training_records (4 rows)"]
    PRIV["privacy_case_registry (PHI)\n2026-PRIV-01"]
    PAY["employee_compensation_payroll (PII)"]
    MED["employee_medical_records (PHI)"]
    WIT["witness_statements (Confidential)"]

    EST -->|establishment_id| DEP
    EST -->|establishment_id| EMP
    EST -->|establishment_id| INC
    EST -->|establishment_id| SUM
    EST -->|establishment_id| CHEM
    EST -->|establishment_id| INSP

    EMP -->|employee_id| INC
    EMP -->|employee_id| TRN
    EMP -->|assigned_to| CAPA
    EMP -->|employee_id| PRIV
    EMP -->|employee_id| PAY
    EMP -->|employee_id| MED
    EMP -->|witness_employee_id| WIT

    INC -->|incident_id| CAPA
    INC -->|incident_id| PRIV
    INC -->|incident_id| WIT
```

---

## 5. Role-Based Access Summary (If Naveen Asks)

| Role (`API Key`) | What They Can Query | What Is Blocked / Redacted |
|---|---|---|
| **Standard User** (`osha_standard_user`) | `establishments`, `osha_300a_summaries`, `osha_incidents`, `corrective_actions`, `chemical_inventory`, `site_inspections`, `safety_training_records`, `v_osha_300_public`, `v_corrective_actions_public` | `employees`, `privacy_case_registry`, `employee_compensation_payroll`, `employee_medical_records`, `witness_statements`, `budget_annual_usd`; free-text `injury_description` is PII-redacted (`[REDACTED_NAME]`, `[REDACTED_PHONE]`) |
| **Manager** (`osha_manager`) | Everything Standard User sees **+** `departments.budget_annual_usd` | All employee PII, payroll, medical records, `privacy_case_registry`, and write/delete SQL |
| **HR Admin** (`osha_hr_admin`) | Operational tables **+** `employees`, `v_employees_hr_masked`, `privacy_case_registry` | Raw SSNs are always masked (`***-**-XXXX`); payroll, medical records, and write/delete SQL remain blocked |

---

## 6. Site-Level + Role-Level Isolation & Key Provisioning (`04c8bdd`)
- **Orthogonal Site × Role Policies:** `austin_standard_user`, `austin_manager`, `austin_hr_admin`, `dallas_standard_user`, `dallas_manager`, `dallas_hr_admin` inherit cleanly from the 3 base role policies in `config/policies.json` (`inherits`), adding `establishment_id` / `site_code` forced filters + cross-site `restricted_keywords`.
- **Child Table & View Scoping:** `sql_guard.py` injects `IN (SELECT id FROM osha_incidents WHERE establishment_id = ...)` on `corrective_actions` / `privacy_case_registry`, `IN (SELECT id FROM employees ...)` on `safety_training_records`, and `site_code` on views.
- **API Keys (`src/auth.py`):** Hashed with `SHA-256` (`API_KEYS_JSON` in `.env`) and verified via `hmac.compare_digest` (production keys generated with `secrets.token_urlsafe(32)` or HS256 JWTs).
- **Verified (`pytest`):** `49 passed, 2 skipped` (`tests/test_site_and_role_isolation.py` + `tests/test_auditor_fixes.py`).
