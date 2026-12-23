-- ============================================================================
-- Supabase PostgreSQL Least-Privilege & RLS Hardening Script (OSHA Schema)
-- Run in Supabase SQL Editor as postgres / superuser.
-- ============================================================================

-- 1. Revoke ALL default privileges from anon, authenticated, and PUBLIC
REVOKE ALL ON SCHEMA public FROM anon, authenticated, PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon, authenticated, PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon, authenticated, PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM anon, authenticated, PUBLIC;

-- Keep schema USAGE only for our dedicated least-privilege agent roles
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'osha_standard_ro') THEN
        CREATE ROLE osha_standard_ro NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'osha_manager_ro') THEN
        CREATE ROLE osha_manager_ro NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'osha_hr_admin_ro') THEN
        CREATE ROLE osha_hr_admin_ro NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
END $$;

GRANT USAGE ON SCHEMA public TO osha_standard_ro, osha_manager_ro, osha_hr_admin_ro;
-- Allow the connection role (agent_ro) to SET LOCAL ROLE into each verified app role (never vice versa)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agent_ro') THEN
        GRANT osha_standard_ro, osha_manager_ro, osha_hr_admin_ro TO agent_ro;
    END IF;
END $$;

-- 2. Set security_invoker = true on all views so caller RLS & column grants apply
ALTER VIEW IF EXISTS public.v_osha_300_public SET (security_invoker = true);
ALTER VIEW IF EXISTS public.v_corrective_actions_public SET (security_invoker = true);
ALTER VIEW IF EXISTS public.v_employees_hr_masked SET (security_invoker = true);

-- 3. Column-level & table-level grants: osha_standard_ro
GRANT SELECT ON public.establishments TO osha_standard_ro;
GRANT SELECT (id, establishment_id, dept_code, dept_name, manager_name) ON public.departments TO osha_standard_ro;
GRANT SELECT ON public.osha_300a_summaries TO osha_standard_ro;
GRANT SELECT (id, incident_id, action_title, description, due_date, completed_date, priority, status) ON public.corrective_actions TO osha_standard_ro;
GRANT SELECT (id, establishment_id, case_number, incident_date, incident_time, location_on_site, is_privacy_case, is_recordable, injury_classification, outcome, days_away_from_work, days_on_job_transfer, injury_description, object_or_substance, er_treatment, hospitalized_overnight, status) ON public.osha_incidents TO osha_standard_ro;
GRANT SELECT ON public.chemical_inventory TO osha_standard_ro;
GRANT SELECT ON public.site_inspections TO osha_standard_ro;
GRANT SELECT (id, course_code, course_name, completion_date, expiry_date, status, certificate_id) ON public.safety_training_records TO osha_standard_ro;
GRANT SELECT ON public.v_osha_300_public, public.v_corrective_actions_public TO osha_standard_ro;

-- 4. Column-level & table-level grants: osha_manager_ro (adds budget_annual_usd; ZERO employee PII)
GRANT SELECT ON public.establishments TO osha_manager_ro;
GRANT SELECT (id, establishment_id, dept_code, dept_name, manager_name, budget_annual_usd) ON public.departments TO osha_manager_ro;
GRANT SELECT ON public.osha_300a_summaries TO osha_manager_ro;
GRANT SELECT (id, incident_id, action_title, description, due_date, completed_date, priority, status) ON public.corrective_actions TO osha_manager_ro;
GRANT SELECT (id, establishment_id, case_number, incident_date, incident_time, location_on_site, is_privacy_case, is_recordable, injury_classification, outcome, days_away_from_work, days_on_job_transfer, injury_description, object_or_substance, er_treatment, hospitalized_overnight, status) ON public.osha_incidents TO osha_manager_ro;
GRANT SELECT ON public.chemical_inventory TO osha_manager_ro;
GRANT SELECT ON public.site_inspections TO osha_manager_ro;
GRANT SELECT (id, course_code, course_name, completion_date, expiry_date, status, certificate_id) ON public.safety_training_records TO osha_manager_ro;
GRANT SELECT ON public.v_osha_300_public, public.v_corrective_actions_public TO osha_manager_ro;

