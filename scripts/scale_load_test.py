"""Task 7: Generate 3M patients + 3M bookings, verify index usage via EXPLAIN, and load test."""

from __future__ import annotations

import concurrent.futures
import sqlite3
import tempfile
import time
from pathlib import Path


def run_scale_benchmark(total_per_table: int = 3_000_000, concurrency: int = 8, num_queries: int = 200) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        dbp = Path(tmp) / "scale_3m.db"
        conn = sqlite3.connect(dbp)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=OFF;")
        conn.execute("PRAGMA temp_store=MEMORY;")
        conn.executescript(
            """
            CREATE TABLE patients (
                patient_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL,
                full_name TEXT NOT NULL,
                city TEXT NOT NULL
            );
            CREATE INDEX idx_scale_patients_tc ON patients(tenant_id, city);

            CREATE TABLE hotel_bookings (
                booking_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_id TEXT NOT NULL,
                city TEXT NOT NULL,
                status TEXT NOT NULL,
                nights INTEGER NOT NULL
            );
            CREATE INDEX idx_scale_bookings_tc ON hotel_bookings(tenant_id, city);
            """
        )

        t_seed = time.perf_counter()
        batch_size = 100_000
        tenants = ["hospital_alpha", "hospital_beta", "hospital_gamma"]
        cities = ["Chennai", "Mumbai", "Bangalore"]
        for start in range(0, total_per_table, batch_size):
            p_rows = [
                (tenants[i % 3], f"Patient_{i}", cities[i % 3])
                for i in range(start, min(start + batch_size, total_per_table))
            ]
            b_rows = [
                ("hotels_corp" if i % 2 == 0 else "other_corp", cities[i % 3], "CONFIRMED", (i % 5) + 1)
                for i in range(start, min(start + batch_size, total_per_table))
            ]
            conn.executemany("INSERT INTO patients (tenant_id, full_name, city) VALUES (?, ?, ?)", p_rows)
            conn.executemany("INSERT INTO hotel_bookings (tenant_id, city, status, nights) VALUES (?, ?, ?, ?)", b_rows)
            conn.commit()
        seed_s = time.perf_counter() - t_seed
        print(f"Seeded {total_per_table:,} patients + {total_per_table:,} bookings in {seed_s:.2f}s")

        # Verify EXPLAIN QUERY PLAN uses indexes
        plan_p = conn.execute(
            "EXPLAIN QUERY PLAN SELECT COUNT(*) FROM patients WHERE tenant_id = 'hospital_alpha' AND city = 'Chennai'"
        ).fetchall()
        plan_b = conn.execute(
            "EXPLAIN QUERY PLAN SELECT booking_id, status FROM hotel_bookings WHERE tenant_id = 'hotels_corp' AND city = 'Chennai' LIMIT 50"
        ).fetchall()
        print("EXPLAIN patients:", [tuple(r) for r in plan_p])
        print("EXPLAIN bookings:", [tuple(r) for r in plan_b])
        assert any("USING" in str(r) and "INDEX" in str(r) for r in plan_p), "patients query did not use index!"
        assert any("USING" in str(r) and "INDEX" in str(r) for r in plan_b), "bookings query did not use index!"
        conn.close()

        # Concurrent read-only load test
        latencies_ms = []
        errors = 0

        def _worker(idx: int) -> float:
            t0 = time.perf_counter()
            c = sqlite3.connect(f"file:{dbp}?mode=ro", uri=True, timeout=5.0)
            try:
                if idx % 2 == 0:
                    c.execute(
                        "SELECT booking_id, status FROM hotel_bookings WHERE tenant_id = 'hotels_corp' AND city = 'Chennai' LIMIT 50"
                    ).fetchall()
                else:
                    c.execute(
                        "SELECT patient_id, city FROM patients WHERE tenant_id = 'hospital_alpha' AND city = 'Chennai' LIMIT 50"
                    ).fetchall()
                return (time.perf_counter() - t0) * 1000.0
            finally:
                c.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
            futs = [ex.submit(_worker, i) for i in range(num_queries)]
            for f in concurrent.futures.as_completed(futs):
                try:
                    latencies_ms.append(f.result())
                except Exception:
                    errors += 1

        latencies_ms.sort()
        n = len(latencies_ms)
        p50 = latencies_ms[int(0.50 * n)]
        p95 = latencies_ms[int(0.95 * n)]
        p99 = latencies_ms[int(0.99 * n)]
        err_rate = errors / num_queries
        print(f"LOAD TEST ({num_queries} queries, concurrency={concurrency}): p50={p50:.2f}ms, p95={p95:.2f}ms, p99={p99:.2f}ms, error_rate={err_rate:.2%}")
        assert p95 < 3000.0 and err_rate == 0.0


if __name__ == "__main__":
    run_scale_benchmark()
