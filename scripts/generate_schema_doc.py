"""Generate docs/SCHEMA_AND_POLICIES.md deterministically from code (with --check for CI)."""

from __future__ import annotations

import argparse
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.db_setup import init_enterprise_db
from src.governance import (
    GLOBAL_BLOCKED_COLUMNS,
    SENSITIVE_TERMS_GLOBAL,
    TENANT_POLICIES,
    get_effective_blocked_columns,
)


def render_doc() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        dbp = Path(tmp) / "schema_gen.db"
        init_enterprise_db(str(dbp))
        conn = sqlite3.connect(dbp)
        try:
            tables = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()
            ]
            table_cols = {
                t: [r[1] for r in conn.execute(f'PRAGMA table_info("{t}")').fetchall()]
                for t in tables
            }
        finally:
            conn.close()

    lines = [
        "# Database Schema, Tenant Scope, and PII/PHI Policy Matrix",
        "",
        "> **Auto-generated** from `src/db_setup.py` and `src/governance.py` via `python scripts/generate_schema_doc.py`.",
        "",
        "## 1. Tables & Columns",
        "",
        "| Table | Columns | Global-Blocked PII/PHI Columns Present |",
        "|---|---|---|",
    ]
    for tbl, cols in table_cols.items():
        pii = [c for c in cols if c.lower() in GLOBAL_BLOCKED_COLUMNS]
        cols_fmt = ", ".join(f"`{c}`" for c in cols)
        pii_fmt = ", ".join(f"`{c}`" for c in pii) if pii else "None"
        lines.append(f"| `{tbl}` | {cols_fmt} | {pii_fmt} |")

    lines.extend(
        [
            "",
            "## 2. Per-Tenant Access & Restriction Matrix",
            "",
            "| Tenant ID | Allowed Tables | Domain Prefixes | Blocked Tables | Effective Blocked Columns | Forced Row Filters |",
            "|---|---|---|---|---|---|",
        ]
    )
    for tid, p in TENANT_POLICIES.items():
        allowed = ", ".join(f"`{t}`" for t in sorted(p.allowed_tables))
        prefixes = ", ".join(f"`{x}`" for x in p.domain_prefixes)
        blocked_t = ", ".join(f"`{t}`" for t in sorted(p.blocked_tables))
        blocked_c = ", ".join(f"`{c}`" for c in sorted(get_effective_blocked_columns(p)))
        forced = ", ".join(f"`{k}={v}`" for k, v in p.forced_filters.items())
        lines.append(f"| `{tid}` | {allowed} | {prefixes} | {blocked_t} | {blocked_c} | {forced} |")

    lines.extend(
        [
            "",
            "## 3. Global Sensitive Gatekeeper Terms (`SENSITIVE_TERMS_GLOBAL`)",
            "",
            ", ".join(f"`{t.strip()}`" for t in SENSITIVE_TERMS_GLOBAL),
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Exit non-zero if committed doc is out of date")
    args = parser.parse_args()

    target = ROOT / "docs" / "SCHEMA_AND_POLICIES.md"
    rendered = render_doc()
    if args.check:
        current = target.read_text(encoding="utf-8") if target.exists() else ""
        if current != rendered:
            print("ERROR: docs/SCHEMA_AND_POLICIES.md is out of date. Run: python scripts/generate_schema_doc.py")
            raise SystemExit(1)
        print("OK: docs/SCHEMA_AND_POLICIES.md is in sync with code.")
    else:
        target.write_text(rendered, encoding="utf-8")
        print(f"Generated {target}")


if __name__ == "__main__":
    main()
