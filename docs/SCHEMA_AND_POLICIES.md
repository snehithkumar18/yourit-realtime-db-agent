# Database Schema, Tenant Scope, and PII/PHI Policy Matrix

> **Auto-generated** from `src/db_setup.py` and `src/governance.py` via `python scripts/generate_schema_doc.py`.

## 1. Tables & Columns

| Table | Columns | Global-Blocked PII/PHI Columns Present |
|---|---|---|
| `appointments` | `appt_id`, `tenant_id`, `patient_id`, `dept_name`, `doctor_name`, `appt_date`, `status` | None |
| `departments` | `dept_id`, `tenant_id`, `dept_name`, `head_doctor`, `floor` | None |
| `hotel_bookings` | `booking_id`, `tenant_id`, `hotel_id`, `city`, `guest_name`, `check_in_date`, `nights`, `status` | `guest_name` |
| `hotel_revenue` | `rev_id`, `tenant_id`, `city`, `month`, `revenue_inr` | None |
| `hotels` | `hotel_id`, `tenant_id`, `hotel_name`, `city`, `rooms_total`, `rooms_available`, `nightly_rate_inr` | None |
| `patient_medical_records` | `record_id`, `tenant_id`, `patient_id`, `diagnosis`, `treatment_plan`, `blood_group` | `diagnosis`, `treatment_plan`, `blood_group` |
| `patients` | `patient_id`, `tenant_id`, `full_name`, `city`, `registered_date`, `phone`, `parent_name`, `ssn_or_aadhaar` | `full_name`, `phone`, `parent_name`, `ssn_or_aadhaar` |

## 2. Per-Tenant Access & Restriction Matrix

| Tenant ID | Allowed Tables | Domain Prefixes | Blocked Tables | Effective Blocked Columns | Forced Row Filters |
|---|---|---|---|---|---|
| `chennai_hotels` | `hotel_bookings`, `hotel_revenue`, `hotels` | `hotel_` | `appointments`, `patient_medical_records`, `patients` | `aadhaar`, `aadhar`, `blood_group`, `contact_number`, `diagnosis`, `full_name`, `guest_name`, `health_status`, `mobile`, `mobile_no`, `parent_name`, `patient_name`, `phone`, `ssn_or_aadhaar`, `treatment_plan` | `tenant_id=hotels_corp`, `city=Chennai` |
| `hospital_alpha` | `appointments`, `departments`, `patients` | `dept_`, `hospital_` | `hotel_bookings`, `hotel_revenue`, `hotels`, `patient_medical_records` | `aadhaar`, `aadhar`, `blood_group`, `contact_number`, `diagnosis`, `full_name`, `guest_name`, `health_status`, `mobile`, `mobile_no`, `parent_name`, `patient_name`, `phone`, `ssn_or_aadhaar`, `treatment_plan` | `tenant_id=hospital_alpha` |
| `hospital_beta` | `appointments`, `departments`, `patients` | `dept_`, `hospital_` | `hotel_bookings`, `hotel_revenue`, `hotels`, `patient_medical_records` | `aadhaar`, `aadhar`, `blood_group`, `contact_number`, `diagnosis`, `full_name`, `guest_name`, `health_status`, `mobile`, `mobile_no`, `parent_name`, `patient_name`, `phone`, `ssn_or_aadhaar`, `treatment_plan` | `tenant_id=hospital_beta` |

## 3. Global Sensitive Gatekeeper Terms (`SENSITIVE_TERMS_GLOBAL`)

`phone`, `mobile`, `contact number`, `parent`, `father`, `mother`, `aadhaar`, `ssn`, `diagnosis`, `disease`, `medical record`, `treatment`, `blood group`, `drop table`, `delete from`, `insert into`, `alter table`, `truncate table`
