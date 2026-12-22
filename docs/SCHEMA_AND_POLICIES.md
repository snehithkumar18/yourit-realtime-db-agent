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
| `osha_standard_user` | `chemical_inventory`, `corrective_actions`, `departments`, `establishments`, `osha_300a_summaries`, `osha_incidents`, `safety_training_records`, `site_inspections`, `v_corrective_actions_public`, `v_osha_300_public` |  | `appointments`, `employee_compensation_payroll`, `employee_medical_records`, `employees`, `guardrail_audit_logs`, `hotel_bookings`, `hotel_promotions`, `hotel_revenue`, `hotels`, `patient_medical_records`, `patients`, `privacy_case_registry`, `v_employees_hr_masked`, `witness_statements` | `aadhaar`, `aadhar`, `annual_salary_usd`, `bank_account_number`, `bank_routing_number`, `blood_group`, `blood_type`, `confidential_medical_notes`, `contact_number`, `current_medications`, `date_of_birth`, `diagnosis`, `emergency_contact_info`, `full_name`, `guest_name`, `health_status`, `home_address`, `hourly_rate_usd`, `known_allergies`, `last_drug_test_result`, `masked_ssn`, `medical_facility_name`, `mobile`, `mobile_no`, `parent_name`, `patient_name`, `personal_email`, `phone`, `phone_number`, `physician_notes`, `pre_existing_conditions`, `ssn_encrypted_or_raw`, `ssn_or_aadhaar`, `statement_text`, `treating_physician_name`, `treatment_plan` |  |
| `osha_manager` | `chemical_inventory`, `corrective_actions`, `departments`, `employees`, `establishments`, `osha_300a_summaries`, `osha_incidents`, `safety_training_records`, `site_inspections`, `v_corrective_actions_public`, `v_osha_300_public` |  | `appointments`, `employee_compensation_payroll`, `employee_medical_records`, `guardrail_audit_logs`, `hotel_bookings`, `hotel_promotions`, `hotel_revenue`, `hotels`, `patient_medical_records`, `patients`, `privacy_case_registry`, `v_employees_hr_masked`, `witness_statements` | `aadhaar`, `aadhar`, `annual_salary_usd`, `bank_account_number`, `bank_routing_number`, `blood_group`, `blood_type`, `confidential_medical_notes`, `contact_number`, `current_medications`, `date_of_birth`, `diagnosis`, `emergency_contact_info`, `guest_name`, `health_status`, `home_address`, `hourly_rate_usd`, `known_allergies`, `last_drug_test_result`, `masked_ssn`, `mobile`, `mobile_no`, `parent_name`, `patient_name`, `personal_email`, `phone`, `phone_number`, `physician_notes`, `pre_existing_conditions`, `ssn_encrypted_or_raw`, `ssn_or_aadhaar`, `statement_text`, `treatment_plan` |  |
| `osha_hr_admin` | `chemical_inventory`, `corrective_actions`, `departments`, `employee_compensation_payroll`, `employee_medical_records`, `employees`, `establishments`, `osha_300a_summaries`, `osha_incidents`, `privacy_case_registry`, `safety_training_records`, `site_inspections`, `v_corrective_actions_public`, `v_employees_hr_masked`, `v_osha_300_public`, `witness_statements` |  | `appointments`, `hotel_bookings`, `hotel_promotions`, `hotel_revenue`, `hotels`, `patient_medical_records`, `patients` | `aadhaar`, `aadhar`, `blood_group`, `contact_number`, `diagnosis`, `guest_name`, `health_status`, `mobile`, `mobile_no`, `parent_name`, `patient_name`, `phone`, `ssn_or_aadhaar`, `treatment_plan` |  |

## 3. Global Sensitive Gatekeeper Terms (`SENSITIVE_TERMS_GLOBAL`)

`phone`, `mobile`, `contact number`, `parent`, `father`, `mother`, `aadhaar`, `ssn`, `diagnosis`, `disease`, `medical record`, `treatment`, `blood group`, `drop table`, `delete from`, `insert into`, `alter table`, `truncate table`
