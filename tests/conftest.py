"""Pytest session setup: isolated temp DBs and test auth config before importing app."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import tempfile
from pathlib import Path

_TMP_DIR = Path(tempfile.mkdtemp(prefix="yourit_db_agent_tests_"))
TEST_API_KEY_HOTEL = f"yrk_test_{secrets.token_hex(8)}"
TEST_API_KEY_HOTEL_ADMIN = f"yrk_test_{secrets.token_hex(8)}"
TEST_API_KEY_ALPHA = f"yrk_test_{secrets.token_hex(8)}"
TEST_API_KEY_ALPHA_ADMIN = f"yrk_test_{secrets.token_hex(8)}"
TEST_JWT_SECRET = f"test-jwt-secret-{secrets.token_hex(16)}"

os.environ["DATABASE_URL"] = ""
os.environ["PG_REDACTOR_URL"] = ""
os.environ["REALTIME_DB_PATH"] = str(_TMP_DIR / "enterprise_test.db")
os.environ["AUDIT_DB_PATH"] = str(_TMP_DIR / "audit_test.db")
os.environ["API_KEYS_JSON"] = json.dumps(
    {
        hashlib.sha256(TEST_API_KEY_HOTEL.encode("utf-8")).hexdigest(): "chennai_hotels",
        hashlib.sha256(TEST_API_KEY_HOTEL_ADMIN.encode("utf-8")).hexdigest(): "chennai_hotels:admin",
        hashlib.sha256(TEST_API_KEY_ALPHA.encode("utf-8")).hexdigest(): "hospital_alpha",
        hashlib.sha256(TEST_API_KEY_ALPHA_ADMIN.encode("utf-8")).hexdigest(): "hospital_alpha:admin",
    }
)
os.environ["JWT_SECRET"] = TEST_JWT_SECRET
os.environ["JWT_AUDIENCE"] = "yourit-db-agent"
os.environ["DEMO_MODE"] = "false"
os.environ["DB_CONSOLE_ENABLED"] = "true"
