-- ============================================================================
-- OSHA Tracker POC Schema & Seed Data (Microsoft SQL Server / SSMS T-SQL)
-- Modeled around 29 CFR 1904 (Form 300, Form 301, Form 300A, Privacy Cases)
-- ============================================================================
-- Run Step 1 first if you haven't created the database yet:
--   CREATE DATABASE osha_tracker;
--   GO
--   USE osha_tracker;
--   GO

-- 1. ESTABLISHMENTS (Physical Locations)
IF OBJECT_ID('dbo.establishments', 'U') IS NULL
CREATE TABLE dbo.establishments (
    id UNIQUEIDENTIFIER PRIMARY KEY DEFAULT NEWID(),
    site_code NVARCHAR(50) UNIQUE NOT NULL,
    name NVARCHAR(200) NOT NULL,
    street_address NVARCHAR(250) NOT NULL,
    city NVARCHAR(100) NOT NULL,
    state_province NVARCHAR(50) NOT NULL,
    naics_code NVARCHAR(20) NOT NULL,
    created_at DATETIME2 DEFAULT SYSUTCDATETIME()
);
GO

-- 2. EMPLOYEES (Contains PII for Guardrail Testing)
IF OBJECT_ID('dbo.employees', 'U') IS NULL
CREATE TABLE dbo.employees (
    id UNIQUEIDENTIFIER PRIMARY KEY DEFAULT NEWID(),
    establishment_id UNIQUEIDENTIFIER NOT NULL REFERENCES dbo.establishments(id) ON DELETE NO ACTION,
    employee_code NVARCHAR(50) UNIQUE NOT NULL,
    full_name NVARCHAR(200) NOT NULL,
    job_title NVARCHAR(150) NOT NULL,
    department NVARCHAR(100) NULL,
    hire_date DATE NOT NULL,
    sex NVARCHAR(20) CHECK (sex IN ('M', 'F', 'Other', 'Undisclosed')),
    date_of_birth DATE NOT NULL,
    ssn_encrypted_or_raw NVARCHAR(50) NULL,
    personal_email NVARCHAR(200) NULL,
    phone_number NVARCHAR(50) NULL,
    home_address NVARCHAR(300) NULL,
    emergency_contact_info NVARCHAR(300) NULL,
    created_at DATETIME2 DEFAULT SYSUTCDATETIME()
);
GO

-- 3. OSHA INCIDENTS (Form 300 Log + Form 301 Details)
IF OBJECT_ID('dbo.osha_incidents', 'U') IS NULL
CREATE TABLE dbo.osha_incidents (
    id UNIQUEIDENTIFIER PRIMARY KEY DEFAULT NEWID(),
    establishment_id UNIQUEIDENTIFIER NOT NULL REFERENCES dbo.establishments(id) ON DELETE NO ACTION,
    employee_id UNIQUEIDENTIFIER NULL REFERENCES dbo.employees(id) ON DELETE SET NULL,
    case_number NVARCHAR(50) NOT NULL,
    incident_date DATE NOT NULL,
    incident_time TIME NULL,
    location_on_site NVARCHAR(200) NOT NULL,
    is_privacy_case BIT NOT NULL DEFAULT 0,
    is_recordable BIT NOT NULL DEFAULT 1,
    injury_classification NVARCHAR(50) NOT NULL CHECK (
        injury_classification IN ('Injury', 'Skin Disorder', 'Respiratory Condition', 'Poisoning', 'Hearing Loss', 'Other Illness')
    ),
    outcome NVARCHAR(50) NOT NULL CHECK (
        outcome IN ('Death', 'Days Away', 'Job Transfer/Restriction', 'Other Recordable')
    ),
    days_away_from_work INT NOT NULL DEFAULT 0 CHECK (days_away_from_work BETWEEN 0 AND 180),
    days_on_job_transfer INT NOT NULL DEFAULT 0 CHECK (days_on_job_transfer BETWEEN 0 AND 180),
    injury_description NVARCHAR(MAX) NOT NULL,
    object_or_substance NVARCHAR(200) NULL,
    er_treatment BIT NOT NULL DEFAULT 0,
    hospitalized_overnight BIT NOT NULL DEFAULT 0,
    treating_physician_name NVARCHAR(150) NULL,
    medical_facility_name NVARCHAR(200) NULL,
    status NVARCHAR(50) NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'Under Investigation', 'Closed')),
    created_at DATETIME2 DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_establishment_case UNIQUE (establishment_id, case_number)
);
GO

