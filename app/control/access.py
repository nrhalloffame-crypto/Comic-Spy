"""Database logins for people and services (migration 0004).

Each person and each service connects with its own login, which is a member of one or more
group roles. The database records that login on approvals and audit entries, so identity is
proven by the connection rather than typed into the CLI.

Run these with the owner/migration connection (MIGRATION_DATABASE_URL).
"""
from __future__ import annotations

import json
import re
import secrets

ROLES = {
    "reader": "cs_reader",
    "worker": "cs_worker",          # production and render workers
    "publisher": "cs_publisher",    # the isolated publisher
    "scheduler": "cs_scheduler",
    "operator": "cs_operator",
    "editor": "cs_editor",
}
_LOGIN = re.compile(r"^[a-z][a-z0-9_]{2,40}$")


def add_login(conn, login: str, roles: list[str], password: str | None = None) -> str:
    """Create (or update) a login with the given roles. Returns the password that was set."""
    from psycopg import sql

    if not _LOGIN.match(login):
        raise ValueError("login must be 3-41 chars: lowercase letters, digits, underscore; start with a letter")
    unknown = [r for r in roles if r not in ROLES]
    if unknown or not roles:
        raise ValueError(f"roles must be from {sorted(ROLES)}")
    password = password or secrets.token_urlsafe(24)
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (login,)).fetchone()
    verb = sql.SQL("ALTER") if exists else sql.SQL("CREATE")
    with conn.transaction():
        conn.execute(sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(verb, sql.Identifier(login),
                                                                 sql.Literal(password)))
        for r in roles:
            conn.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(ROLES[r]), sql.Identifier(login)))
        conn.execute("INSERT INTO audit_log (actor, action, entity, entity_id, detail) VALUES (%s, %s, %s, %s, %s::jsonb)",
                     ("owner", "access.grant", "login", login, json.dumps({"roles": sorted(roles)})))
    return password


def list_logins(conn) -> list[tuple[str, list[str]]]:
    return conn.execute(
        """SELECT m.rolname, array_agg(g.rolname ORDER BY g.rolname)
           FROM pg_auth_members am JOIN pg_roles g ON g.oid = am.roleid JOIN pg_roles m ON m.oid = am.member
           WHERE g.rolname LIKE 'cs\\_%' AND m.rolcanlogin
           GROUP BY m.rolname ORDER BY m.rolname""").fetchall()


def whoami(conn) -> tuple[str, list[str]]:
    user = conn.execute("SELECT session_user").fetchone()[0]
    roles = [k for k, r in ROLES.items()
             if conn.execute("SELECT pg_has_role(session_user, %s, 'MEMBER')", (r,)).fetchone()[0]]
    return user, roles
