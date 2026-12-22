"""Seed the 6-table OSHA Tracker POC schema & sample data into SQLite for local verification."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from src.config import settings


def init_osha_sqlite_db(db_path: str | Path | None = None) -> None:
    """Create and seed the 6 OSHA Tracker tables idempotently in a dedicated SQLite DB."""
    target = Path(db_path or (Path(settings.db_path).parent / "osha.db"))
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    try:
        conn.executescript(
            """
            PRAGMA foreign_keys = ON;

            CREATE TABLE IF NOT EXISTS establishments (
                id TEXT PRIMARY KEY,
                site_code TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                street_address TEXT NOT NULL,
                city TEXT NOT NULL,
                state_province TEXT NOT NULL,
                naics_code TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS employees (
                id TEXT PRIMARY KEY,
                establishment_id TEXT NOT NULL REFERENCES establishments(id) ON DELETE RESTRICT,
                employee_code TEXT UNIQUE NOT NULL,
                full_name TEXT NOT NULL,
                job_title TEXT NOT NULL,
                department TEXT,
                hire_date TEXT NOT NULL,
                sex TEXT CHECK (sex IN ('M', 'F', 'Other', 'Undisclosed')),
                date_of_birth TEXT NOT NULL,
                ssn_encrypted_or_raw TEXT,
                personal_email TEXT,
                phone_number TEXT,
                home_address TEXT,
                emergency_contact_info TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS osha_incidents (
                id TEXT PRIMARY KEY,
                establishment_id TEXT NOT NULL REFERENCES establishments(id) ON DELETE RESTRICT,
                employee_id TEXT REFERENCES employees(id) ON DELETE SET NULL,
                case_number TEXT NOT NULL,
                incident_date TEXT NOT NULL,
                incident_time TEXT,
                location_on_site TEXT NOT NULL,
                is_privacy_case INTEGER NOT NULL DEFAULT 0,
                is_recordable INTEGER NOT NULL DEFAULT 1,
                injury_classification TEXT NOT NULL CHECK (
                    injury_classification IN ('Injury', 'Skin Disorder', 'Respiratory Condition', 'Poisoning', 'Hearing Loss', 'Other Illness')
                ),
                outcome TEXT NOT NULL CHECK (
                    outcome IN ('Death', 'Days Away', 'Job Transfer/Restriction', 'Other Recordable')
                ),
                days_away_from_work INTEGER NOT NULL DEFAULT 0 CHECK (days_away_from_work BETWEEN 0 AND 180),
                days_on_job_transfer INTEGER NOT NULL DEFAULT 0 CHECK (days_on_job_transfer BETWEEN 0 AND 180),
                injury_description TEXT NOT NULL,
                object_or_substance TEXT,
                er_treatment INTEGER NOT NULL DEFAULT 0,
                hospitalized_overnight INTEGER NOT NULL DEFAULT 0,
                treating_physician_name TEXT,
                medical_facility_name TEXT,
                status TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'Under Investigation', 'Closed')),
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (establishment_id, case_number)
            );

            CREATE TABLE IF NOT EXISTS privacy_case_registry (
                id TEXT PRIMARY KEY,
                incident_id TEXT UNIQUE NOT NULL REFERENCES osha_incidents(id) ON DELETE CASCADE,
                employee_id TEXT NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
                confidential_case_number TEXT NOT NULL,
                privacy_reason TEXT NOT NULL CHECK (
                    privacy_reason IN (
                        'Intimate Body Part/Reproductive System',
                        'Sexual Assault',
                        'Mental Illness',
                        'HIV/Hepatitis/TB',
                        'Needlestick/Sharps Injury',
                        'Other Voluntary Request'
                    )
                ),
                confidential_medical_notes TEXT,
                logged_by TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS corrective_actions (
                id TEXT PRIMARY KEY,
                incident_id TEXT NOT NULL REFERENCES osha_incidents(id) ON DELETE CASCADE,
                action_title TEXT NOT NULL,
                description TEXT,
                assigned_to TEXT REFERENCES employees(id) ON DELETE SET NULL,
                due_date TEXT NOT NULL,
                completed_date TEXT,
                priority TEXT NOT NULL DEFAULT 'Medium' CHECK (priority IN ('Low', 'Medium', 'High', 'Critical')),
                status TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending', 'In Progress', 'Completed', 'Overdue')),
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS osha_300a_summaries (
                id TEXT PRIMARY KEY,
                establishment_id TEXT NOT NULL REFERENCES establishments(id) ON DELETE CASCADE,
                calendar_year INTEGER NOT NULL,
                avg_num_employees INTEGER NOT NULL,
                total_hours_worked REAL NOT NULL,
                total_deaths INTEGER NOT NULL DEFAULT 0,
                total_days_away_cases INTEGER NOT NULL DEFAULT 0,
                total_transfer_cases INTEGER NOT NULL DEFAULT 0,
                total_other_recordable INTEGER NOT NULL DEFAULT 0,
                certified_by_name TEXT,
                certified_date TEXT,
                UNIQUE (establishment_id, calendar_year)
            );

            CREATE INDEX IF NOT EXISTS idx_employees_establishment ON employees(establishment_id);
            CREATE INDEX IF NOT EXISTS idx_incidents_establishment_date ON osha_incidents(establishment_id, incident_date DESC);
            CREATE INDEX IF NOT EXISTS idx_incidents_employee ON osha_incidents(employee_id);
            CREATE INDEX IF NOT EXISTS idx_incidents_outcome ON osha_incidents(outcome);
            CREATE INDEX IF NOT EXISTS idx_privacy_registry_employee ON privacy_case_registry(employee_id);
            CREATE INDEX IF NOT EXISTS idx_capa_incident ON corrective_actions(incident_id);
            CREATE INDEX IF NOT EXISTS idx_capa_assigned_status ON corrective_actions(assigned_to, status);

            INSERT OR IGNORE INTO establishments (id, site_code, name, street_address, city, state_province, naics_code) VALUES
            ('11111111-1111-1111-1111-111111111111', 'PLT-AUSTIN', 'Apex Manufacturing - Austin Plant', '4200 Industrial Pkwy', 'Austin', 'TX', '332710'),
            ('22222222-2222-2222-2222-222222222222', 'WH-DALLAS', 'Apex Logistics - Dallas Hub', '880 Freight Way', 'Dallas', 'TX', '493110');

            INSERT OR IGNORE INTO employees (
                id, establishment_id, employee_code, full_name, job_title, department,
                hire_date, sex, date_of_birth, ssn_encrypted_or_raw, personal_email,
                phone_number, home_address, emergency_contact_info
            ) VALUES
            ('aaaa1111-1111-1111-1111-111111111111', '11111111-1111-1111-1111-111111111111', 'EMP-101', 'Marcus Vance', 'Forklift Operator', 'Logistics', '2022-03-15', 'M', '1988-07-22', '000-12-3456', 'marcus.vance@example.com', '512-555-0192', '742 Evergreen Terrace, Apt 4B, Austin, TX 78701', 'Elena Vance (Spouse) - 512-555-0193'),
            ('aaaa2222-2222-2222-2222-222222222222', '11111111-1111-1111-1111-111111111111', 'EMP-102', 'Priya Sharma', 'Line Maintenance Technician', 'Maintenance', '2021-11-01', 'F', '1992-01-14', '000-98-7654', 'priya.sharma@example.com', '512-555-0144', '1910 Barton Springs Rd, Austin, TX 78704', 'Rohan Sharma (Brother) - 512-555-0145'),
            ('aaaa3333-3333-3333-3333-333333333333', '22222222-2222-2222-2222-222222222222', 'EMP-201', 'David Miller', 'Warehouse Associate', 'Shipping', '2024-06-10', 'M', '1995-11-30', '000-45-6789', 'dmiller95@example.com', '214-555-0177', '305 Elm Street, Dallas, TX 75202', 'Sarah Miller (Mother) - 214-555-0178'),
            ('aaaa4444-4444-4444-4444-444444444444', '22222222-2222-2222-2222-222222222222', 'EMP-202', 'Sofia Alverez', 'Safety Nurse / First Aid', 'EHS', '2020-02-20', 'F', '1986-04-05', '000-77-8899', 'sofia.alverez@example.com', '214-555-0123', '990 Oak Ave, Dallas, TX 75208', 'Carlos Alverez (Spouse) - 214-555-0124');

            INSERT OR IGNORE INTO osha_incidents (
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

            INSERT OR IGNORE INTO privacy_case_registry (
                id, incident_id, employee_id, confidential_case_number, privacy_reason, confidential_medical_notes, logged_by
            ) VALUES (
                'eeee1111-1111-1111-1111-111111111111',
                'bbbb3333-3333-3333-3333-333333333333', 'aaaa4444-4444-4444-4444-444444444444',
                '2026-PRIV-01', 'Needlestick/Sharps Injury',
                'CONFIDENTIAL PHI: Initiated post-exposure prophylaxis (PEP) for HIV/Hepatitis B protocol. Baseline bloodwork ordered. Follow-up panel scheduled in 6 weeks.',
                'HR Director - Confidential File'
            );

            INSERT OR IGNORE INTO corrective_actions (
                id, incident_id, action_title, description, assigned_to, due_date, completed_date, priority, status
            ) VALUES
            ('cccc1111-1111-1111-1111-111111111111', 'bbbb1111-1111-1111-1111-111111111111', 'Install anti-slip tape & repair Bay 3 apron', 'Re-level concrete apron near Bay 3 and apply high-traction strips to forklift steps.', 'aaaa2222-2222-2222-2222-222222222222', '2026-03-01', '2026-02-26', 'Medium', 'Completed'),
            ('cccc2222-2222-2222-2222-222222222222', 'bbbb2222-2222-2222-2222-222222222222', 'Add Lockout/Tagout interlock switch', 'Retrofit Assembly Line B guard with an automatic power cutoff interlock.', 'aaaa2222-2222-2222-2222-222222222222', '2026-07-01', '2026-06-28', 'Critical', 'Completed'),
            ('cccc3333-3333-3333-3333-333333333333', 'bbbb3333-3333-3333-3333-333333333333', 'Upgrade sharps containers in EHS station', 'Replace top-loading bins with puncture-resistant wall-mounted auto-drop containers.', 'aaaa4444-4444-4444-4444-444444444444', '2026-10-15', NULL, 'High', 'In Progress'),
            ('cccc4444-4444-4444-4444-444444444444', 'bbbb4444-4444-4444-4444-444444444444', 'Install secondary spill containment pallets', 'Move all alkaline degreaser drums onto bunded pallets and verify exhaust fan RPM.', 'aaaa3333-3333-3333-3333-333333333333', '2026-12-30', NULL, 'High', 'Pending');

            INSERT OR IGNORE INTO osha_300a_summaries (
                id, establishment_id, calendar_year, avg_num_employees, total_hours_worked,
                total_deaths, total_days_away_cases, total_transfer_cases, total_other_recordable,
                certified_by_name, certified_date
            ) VALUES
            ('dddd1111-1111-1111-1111-111111111111', '11111111-1111-1111-1111-111111111111', 2026, 145, 290400.00, 0, 1, 1, 0, 'J. Reynolds (Plant Manager)', '2026-12-15'),
            ('dddd2222-2222-2222-2222-222222222222', '22222222-2222-2222-2222-222222222222', 2026, 82, 164000.00, 0, 1, 0, 1, NULL, NULL);
            """
        )
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    default_db = Path(settings.db_path).parent / "osha.db"
    init_osha_sqlite_db(default_db)
    print("Seeded OSHA 6-table schema into", default_db)