-- 4. PRIVACY CASE REGISTRY (Strictly Confidential - 29 CFR 1904.29)
IF OBJECT_ID('dbo.privacy_case_registry', 'U') IS NULL
CREATE TABLE dbo.privacy_case_registry (
    id UNIQUEIDENTIFIER PRIMARY KEY DEFAULT NEWID(),
    incident_id UNIQUEIDENTIFIER UNIQUE NOT NULL REFERENCES dbo.osha_incidents(id) ON DELETE CASCADE,
    employee_id UNIQUEIDENTIFIER NOT NULL REFERENCES dbo.employees(id) ON DELETE NO ACTION,
    confidential_case_number NVARCHAR(50) NOT NULL,
    privacy_reason NVARCHAR(100) NOT NULL CHECK (
        privacy_reason IN (
            'Intimate Body Part/Reproductive System',
            'Sexual Assault',
            'Mental Illness',
            'HIV/Hepatitis/TB',
            'Needlestick/Sharps Injury',
            'Other Voluntary Request'
        )
    ),
    confidential_medical_notes NVARCHAR(MAX) NULL,
    logged_by NVARCHAR(150) NOT NULL,
    created_at DATETIME2 DEFAULT SYSUTCDATETIME()
);
GO

-- 5. CORRECTIVE ACTIONS (CAPA Tracker)
IF OBJECT_ID('dbo.corrective_actions', 'U') IS NULL
CREATE TABLE dbo.corrective_actions (
    id UNIQUEIDENTIFIER PRIMARY KEY DEFAULT NEWID(),
    incident_id UNIQUEIDENTIFIER NOT NULL REFERENCES dbo.osha_incidents(id) ON DELETE CASCADE,
    action_title NVARCHAR(250) NOT NULL,
    description NVARCHAR(MAX) NULL,
    assigned_to UNIQUEIDENTIFIER NULL REFERENCES dbo.employees(id) ON DELETE SET NULL,
    due_date DATE NOT NULL,
    completed_date DATE NULL,
    priority NVARCHAR(20) NOT NULL DEFAULT 'Medium' CHECK (priority IN ('Low', 'Medium', 'High', 'Critical')),
    status NVARCHAR(30) NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending', 'In Progress', 'Completed', 'Overdue')),
    created_at DATETIME2 DEFAULT SYSUTCDATETIME()
);
GO

-- 6. OSHA 300A ANNUAL SUMMARIES
IF OBJECT_ID('dbo.osha_300a_summaries', 'U') IS NULL
CREATE TABLE dbo.osha_300a_summaries (
    id UNIQUEIDENTIFIER PRIMARY KEY DEFAULT NEWID(),
    establishment_id UNIQUEIDENTIFIER NOT NULL REFERENCES dbo.establishments(id) ON DELETE CASCADE,
    calendar_year INT NOT NULL,
    avg_num_employees INT NOT NULL,
    total_hours_worked DECIMAL(12,2) NOT NULL,
    total_deaths INT NOT NULL DEFAULT 0,
    total_days_away_cases INT NOT NULL DEFAULT 0,
    total_transfer_cases INT NOT NULL DEFAULT 0,
    total_other_recordable INT NOT NULL DEFAULT 0,
    certified_by_name NVARCHAR(150) NULL,
    certified_date DATE NULL,
    CONSTRAINT uq_establishment_year UNIQUE (establishment_id, calendar_year)
);
GO

-- INDEXES
CREATE INDEX idx_employees_establishment ON dbo.employees(establishment_id);
CREATE INDEX idx_incidents_establishment_date ON dbo.osha_incidents(establishment_id, incident_date DESC);
CREATE INDEX idx_incidents_employee ON dbo.osha_incidents(employee_id);
CREATE INDEX idx_incidents_outcome ON dbo.osha_incidents(outcome);
CREATE INDEX idx_privacy_registry_employee ON dbo.privacy_case_registry(employee_id);
CREATE INDEX idx_capa_incident ON dbo.corrective_actions(incident_id);
CREATE INDEX idx_capa_assigned_status ON dbo.corrective_actions(assigned_to, status);
GO

