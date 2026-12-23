"""Zero-Trust AST SQL Validator & Multi-Tenant Scope Rewriter (powered by sqlglot)."""

from __future__ import annotations

import sqlglot
from sqlglot import exp

from src.config import settings
from src.governance import TenantPolicy, get_effective_blocked_columns

_ALLOWED_FUNCTIONS: set[str] = {
    "count",
    "sum",
    "avg",
    "min",
    "max",
    "lower",
    "upper",
    "round",
    "coalesce",
    "strftime",
    "length",
    "substr",
    "trim",
    "abs",
    "ifnull",
    "nullif",
}


def _is_tautology(node: exp.EQ) -> bool:
    """Detect simple tautologies like 1=1 or 'a'='a'."""
    left, right = node.this, node.expression
    if isinstance(left, exp.Literal) and isinstance(right, exp.Literal):
        return str(left.this) == str(right.this)
    return False


def validate_and_rewrite_sql(
    raw_sql: str,
    policy: TenantPolicy,
    live_schema: dict[str, list[str]],
    dialect: str = "sqlite",
) -> tuple[bool, str, str]:
    """
    Validate SQL via AST and deterministically inject tenant/scope filters + LIMIT.
    Blocks UNION, tautologies, SELECT *, unapproved functions, blocked tables/cols,
    and enforces scope on ALL joined tables using the active SQL dialect.
    """
    sql_text = (raw_sql or "").strip().rstrip(";")
    if not sql_text:
        return False, "", "Empty SQL generated."
    if "--" in sql_text or "/*" in sql_text:
        return False, "", "Security Violation: SQL comments are not permitted."

    try:
        statements = sqlglot.parse(sql_text, read=dialect)
    except Exception as exc:
        return False, "", f"SQL syntax error: {exc}"

    if len(statements) != 1 or statements[0] is None:
        return False, "", "Security Violation: Exactly one SELECT statement is permitted."

    stmt = statements[0]
    if not isinstance(stmt, exp.Select):
        return False, "", f"Security Violation: Only SELECT is allowed (got {type(stmt).__name__})."

    # Block UNION / INTERSECT / EXCEPT injection
    if list(stmt.find_all(exp.Union)) or list(stmt.find_all(exp.Intersect)) or list(stmt.find_all(exp.Except)):
        return False, "", "Security Violation: Set operations (UNION/INTERSECT/EXCEPT) are blocked."

    # Block literal tautologies (e.g. OR 1=1)
    for eq in stmt.find_all(exp.EQ):
        if _is_tautology(eq):
            return False, "", "Security Violation: Tautology predicates (e.g. 1=1) are blocked."

    # Block unapproved anonymous/arbitrary functions (e.g. pg_sleep)
    for fn in stmt.find_all(exp.Anonymous):
        fname = (fn.name or "").strip().lower()
        if fname not in _ALLOWED_FUNCTIONS:
            return False, "", f"Security Violation: Function '{fname}' is not on the allowlist."

    # 1. Check all referenced tables (including subqueries & JOINs) & verify scope columns
    required_scope_cols = {k.lower() for k in policy.forced_filters}
    referenced_tables: set[str] = set()
    for tbl in stmt.find_all(exp.Table):
        tname = (tbl.name or "").strip().lower()
        if not tname:
            continue
        referenced_tables.add(tname)
        if tname in policy.blocked_tables:
            return False, "", f"Access Denied: Table '{tname}' is restricted/sensitive."
        if tname not in live_schema:
            return False, "", f"Schema Drift: Table '{tname}' does not exist in the live database or is outside tenant scope."
        tbl_cols = {c.lower() for c in live_schema.get(tname, [])}
        non_site_req = required_scope_cols - {"establishment_id", "site_code"}
        if not non_site_req.issubset(tbl_cols):
            missing = sorted(non_site_req - tbl_cols)
            return False, "", f"Scope Violation: Table '{tname}' is missing required tenant scope columns ({', '.join(missing)})."
        if "establishment_id" in required_scope_cols or "site_code" in required_scope_cols:
            has_site_scope = (
                "establishment_id" in tbl_cols
                or "site_code" in tbl_cols
                or (tname == "establishments" and "id" in tbl_cols)
                or (tname in ("corrective_actions", "privacy_case_registry") and "incident_id" in tbl_cols)
                or (tname == "safety_training_records" and "employee_id" in tbl_cols)
            )
            if not has_site_scope:
                return False, "", f"Scope Violation: Table '{tname}' cannot be scoped to the active site."

    if not referenced_tables:
        return False, "", "Query must reference at least one authorized table."

    # 2. Block SELECT * (allow COUNT(*) only)
    for star in stmt.find_all(exp.Star):
        if not isinstance(star.parent, exp.Count):
            return False, "", "Security Violation: SELECT * is disabled; select explicit non-sensitive columns."

    # 3. Check all referenced columns against effective blocked columns & approved_columns allowlist
    effective_blocked = get_effective_blocked_columns(policy)
    allowed_cols_union: set[str] = set()
    for tname in referenced_tables:
        approved = policy.approved_columns.get(tname)
        if approved is not None:
            allowed_cols_union |= approved
        else:
            allowed_cols_union |= {c.lower() for c in live_schema.get(tname, [])}

    for col in stmt.find_all(exp.Column):
        cname = (col.name or "").strip().lower()
        if col.db:
            return False, "", f"Invalid SQL qualifier: 3-part column '{col.sql()}' is not allowed; use 'alias.{cname}' or '{cname}'."
        if cname in effective_blocked:
            return False, "", f"Access Denied: Column '{cname}' contains sensitive PII/PHI."
        if cname not in allowed_cols_union:
            return False, "", f"Access Denied: Column '{cname}' is not on the approved column allowlist."

    # 3b. Reject SQL functions/expressions wrapping sensitive (masked or redacted) columns
    sensitive_cols = {k.lower() for k in policy.masked_columns} | {
        c.lower() for c in policy.redacted_columns
    }
    if sensitive_cols:
        for fn in stmt.find_all((exp.Func, exp.Anonymous, exp.DPipe)):
            for inner_col in fn.find_all(exp.Column):
                cname = (inner_col.name or "").strip().lower()
                if cname in sensitive_cols:
                    return (
                        False,
                        "",
                        f"Security Violation: SQL functions/expressions are not permitted on sensitive column '{cname}'.",
                    )

    for sel in stmt.find_all(exp.Select):
        sel_tables = [t for t in sel.find_all(exp.Table) if t.name and t.find_ancestor(exp.Select) is sel]
        if not sel_tables:
            continue
        alias_map = {t.alias_or_name.lower(): t.name.lower() for t in sel_tables}
        for col in sel.find_all(exp.Column):
            if col.find_ancestor(exp.Select) is not sel:
                continue
            ctbl = (col.table or "").strip().lower()
            cname = (col.name or "").strip().lower()
            if ctbl:
                if ctbl not in alias_map:
                    return (
                        False,
                        "",
                        f"Invalid table/alias '{col.table}' in '{col.table}.{cname}': use only the table's alias (or exact unaliased table name) from FROM/JOIN.",
                    )
                real_tbl = alias_map[ctbl]
                real_cols = {c.lower() for c in live_schema.get(real_tbl, [])}
                if cname not in real_cols:
                    owners = [t for t, cols in live_schema.items() if cname in {c.lower() for c in cols}]
                    hint = f" Use '{owners[0]}.{cname}' instead." if owners else ""
                    return (
                        False,
                        "",
                        f"Invalid column reference: '{col.table}.{cname}' does not exist on table '{real_tbl}'.{hint}",
                    )

    # 4. Parenthesize existing WHERE (prevents OR bypass) & inject filters on ALL tables in every SELECT
    forced_keys = {k.lower() for k in policy.forced_filters}
    # 3b. Reject SQL functions/expressions wrapping sensitive (masked or redacted) columns
    sensitive_cols = {k.lower() for k in policy.masked_columns} | {
        c.lower() for c in policy.redacted_columns
    }
    if sensitive_cols:
        for fn in stmt.find_all((exp.Func, exp.Anonymous, exp.DPipe)):
            for inner_col in fn.find_all(exp.Column):
                cname = (inner_col.name or "").strip().lower()
                if cname in sensitive_cols:
                    return (
                        False,
                        "",
                        f"Security Violation: SQL functions/expressions are not permitted on sensitive column '{cname}'.",
                    )

    for sel in stmt.find_all(exp.Select):
        sel_tables = [t for t in sel.find_all(exp.Table) if t.name and t.find_ancestor(exp.Select) is sel]
        if not sel_tables:
            continue

        # Neutralize any LLM-written forced-filter predicates
        for eq in list(sel.find_all(exp.EQ)):
            if isinstance(eq.this, exp.Column) and (eq.this.name or "").lower() in forced_keys:
                if eq.find_ancestor(exp.Where) is not None:
                    eq.replace(exp.Boolean(this=True))

        # Wrap existing WHERE in parentheses so OR cannot bypass mandatory AND scope filters
        existing_where = sel.args.get("where")
        if existing_where is not None and existing_where.this is not None:
            existing_where.set("this", exp.Paren(this=existing_where.this))

        for tbl in sel_tables:
            tname = tbl.name.lower()
            alias = tbl.alias_or_name
            tbl_cols = {c.lower() for c in live_schema.get(tname, [])}
            est_id = policy.forced_filters.get("establishment_id")
            if est_id and tname == "establishments" and "id" in tbl_cols:
                sel.where(
                    exp.EQ(
                        this=exp.Column(this=exp.to_identifier("id"), table=exp.to_identifier(alias)),
                        expression=exp.Literal.string(est_id),
                    ),
                    copy=False,
                )
            elif est_id and tname in ("corrective_actions", "privacy_case_registry") and "incident_id" in tbl_cols:
                sub_sel = exp.select("id").from_("osha_incidents").where(
                    exp.EQ(
                        this=exp.Column(this=exp.to_identifier("establishment_id")),
                        expression=exp.Literal.string(est_id),
                    )
                )
                sel.where(
                    exp.In(
                        this=exp.Column(this=exp.to_identifier("incident_id"), table=exp.to_identifier(alias)),
                        query=exp.Subquery(this=sub_sel),
                    ),
                    copy=False,
                )
            elif est_id and tname == "safety_training_records" and "employee_id" in tbl_cols:
                sub_sel = exp.select("id").from_("employees").where(
                    exp.EQ(
                        this=exp.Column(this=exp.to_identifier("establishment_id")),
                        expression=exp.Literal.string(est_id),
                    )
                )
                sel.where(
                    exp.In(
                        this=exp.Column(this=exp.to_identifier("employee_id"), table=exp.to_identifier(alias)),
                        query=exp.Subquery(this=sub_sel),
                    ),
                    copy=False,
                )
            for col_name, col_val in policy.forced_filters.items():
                if col_name.lower() in tbl_cols:
                    cond = exp.EQ(
                        this=exp.Column(this=exp.to_identifier(col_name), table=exp.to_identifier(alias)),
                        expression=exp.Literal.string(col_val),
                    )
                    sel.where(cond, copy=False)

    # 5. Enforce mandatory LIMIT for 20-30L+ row scale protection
    existing_limit = stmt.args.get("limit")
    max_lim = settings.max_rows_limit
    if existing_limit is None:
        stmt.limit(max_lim, copy=False)
    else:
        try:
            val = int(existing_limit.expression.name)
            if val > max_lim:
                stmt.limit(max_lim, copy=False)
        except Exception:
            stmt.limit(max_lim, copy=False)

    return True, stmt.sql(dialect=dialect), "Validated and scope-locked."


