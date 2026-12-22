"""Bearer authentication (HS256 JWT + SHA-256 API keys with expiry & revocation)."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import jwt
from fastapi import Header, HTTPException

from src.config import settings
from src.governance import TENANT_POLICIES

_KEY_STORE_CACHE: Tuple[float, List[Dict[str, Any]]] = (0.0, [])
_KEY_STORE_TTL_S = 15.0


@dataclass(frozen=True)
class Principal:
    subject: str
    tenant_id: str
    role: str = "query"


def invalidate_key_store_cache() -> None:
    global _KEY_STORE_CACHE
    _KEY_STORE_CACHE = (0.0, [])


def _load_key_store() -> List[Dict[str, Any]]:
    global _KEY_STORE_CACHE
    now = time.monotonic()
    if (now - _KEY_STORE_CACHE[0]) < _KEY_STORE_TTL_S:
        return _KEY_STORE_CACHE[1]
    path = Path(settings.api_key_store_path)
    records: List[Dict[str, Any]] = []
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            records = raw
    _KEY_STORE_CACHE = (now, records)
    return records


def _save_key_store(records: List[Dict[str, Any]]) -> None:
    path = Path(settings.api_key_store_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, indent=2), encoding="utf-8")
    invalidate_key_store_cache()


def revoke_key(key_id: str) -> bool:
    """Mark a key_id as revoked in the key store without requiring a restart."""
    records = _load_key_store()
    found = False
    for r in records:
        if r.get("key_id") == key_id:
            r["revoked"] = True
            found = True
    if found:
        _save_key_store(records)
    return found


def _unauthorized(detail: str = "Invalid or missing credentials.") -> HTTPException:
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def validate_auth_config() -> None:
    """Fail fast at startup if auth is unconfigured or maps to an unknown tenant."""
    store = _load_key_store()
    if not settings.jwt_secret and not settings.api_keys_json and not store:
        raise RuntimeError(
            "Authentication is not configured: set JWT_SECRET, API_KEYS_JSON, or API_KEY_STORE_PATH."
        )
    for key_hash, raw_val in settings.api_keys_json.items():
        tid = raw_val.split(":", 1)[0]
        if tid not in TENANT_POLICIES:
            raise RuntimeError(
                f"API_KEYS_JSON maps key hash '{key_hash[:8]}...' to unknown tenant '{tid}'."
            )
    for rec in store:
        tid = rec.get("tenant_id", "")
        if tid not in TENANT_POLICIES:
            raise RuntimeError(f"Key store maps '{rec.get('key_id')}' to unknown tenant '{tid}'.")


def verify_bearer_token(token: str) -> Principal:
    """Verify a Bearer token (HS256 JWT if 2 dots, otherwise SHA-256 API key)."""
    if not token:
        raise _unauthorized("Missing bearer token.")

    if token.count(".") == 2:
        if not settings.jwt_secret:
            raise _unauthorized("JWT authentication is not enabled.")
        try:
            payload = jwt.decode(
                token,
                settings.jwt_secret,
                algorithms=["HS256"],
                audience=settings.jwt_audience,
                options={"require": ["exp", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise _unauthorized(f"Invalid JWT: {exc}") from exc

        now = time.time()
        iat = payload.get("iat")
        exp = payload.get("exp")
        if iat is not None and float(iat) > (now + 60):
            raise _unauthorized("JWT iat is in the future.")
        if exp is not None and (float(exp) - float(iat or now)) > settings.jwt_max_ttl_s:
            raise _unauthorized("JWT exceeds maximum allowed lifetime.")

        sub = str(payload.get("sub", "")).strip()
        tid = str(payload.get("tenant_id", "")).strip()
        role = str(payload.get("role", "query")).strip().lower() or "query"
        if not sub or tid not in TENANT_POLICIES:
            raise _unauthorized("JWT missing valid sub or authorized tenant_id.")
        return Principal(subject=sub, tenant_id=tid, role=role)

    # API key path: check key store (with expiry & revocation) and API_KEYS_JSON
    candidate_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now_dt = datetime.now(timezone.utc)

    for rec in _load_key_store():
        stored_hash = str(rec.get("key_hash", "")).lower()
        if stored_hash and hmac.compare_digest(candidate_hash, stored_hash):
            if rec.get("revoked", False):
                raise _unauthorized("API key has been revoked.")
            exp_str = rec.get("expires_at")
            if exp_str:
                exp_dt = datetime.fromisoformat(exp_str)
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if now_dt >= exp_dt:
                    raise _unauthorized("API key has expired.")
            tid = str(rec.get("tenant_id", ""))
            role = str(rec.get("role", "query")).strip().lower() or "query"
            if tid not in TENANT_POLICIES:
                raise _unauthorized("Invalid tenant for API key.")
            return Principal(subject=f"key:{rec.get('key_id', stored_hash[:12])}", tenant_id=tid, role=role)

    matched_hash: Optional[str] = None
    matched_tenant: Optional[str] = None
    matched_role: str = "query"
    for stored_hash, raw_val in settings.api_keys_json.items():
        if hmac.compare_digest(candidate_hash, stored_hash):
            matched_hash = stored_hash
            if ":" in raw_val:
                matched_tenant, matched_role = raw_val.split(":", 1)
                matched_role = matched_role.strip().lower() or "query"
            else:
                matched_tenant = raw_val

    if not matched_tenant or matched_tenant not in TENANT_POLICIES or not matched_hash:
        raise _unauthorized("Invalid API key.")

    return Principal(subject=f"apikey:{matched_hash[:12]}", tenant_id=matched_tenant, role=matched_role)


def require_principal(authorization: Optional[str] = Header(default=None)) -> Principal:
    """FastAPI dependency extracting and verifying the authenticated Principal."""
    if not authorization:
        raise _unauthorized("Missing Authorization header.")
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise _unauthorized("Authorization header must be 'Bearer <token>'.")
    return verify_bearer_token(parts[1].strip())


def require_admin_principal(authorization: Optional[str] = Header(default=None)) -> Principal:
    """FastAPI dependency requiring an authenticated Principal with admin role."""
    principal = require_principal(authorization)
    if principal.role != "admin":
        raise HTTPException(status_code=403, detail="Admin role required for DB write console.")
    return principal


def _cli() -> None:
    parser = argparse.ArgumentParser(description="YourIT DB Agent Auth CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_key = sub.add_parser("gen-key", help="Generate a random API key and its SHA-256 hash")
    p_key.add_argument("tenant_id", choices=sorted(TENANT_POLICIES.keys()))
    p_key.add_argument("--ttl-days", type=int, default=90)
    p_key.add_argument("--save", action="store_true", help="Persist hash metadata to API_KEY_STORE_PATH")

    p_rev = sub.add_parser("revoke-key", help="Revoke an API key by key_id")
    p_rev.add_argument("key_id")

    p_jwt = sub.add_parser("mint-jwt", help="Mint an HS256 JWT for a tenant")
    p_jwt.add_argument("tenant_id", choices=sorted(TENANT_POLICIES.keys()))
    p_jwt.add_argument("--sub", default="auditor-user", help="JWT subject claim")
    p_jwt.add_argument("--ttl", type=int, default=3600, help="Token lifetime in seconds")

    args = parser.parse_args()
    if args.cmd == "gen-key":
        raw_key = f"yrk_{secrets.token_urlsafe(24)}"
        key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
        key_id = f"kid_{secrets.token_hex(4)}"
        now_dt = datetime.now(timezone.utc)
        rec = {
            "key_id": key_id,
            "key_hash": key_hash,
            "tenant_id": args.tenant_id,
            "created_at": now_dt.isoformat(),
            "expires_at": (now_dt + timedelta(days=args.ttl_days)).isoformat(),
            "revoked": False,
        }
        if args.save:
            records = _load_key_store()
            records.append(rec)
            _save_key_store(records)
        print(json.dumps({"api_key": raw_key, **rec}, indent=2))
    elif args.cmd == "revoke-key":
        ok = revoke_key(args.key_id)
        if not ok:
            raise SystemExit(f"Key ID not found: {args.key_id}")
        print(f"Revoked {args.key_id}")
    elif args.cmd == "mint-jwt":
        if not settings.jwt_secret:
            raise SystemExit("Set JWT_SECRET in environment or .env before minting JWTs.")
        now = int(time.time())
        token = jwt.encode(
            {
                "sub": args.sub,
                "tenant_id": args.tenant_id,
                "aud": settings.jwt_audience,
                "iat": now,
                "exp": now + args.ttl,
            },
            settings.jwt_secret,
            algorithm="HS256",
        )
        print(token)


if __name__ == "__main__":
    _cli()
