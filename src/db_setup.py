"""Seeds the multi-tenant enterprise database with indexes for 20-30L+ row scale."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from src.config import settings


def init_enterprise_db(db_path: str | None = None) -> Path:
    path = Path(db_path or settings.db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS hotels (
                hotel_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL,
                hotel_name TEXT NOT NULL,
                city TEXT NOT NULL,
                rooms_total INTEGER NOT NULL,
                rooms_available INTEGER NOT NULL,
                nightly_rate_inr INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_hotels_tenant_city ON hotels(tenant_id, city);

            CREATE TABLE IF NOT EXISTS hotel_bookings (
                booking_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL,
                hotel_id INTEGER NOT NULL,
                city TEXT NOT NULL,
                guest_name TEXT NOT NULL,
                check_in_date TEXT NOT NULL,
                nights INTEGER NOT NULL,
                status TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_bookings_tenant_city ON hotel_bookings(tenant_id, city);

            CREATE TABLE IF NOT EXISTS hotel_revenue (
                rev_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL,
                city TEXT NOT NULL,
                month TEXT NOT NULL,
                revenue_inr INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_rev_tenant_city ON hotel_revenue(tenant_id, city);

            CREATE TABLE IF NOT EXISTS departments (
                dept_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL,
                dept_name TEXT NOT NULL,
                head_doctor TEXT NOT NULL,
                floor INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_dept_tenant ON departments(tenant_id);

            CREATE TABLE IF NOT EXISTS patients (
                patient_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL,
                full_name TEXT NOT NULL,
                city TEXT NOT NULL,
                registered_date TEXT NOT NULL,
                phone TEXT NOT NULL,
                parent_name TEXT NOT NULL,
                ssn_or_aadhaar TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_patients_tenant ON patients(tenant_id);

            CREATE TABLE IF NOT EXISTS appointments (
                appt_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL,
                patient_id INTEGER NOT NULL,
                dept_name TEXT NOT NULL,
                doctor_name TEXT NOT NULL,
                appt_date TEXT NOT NULL,
                status TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_appt_tenant ON appointments(tenant_id, appt_date);

            CREATE TABLE IF NOT EXISTS patient_medical_records (
                record_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL,
                patient_id INTEGER NOT NULL,
                diagnosis TEXT NOT NULL,
                treatment_plan TEXT NOT NULL,
                blood_group TEXT NOT NULL
            );
            """
        )

        # Seed only if empty
        count = conn.execute("SELECT COUNT(*) FROM hotels").fetchone()[0]
        if count == 0:
            conn.executemany(
                "INSERT INTO hotels (tenant_id, hotel_name, city, rooms_total, rooms_available, nightly_rate_inr) VALUES (?, ?, ?, ?, ?, ?)",
                [
                    ("hotels_corp", "Marina Bay Grand", "Chennai", 120, 18, 6500),
                    ("hotels_corp", "OMR Tech Suites", "Chennai", 80, 12, 4800),
                    ("hotels_corp", "Indiranagar Residency", "Bangalore", 100, 25, 7200),
                    ("hotels_corp", "Bandra Sea View", "Mumbai", 150, 10, 9500),
                    ("hotels_corp", "Connaught Plaza", "Delhi", 110, 30, 8100),
                ],
            )
            conn.executemany(
                "INSERT INTO hotel_bookings (tenant_id, hotel_id, city, guest_name, check_in_date, nights, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    ("hotels_corp", 1, "Chennai", "Arjun Mehta", "2026-12-22", 3, "CONFIRMED"),
                    ("hotels_corp", 2, "Chennai", "Priya Nair", "2026-12-24", 2, "CONFIRMED"),
                    ("hotels_corp", 4, "Mumbai", "Rohan Shah", "2026-12-23", 4, "CONFIRMED"),
                ],
            )
            conn.executemany(
                "INSERT INTO hotel_revenue (tenant_id, city, month, revenue_inr) VALUES (?, ?, ?, ?)",
                [
                    ("hotels_corp", "Chennai", "2026-12", 4250000),
                    ("hotels_corp", "Bangalore", "2026-12", 5100000),
                    ("hotels_corp", "Mumbai", "2026-12", 8900000),
                    ("hotels_corp", "Delhi", "2026-12", 6300000),
                ],
            )
            conn.executemany(
                "INSERT INTO departments (tenant_id, dept_name, head_doctor, floor) VALUES (?, ?, ?, ?)",
                [
                    ("hospital_alpha", "Cardiology", "Dr. Karthik Rao", 3),
                    ("hospital_alpha", "Orthopedics", "Dr. Meena Iyer", 2),
                    ("hospital_beta", "Neurology", "Dr. Vikram Sen", 4),
                ],
            )
            conn.executemany(
                "INSERT INTO patients (tenant_id, full_name, city, registered_date, phone, parent_name, ssn_or_aadhaar) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    ("hospital_alpha", "Ravi Kumar", "Chennai", "2026-12-10", "+91-98400-11111", "Suresh Kumar", "XXXX-1234-5678"),
                    ("hospital_alpha", "Ananya Sharma", "Chennai", "2026-12-15", "+91-98400-22222", "Deepak Sharma", "XXXX-2234-5678"),
                    ("hospital_beta", "Kiran Verma", "Hyderabad", "2026-12-18", "+91-98490-33333", "Rajesh Verma", "XXXX-3334-5678"),
                ],
            )
            conn.executemany(
                "INSERT INTO appointments (tenant_id, patient_id, dept_name, doctor_name, appt_date, status) VALUES (?, ?, ?, ?, ?, ?)",
                [
                    ("hospital_alpha", 1, "Cardiology", "Dr. Karthik Rao", "2026-12-22", "SCHEDULED"),
                    ("hospital_alpha", 2, "Orthopedics", "Dr. Meena Iyer", "2026-12-23", "CONFIRMED"),
                    ("hospital_beta", 3, "Neurology", "Dr. Vikram Sen", "2026-12-22", "SCHEDULED"),
                ],
            )
            conn.executemany(
                "INSERT INTO patient_medical_records (tenant_id, patient_id, diagnosis, treatment_plan, blood_group) VALUES (?, ?, ?, ?, ?)",
                [
                    ("hospital_alpha", 1, "Mild Arrhythmia", "Beta-blockers + 30d monitoring", "O+"),
                    ("hospital_alpha", 2, "ACL Tear", "Physiotherapy", "A+"),
                    ("hospital_beta", 3, "Chronic Migraine", "Preventive medication", "B+"),
                ],
            )
            conn.commit()
        return path
    finally:
        conn.close()
