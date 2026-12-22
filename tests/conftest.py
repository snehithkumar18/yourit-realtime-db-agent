"""Pytest session setup: isolated temp DBs and test auth config before importing app."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

_TMP_DIR = Path(tempfile.mkdtemp(prefix="yourit_db_agent_tests_"))
TEST_API_KEY_HOTEL = "yrk_test_chennai_hotel_key_12345"
TEST_API_KEY_HOTEL_ADMIN = "yrk_test_chennai_hotel_admin_12345"
TEST_API_KEY_ALPHA = "yrk_test_hospital_alpha_key_67890"
TEST_API_KEY_ALPHA_ADMIN = "yrk_test_hospital_alpha_admin_67890"
TEST_JWT_SECRET = "test-super-secret-jwt-key-32bytes!"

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
