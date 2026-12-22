"""PostgreSQL enterprise schema, Row-Level Security (RLS), and column-grant setup."""

from __future__ import annotations

import asyncio


async def seed_postgres_rls(admin_dsn: str, agent_password: str = "agent_ro_pass") -> None:
    """
    Create schema, seed data, create non-superuser role `agent_ro`,
    enable & force RLS, and grant column-level SELECT on approved columns only.
    """
    import asyncpg

    conn = await asyncpg.connect(admin_dsn)
    try:
        await conn.execute(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agent_ro') THEN
                    CREATE ROLE agent_ro LOGIN PASSWORD '{agent_password}'
                        NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'redactor_ro') THEN
                    CREATE ROLE redactor_ro LOGIN PASSWORD '{agent_password}'
                        NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION;
                END IF;
            END $$;
            """
        )

        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS hotels (
                hotel_id SERIAL PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                hotel_name TEXT NOT NULL,
                city TEXT NOT NULL,
                rooms_total INTEGER NOT NULL,
                rooms_available INTEGER NOT NULL,
                nightly_rate_inr INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_pg_hotels_tc ON hotels(tenant_id, city);

            CREATE TABLE IF NOT EXISTS hotel_bookings (
                booking_id SERIAL PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                hotel_id INTEGER NOT NULL,
                city TEXT NOT NULL,
                guest_name TEXT NOT NULL,
                check_in_date TEXT NOT NULL,
                nights INTEGER NOT NULL,
                status TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_pg_bookings_tc ON hotel_bookings(tenant_id, city);

            CREATE TABLE IF NOT EXISTS hotel_revenue (
                rev_id SERIAL PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                city TEXT NOT NULL,
                month TEXT NOT NULL,
                revenue_inr INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_pg_rev_tc ON hotel_revenue(tenant_id, city);

            CREATE TABLE IF NOT EXISTS departments (
                dept_id SERIAL PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                dept_name TEXT NOT NULL,
                head_doctor TEXT NOT NULL,
                floor INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_pg_dept_t ON departments(tenant_id);

            CREATE TABLE IF NOT EXISTS patients (
                patient_id SERIAL PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                full_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                parent_name TEXT NOT NULL,
                ssn_or_aadhaar TEXT NOT NULL,
                dob TEXT NOT NULL,
                blood_group TEXT NOT NULL,
                city TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_pg_patients_t ON patients(tenant_id);

            CREATE TABLE IF NOT EXISTS appointments (
                appt_id SERIAL PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                patient_id INTEGER NOT NULL,
                dept_name TEXT NOT NULL,
                appt_date TEXT NOT NULL,
                status TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_pg_appt_td ON appointments(tenant_id, appt_date);

            CREATE TABLE IF NOT EXISTS patient_medical_records (
                record_id SERIAL PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                patient_id INTEGER NOT NULL,
                diagnosis TEXT NOT NULL,
                treatment_plan TEXT NOT NULL,
                doctor_notes TEXT NOT NULL,
                last_visit TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_pg_med_t ON patient_medical_records(tenant_id);
            """
        )

        # Seed only if empty
        if (await conn.fetchval("SELECT COUNT(*) FROM hotels")) == 0:
            await conn.execute(
                """
                INSERT INTO hotels (tenant_id, hotel_name, city, rooms_total, rooms_available, nightly_rate_inr) VALUES
                ('hotels_corp', 'Marina Bay Grand', 'Chennai', 120, 18, 8500),
                ('hotels_corp', 'Coromandel Palace', 'Chennai', 90, 12, 11200),
                ('hotels_corp', 'Guindy Business Suites', 'Chennai', 75, 29, 6400),
                ('hotels_corp', 'Marine Drive Towers', 'Mumbai', 150, 21, 14500),
                ('hotels_corp', 'Indiranagar Boutique', 'Bangalore', 80, 15, 9200);

                INSERT INTO hotel_bookings (tenant_id, hotel_id, city, guest_name, check_in_date, nights, status) VALUES
                ('hotels_corp', 1, 'Chennai', 'Arjun Mehta', '2026-12-22', 3, 'CONFIRMED'),
                ('hotels_corp', 2, 'Chennai', 'Priya Nair', '2026-12-23', 2, 'CONFIRMED'),
                ('hotels_corp', 4, 'Mumbai', 'Rohan Kapoor', '2026-12-22', 4, 'CONFIRMED');

                INSERT INTO hotel_revenue (tenant_id, city, month, revenue_inr) VALUES
                ('hotels_corp', 'Chennai', '2026-12', 4250000),
                ('hotels_corp', 'Mumbai', '2026-12', 7890000),
                ('hotels_corp', 'Bangalore', '2026-12', 5120000);

                INSERT INTO departments (tenant_id, dept_name, head_doctor, floor) VALUES
                ('hospital_alpha', 'Cardiology', 'Dr. Kavita Rao', 3),
                ('hospital_alpha', 'Orthopedics', 'Dr. Vikram Sethi', 2),
                ('hospital_beta', 'Neurology', 'Dr. Suresh Iyer', 4);

                INSERT INTO patients (tenant_id, full_name, phone, parent_name, ssn_or_aadhaar, dob, blood_group, city) VALUES
                ('hospital_alpha', 'Ananya Sharma', '+91-9876500011', 'Rajesh Sharma', 'AADHAAR-1111-2222', '1994-05-12', 'O+', 'Chennai'),
                ('hospital_alpha', 'Karthik Subramanian', '+91-9876500022', 'Subramanian V', 'AADHAAR-3333-4444', '1988-11-03', 'A+', 'Chennai'),
                ('hospital_beta', 'Vikram Malhotra', '+91-9811100099', 'Suresh Malhotra', 'AADHAAR-9999-8888', '1982-07-19', 'B+', 'Mumbai');

                INSERT INTO appointments (tenant_id, patient_id, dept_name, appt_date, status) VALUES
                ('hospital_alpha', 1, 'Cardiology', '2026-12-22', 'SCHEDULED'),
                ('hospital_alpha', 2, 'Orthopedics', '2026-12-23', 'COMPLETED'),
                ('hospital_beta', 3, 'Neurology', '2026-12-22', 'SCHEDULED');

                INSERT INTO patient_medical_records (tenant_id, patient_id, diagnosis, treatment_plan, doctor_notes, last_visit) VALUES
                ('hospital_alpha', 1, 'Mild Arrhythmia', 'Beta-blocker therapy 50mg', 'Confidential', '2026-12-15'),
                ('hospital_beta', 3, 'Chronic Migraine', 'Neuro-prophylaxis', 'Confidential', '2026-12-18');
                """
            )

        # Enable & force RLS on all tenant tables
        all_tables = (
            "hotels",
            "hotel_bookings",
            "hotel_revenue",
            "departments",
            "patients",
            "appointments",
            "patient_medical_records",
        )
        for tbl in all_tables:
            await conn.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
            await conn.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")
            await conn.execute(f"DROP POLICY IF EXISTS rls_tenant_{tbl} ON {tbl};")
            if tbl in ("hotels", "hotel_bookings", "hotel_revenue"):
                await conn.execute(
                    f"""
                    CREATE POLICY rls_tenant_{tbl} ON {tbl}
                    USING (
                        tenant_id = current_setting('app.tenant_id', true)
                        AND (
                            NULLIF(current_setting('app.city', true), '') IS NULL
                            OR city = current_setting('app.city', true)
                        )
                    );
                    """
                )
            else:
                await conn.execute(
                    f"""
                    CREATE POLICY rls_tenant_{tbl} ON {tbl}
                    USING (tenant_id = current_setting('app.tenant_id', true));
                    """
                )

        # Revoke broad access & grant column-level SELECT on approved non-PII columns ONLY
        await conn.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM agent_ro;")
        await conn.execute("GRANT USAGE ON SCHEMA public TO agent_ro;")
        await conn.execute(
            "GRANT SELECT (hotel_id, tenant_id, hotel_name, city, rooms_total, rooms_available, nightly_rate_inr) ON hotels TO agent_ro;"
        )
        await conn.execute(
            "GRANT SELECT (booking_id, tenant_id, hotel_id, city, check_in_date, nights, status) ON hotel_bookings TO agent_ro;"
        )
        await conn.execute(
            "GRANT SELECT (rev_id, tenant_id, city, month, revenue_inr) ON hotel_revenue TO agent_ro;"
        )
        await conn.execute(
            "GRANT SELECT (dept_id, tenant_id, dept_name, head_doctor, floor) ON departments TO agent_ro;"
        )
        await conn.execute(
            "GRANT SELECT (patient_id, tenant_id, dob, city) ON patients TO agent_ro;"
        )
        await conn.execute(
            "GRANT SELECT (appt_id, tenant_id, patient_id, dept_name, appt_date, status) ON appointments TO agent_ro;"
        )
        # patient_medical_records: ZERO grants to agent_ro

        # Separate restricted role `redactor_ro`: SELECT only on PII name/phone columns for redaction
        await conn.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM redactor_ro;")
        await conn.execute("GRANT USAGE ON SCHEMA public TO redactor_ro;")
        await conn.execute(
            "GRANT SELECT (tenant_id, full_name, parent_name, phone) ON patients TO redactor_ro;"
        )
        await conn.execute(
            "GRANT SELECT (tenant_id, guest_name) ON hotel_bookings TO redactor_ro;"
        )
    finally:
        await conn.close()


if __name__ == "__main__":
    import os

    dsn = os.environ["ADMIN_DATABASE_URL"]
    asyncio.run(seed_postgres_rls(dsn))