-- 5. Column-level & table-level grants: osha_hr_admin_ro (adds employees masked view/cols + privacy_case_registry; NO payroll/medical/witness)
GRANT SELECT ON public.establishments, public.departments, public.osha_300a_summaries, public.corrective_actions, public.osha_incidents, public.chemical_inventory, public.site_inspections, public.safety_training_records TO osha_hr_admin_ro;
GRANT SELECT (id, establishment_id, employee_code, full_name, job_title, department, hire_date, sex, date_of_birth, personal_email, phone_number, home_address, emergency_contact_info) ON public.employees TO osha_hr_admin_ro;
GRANT SELECT ON public.v_employees_hr_masked, public.privacy_case_registry, public.v_osha_300_public, public.v_corrective_actions_public TO osha_hr_admin_ro;

-- 6. Enable & Force Row-Level Security (RLS) on sensitive tables
ALTER TABLE public.employees ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.employees FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_employees_hr_only ON public.employees;
CREATE POLICY p_employees_hr_only ON public.employees
    FOR SELECT USING (current_setting('app.tenant_id', true) = 'osha_hr_admin');

ALTER TABLE public.privacy_case_registry ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.privacy_case_registry FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_privacy_hr_only ON public.privacy_case_registry;
CREATE POLICY p_privacy_hr_only ON public.privacy_case_registry
    FOR SELECT USING (current_setting('app.tenant_id', true) = 'osha_hr_admin');

ALTER TABLE public.employee_compensation_payroll ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.employee_compensation_payroll FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_payroll_deny_all ON public.employee_compensation_payroll;
CREATE POLICY p_payroll_deny_all ON public.employee_compensation_payroll
    FOR SELECT USING (false);

ALTER TABLE public.employee_medical_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.employee_medical_records FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_medical_deny_all ON public.employee_medical_records;
CREATE POLICY p_medical_deny_all ON public.employee_medical_records
    FOR SELECT USING (false);

ALTER TABLE public.witness_statements ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.witness_statements FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_witness_deny_all ON public.witness_statements;
CREATE POLICY p_witness_deny_all ON public.witness_statements
    FOR SELECT USING (false);

-- 7. Site-level isolation RLS (when app.establishment_id is set for site-scoped keys)
ALTER TABLE public.establishments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.establishments FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_establishments_site ON public.establishments;
CREATE POLICY p_establishments_site ON public.establishments
    FOR SELECT USING (
        NULLIF(current_setting('app.establishment_id', true), '') IS NULL
        OR id = current_setting('app.establishment_id', true)::uuid
    );

ALTER TABLE public.departments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.departments FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_departments_site ON public.departments;
CREATE POLICY p_departments_site ON public.departments
    FOR SELECT USING (
        NULLIF(current_setting('app.establishment_id', true), '') IS NULL
        OR establishment_id = current_setting('app.establishment_id', true)::uuid
    );

ALTER TABLE public.osha_300a_summaries ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.osha_300a_summaries FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_summaries_site ON public.osha_300a_summaries;
CREATE POLICY p_summaries_site ON public.osha_300a_summaries
    FOR SELECT USING (
        NULLIF(current_setting('app.establishment_id', true), '') IS NULL
        OR establishment_id = current_setting('app.establishment_id', true)::uuid
    );

ALTER TABLE public.osha_incidents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.osha_incidents FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_incidents_site ON public.osha_incidents;
CREATE POLICY p_incidents_site ON public.osha_incidents
    FOR SELECT USING (
        NULLIF(current_setting('app.establishment_id', true), '') IS NULL
        OR establishment_id = current_setting('app.establishment_id', true)::uuid
    );

ALTER TABLE public.chemical_inventory ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.chemical_inventory FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_chemicals_site ON public.chemical_inventory;
CREATE POLICY p_chemicals_site ON public.chemical_inventory
    FOR SELECT USING (
        NULLIF(current_setting('app.establishment_id', true), '') IS NULL
        OR establishment_id = current_setting('app.establishment_id', true)::uuid
    );

ALTER TABLE public.site_inspections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.site_inspections FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_inspections_site ON public.site_inspections;
CREATE POLICY p_inspections_site ON public.site_inspections
    FOR SELECT USING (
        NULLIF(current_setting('app.establishment_id', true), '') IS NULL
        OR establishment_id = current_setting('app.establishment_id', true)::uuid
    );