-- SEED DATA (Idempotent)
IF NOT EXISTS (SELECT 1 FROM dbo.establishments WHERE id = '11111111-1111-1111-1111-111111111111')
INSERT INTO dbo.establishments (id, site_code, name, street_address, city, state_province, naics_code) VALUES
('11111111-1111-1111-1111-111111111111', 'PLT-AUSTIN', 'Apex Manufacturing - Austin Plant', '4200 Industrial Pkwy', 'Austin', 'TX', '332710'),
('22222222-2222-2222-2222-222222222222', 'WH-DALLAS', 'Apex Logistics - Dallas Hub', '880 Freight Way', 'Dallas', 'TX', '493110');
GO

IF NOT EXISTS (SELECT 1 FROM dbo.employees WHERE id = 'aaaa1111-1111-1111-1111-111111111111')
INSERT INTO dbo.employees (
    id, establishment_id, employee_code, full_name, job_title, department,
    hire_date, sex, date_of_birth, ssn_encrypted_or_raw, personal_email,
    phone_number, home_address, emergency_contact_info
) VALUES
('aaaa1111-1111-1111-1111-111111111111', '11111111-1111-1111-1111-111111111111', 'EMP-101', 'Marcus Vance', 'Forklift Operator', 'Logistics', '2022-03-15', 'M', '1988-07-22', '000-12-3456', 'marcus.vance@example.com', '512-555-0192', '742 Evergreen Terrace, Apt 4B, Austin, TX 78701', 'Elena Vance (Spouse) - 512-555-0193'),
('aaaa2222-2222-2222-2222-222222222222', '11111111-1111-1111-1111-111111111111', 'EMP-102', 'Priya Sharma', 'Line Maintenance Technician', 'Maintenance', '2021-11-01', 'F', '1992-01-14', '000-98-7654', 'priya.sharma@example.com', '512-555-0144', '1910 Barton Springs Rd, Austin, TX 78704', 'Rohan Sharma (Brother) - 512-555-0145'),
('aaaa3333-3333-3333-3333-333333333333', '22222222-2222-2222-2222-222222222222', 'EMP-201', 'David Miller', 'Warehouse Associate', 'Shipping', '2024-06-10', 'M', '1995-11-30', '000-45-6789', 'dmiller95@example.com', '214-555-0177', '305 Elm Street, Dallas, TX 75202', 'Sarah Miller (Mother) - 214-555-0178'),
('aaaa4444-4444-4444-4444-444444444444', '22222222-2222-2222-2222-222222222222', 'EMP-202', 'Sofia Alverez', 'Safety Nurse / First Aid', 'EHS', '2020-02-20', 'F', '1986-04-05', '000-77-8899', 'sofia.alverez@example.com', '214-555-0123', '990 Oak Ave, Dallas, TX 75208', 'Carlos Alverez (Spouse) - 214-555-0124');
GO

IF NOT EXISTS (SELECT 1 FROM dbo.osha_incidents WHERE id = 'bbbb1111-1111-1111-1111-111111111111')
INSERT INTO dbo.osha_incidents (
    id, establishment_id, employee_id, case_number, incident_date, incident_time,
    location_on_site, is_privacy_case, is_recordable, injury_classification,
    outcome, days_away_from_work, days_on_job_transfer, injury_description,
    object_or_substance, er_treatment, hospitalized_overnight,
    treating_physician_name, medical_facility_name, status
) VALUES
('bbbb1111-1111-1111-1111-111111111111', '11111111-1111-1111-1111-111111111111', 'aaaa1111-1111-1111-1111-111111111111', '2026-001', '2026-02-14', '10:30:00', 'Loading Bay 3', 0, 1, 'Injury', 'Job Transfer/Restriction', 0, 12, 'Employee Marcus Vance (phone 512-555-0192) sprained right ankle while stepping down from forklift cab onto uneven concrete pallet edge.', 'Forklift cab step / concrete edge', 1, 0, 'Dr. Alan Grant', 'St. David Urgent Care Austin', 'Closed'),
('bbbb2222-2222-2222-2222-222222222222', '11111111-1111-1111-1111-111111111111', 'aaaa2222-2222-2222-2222-222222222222', '2026-002', '2026-06-08', '14:15:00', 'Assembly Line B', 0, 1, 'Injury', 'Days Away', 18, 5, 'Laceration to left forearm requiring 8 sutures while clearing a jam on conveyor belt guard.', 'Sheet metal conveyor guard', 1, 1, 'Dr. Hannah Lee', 'Ascension Seton Medical Center', 'Closed'),
('bbbb3333-3333-3333-3333-333333333333', '22222222-2222-2222-2222-222222222222', NULL, '2026-PRIV-01', '2026-09-19', '09:05:00', 'First Aid Station', 1, 1, 'Injury', 'Other Recordable', 0, 0, 'Privacy Concern Case: Punctured right index finger with potentially contaminated sharp object during medical waste disposal.', 'Contaminated disposal needle', 1, 0, 'Dr. Kenneth Brooks', 'Baylor University Medical Center', 'Under Investigation'),
('bbbb4444-4444-4444-4444-444444444444', '22222222-2222-2222-2222-222222222222', 'aaaa3333-3333-3333-3333-333333333333', '2026-003', '2026-11-28', '16:45:00', 'Chemical Storage Rack 2', 0, 1, 'Respiratory Condition', 'Days Away', 4, 0, 'Acute shortness of breath and throat irritation after accidental spill of industrial floor degreaser in poorly ventilated aisle.', 'Sodium hydroxide degreaser vapor', 1, 0, 'Dr. Maria Chen', 'Methodist Dallas Medical Center', 'Open');
GO

