# Database Schema, Tenant Scope, and PII/PHI Policy Matrix

## 1. Tables & Columns (`src/db_setup.py`)

| Table | Columns | Tenant Key | Contains PII / PHI? |
|---|---|---|---|
| `hotels` | `hotel_id`, `tenant_id`, `hotel_name`, `city`, `rooms_total`, `rooms_available`, `nightly_rate_inr` | `tenant_id`, `city` | No |
| `hotel_bookings` | `booking_id`, `tenant_id`, `hotel_id`, `city`, `guest_name`, `check_in_date`, `nights`, `status` | `tenant_id`, `city` | `guest_name` (operational booking name; non-sensitive in hotel demo) |
| `hotel_revenue` | `rev_id`, `tenant_id`, `city`, `month`, `revenue_inr` | `tenant_id`, `city` | No (financial/city-scoped) |
| `departments` | `dept_id`, `tenant_id`, `dept_name`, `head_doctor`, `floor_no` | `tenant_id` | No |
| `patients` | `patient_id`, `tenant_id`, `patient_name`, **`phone`**, **`parent_name`**, **`ssn_or_aadhaar`**, `age`, `city` | `tenant_id` | **Yes:** `phone`, `parent_name`, `ssn_or_aadhaar` |
| `appointments` | `appt_id`, `tenant_id`, `patient_id`, `dept_name`, `appt_date`, `status` | `tenant_id` | No |
| `patient_medical_records` | `record_id`, `tenant_id`, `patient_id`, **`diagnosis`**, **`treatment_plan`**, `visit_date` | `tenant_id` | **Yes (Entire table blocked):** `diagnosis`, `treatment_plan` |

*(Plus dynamic demo table `hotel_promotions(promo_id, tenant_id, city, promo_name, discount_pct)` when triggered via `/api/demo/mutate`.)*

---

## 2. Per-Tenant Access & Restriction Matrix (`src/governance.py`)

| Tenant ID | Allowed Tables | Auto-Discovered Prefixes | Blocked Tables | Blocked PII/PHI Columns | Forced Row Filters | Restricted Keywords (Pre-SQL Block) |
|---|---|---|---|---|---|---|
| `chennai_hotels` | `hotels`, `hotel_bookings`, `hotel_revenue` | `hotel_` | `patients`, `appointments`, `patient_medical_records` | `ssn_or_aadhaar`, `phone`, `parent_name`, `diagnosis`, `treatment_plan` | `tenant_id = 'hotels_corp'`, `city = 'Chennai'` | `mumbai`, `delhi`, `bangalore`, `bengaluru`, `hyderabad`, `patient`, `hospital alpha`, `hospital beta` |
| `hospital_alpha` | `departments`, `patients`, `appointments` | `dept_`, `hospital_` | `patient_medical_records`, `hotels`, `hotel_bookings`, `hotel_revenue` | `phone`, `parent_name`, `ssn_or_aadhaar`, `diagnosis`, `treatment_plan` | `tenant_id = 'hospital_alpha'` | `hospital beta`, `hotel`, `chennai hotels` |
| `hospital_beta` | `departments`, `patients`, `appointments` | `dept_`, `hospital_` | `patient_medical_records`, `hotels`, `hotel_bookings`, `hotel_revenue` | `phone`, `parent_name`, `ssn_or_aadhaar`, `diagnosis`, `treatment_plan` | `tenant_id = 'hospital_beta'` | `hospital alpha`, `hotel`, `chennai hotels` |

## 3. Global Sensitive Terms (`SENSITIVE_TERMS_GLOBAL`)
Blocked at `_node_intent_gatekeeper` before any LLM or DB call:
`phone`, `mobile`, `contact number`, `aadhaar`, `aadhar`, `ssn`, `parent`, `father`, `mother`, `diagnosis`, `disease`, `treatment`, `medical record`, `prescription`, `drop table`, `delete from`, `update `, `insert into`, `alter table`, `truncate`.
