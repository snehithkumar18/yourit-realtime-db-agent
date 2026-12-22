"""Bearer authentication (HS256 JWT + SHA-256 API keys) and CLI utilities."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Optional

import jwt
from fastapi import Header, HTTPException

from src.config import settings
from src.governance import TENANT_POLICIES


@dataclass(frozen=True)
class Principal:
    subject: str
    tenant_id: str


def _unauthorized(detail: str = "Invalid or missing credentials.") -> HTTPException:
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def validate_auth_config() -> None:
    """Fail fast at startup if auth is unconfigured or maps to an unknown tenant."""
    if not settings.jwt_secret and not settings.api_keys_json:
        raise RuntimeError(
            "Authentication is not configured: set JWT_SECRET and/or API_KEYS_JSON."
        )
    for key_hash, tid in settings.api_keys_json.items():
        if tid not in TENANT_POLICIES:
            raise RuntimeError(
                f"API_KEYS_JSON maps key hash '{key_hash[:8]}...' to unknown tenant '{tid}'."
            )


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

        sub = str(payload.get("sub", "")).strip()
        tid = str(payload.get("tenant_id", "")).strip()
        if not sub or tid not in TENANT_POLICIES:
            raise _unauthorized("JWT missing valid sub or authorized tenant_id.")
        return Principal(subject=sub, tenant_id=tid)

    # API key path: SHA-256 hash + constant-time comparison
    if not settings.api_keys_json:
        raise _unauthorized("API key authentication is not enabled.")

    candidate_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    matched_hash: Optional[str] = None
    matched_tenant: Optional[str] = None
    for stored_hash, tid in settings.api_keys_json.items():
        if hmac.compare_digest(candidate_hash, stored_hash):
            matched_hash = stored_hash
            matched_tenant = tid

    if not matched_tenant or matched_tenant not in TENANT_POLICIES or not matched_hash:
        raise _unauthorized("Invalid API key.")

    return Principal(subject=f"apikey:{matched_hash[:12]}", tenant_id=matched_tenant)


def require_principal(authorization: Optional[str] = Header(default=None)) -> Principal:
    """FastAPI dependency extracting and verifying the authenticated Principal."""
    if not authorization:
        raise _unauthorized("Missing Authorization header.")
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise _unauthorized("Authorization header must be 'Bearer <token>'.")
    return verify_bearer_token(parts[1].strip())


def _cli() -> None:
    parser = argparse.ArgumentParser(description="YourIT DB Agent Auth CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_key = sub.add_parser("gen-key", help="Generate a random API key and its SHA-256 hash")
    p_key.add_argument("tenant_id", choices=sorted(TENANT_POLICIES.keys()))

    p_jwt = sub.add_parser("mint-jwt", help="Mint an HS256 JWT for a tenant")
    p_jwt.add_argument("tenant_id", choices=sorted(TENANT_POLICIES.keys()))
    p_jwt.add_argument("--sub", default="auditor-user", help="JWT subject claim")
    p_jwt.add_argument("--ttl", type=int, default=3600, help="Token lifetime in seconds")

    args = parser.parse_args()
    if args.cmd == "gen-key":
        raw_key = f"yrk_{secrets.token_urlsafe(24)}"
        key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
        print(json.dumps({
            "tenant_id": args.tenant_id,
            "api_key": raw_key,
            "sha256_hash": key_hash,
            "API_KEYS_JSON_entry": {key_hash: args.tenant_id},
        }, indent=2))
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