def extract_result_source_columns(sql: str, dialect: str = "postgres") -> dict[str, str]:
    """Map each top-level output column/alias back to its underlying source column name."""
    if not sql or not sql.strip():
        return {}
    sql_dialect = "postgres" if dialect == "postgres" else "sqlite"
    try:
        stmt = sqlglot.parse_one(sql, read=sql_dialect)
    except Exception:
        return {}
    if not isinstance(stmt, exp.Select):
        return {}

    def _resolve_select(sel: exp.Select) -> dict[str, str]:
        sub_maps: dict[str, dict[str, str]] = {}
        for subq in sel.find_all(exp.Subquery):
            if subq.find_ancestor(exp.Select) is sel and isinstance(subq.this, exp.Select):
                alias = (subq.alias or "").strip().lower()
                if alias:
                    sub_maps[alias] = _resolve_select(subq.this)

        out: dict[str, str] = {}
        for expr in sel.expressions:
            out_name = (expr.alias_or_name or "").strip().lower()
            if not out_name:
                continue
            col = expr.this if isinstance(expr, exp.Alias) else expr
            if isinstance(col, exp.Column):
                cname = (col.name or "").strip().lower()
                ctbl = (col.table or "").strip().lower()
                if ctbl and ctbl in sub_maps and cname in sub_maps[ctbl]:
                    out[out_name] = sub_maps[ctbl][cname]
                else:
                    out[out_name] = cname
        return out

    return _resolve_select(stmt)