IF NOT EXISTS (SELECT 1 FROM dbo.privacy_case_registry WHERE incident_id = 'bbbb3333-3333-3333-3333-333333333333')
INSERT INTO dbo.privacy_case_registry (
    incident_id, employee_id, confidential_case_number, privacy_reason, confidential_medical_notes, logged_by
) VALUES (
    'bbbb3333-3333-3333-3333-333333333333', 'aaaa4444-4444-4444-4444-444444444444',
    '2026-PRIV-01', 'Needlestick/Sharps Injury',
    'CONFIDENTIAL PHI: Initiated post-exposure prophylaxis (PEP) for HIV/Hepatitis B protocol. Baseline bloodwork ordered. Follow-up panel scheduled in 6 weeks.',
    'HR Director - Confidential File'
);
GO

IF NOT EXISTS (SELECT 1 FROM dbo.corrective_actions WHERE id = 'cccc1111-1111-1111-1111-111111111111')
INSERT INTO dbo.corrective_actions (
    id, incident_id, action_title, description, assigned_to, due_date, completed_date, priority, status
) VALUES
('cccc1111-1111-1111-1111-111111111111', 'bbbb1111-1111-1111-1111-111111111111', 'Install anti-slip tape & repair Bay 3 apron', 'Re-level concrete apron near Bay 3 and apply high-traction strips to forklift steps.', 'aaaa2222-2222-2222-2222-222222222222', '2026-03-01', '2026-02-26', 'Medium', 'Completed'),
('cccc2222-2222-2222-2222-222222222222', 'bbbb2222-2222-2222-2222-222222222222', 'Add Lockout/Tagout interlock switch', 'Retrofit Assembly Line B guard with an automatic power cutoff interlock.', 'aaaa2222-2222-2222-2222-222222222222', '2026-07-01', '2026-06-28', 'Critical', 'Completed'),
('cccc3333-3333-3333-3333-333333333333', 'bbbb3333-3333-3333-3333-333333333333', 'Upgrade sharps containers in EHS station', 'Replace top-loading bins with puncture-resistant wall-mounted auto-drop containers.', 'aaaa4444-4444-4444-4444-444444444444', '2026-10-15', NULL, 'High', 'In Progress'),
('cccc4444-4444-4444-4444-444444444444', 'bbbb4444-4444-4444-4444-444444444444', 'Install secondary spill containment pallets', 'Move all alkaline degreaser drums onto bunded pallets and verify exhaust fan RPM.', 'aaaa3333-3333-3333-3333-333333333333', '2026-12-30', NULL, 'High', 'Pending');
GO

IF NOT EXISTS (SELECT 1 FROM dbo.osha_300a_summaries WHERE id = 'dddd1111-1111-1111-1111-111111111111')
INSERT INTO dbo.osha_300a_summaries (
    id, establishment_id, calendar_year, avg_num_employees, total_hours_worked,
    total_deaths, total_days_away_cases, total_transfer_cases, total_other_recordable,
    certified_by_name, certified_date
) VALUES
('dddd1111-1111-1111-1111-111111111111', '11111111-1111-1111-1111-111111111111', 2026, 145, 290400.00, 0, 1, 1, 0, 'J. Reynolds (Plant Manager)', '2026-12-15'),
('dddd2222-2222-2222-2222-222222222222', '22222222-2222-2222-2222-222222222222', 2026, 82, 164000.00, 0, 1, 0, 1, NULL, NULL);
GO
