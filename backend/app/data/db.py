"""Dual-backend persistence layer: PostgreSQL + PostGIS (Supabase/Neon) or local SQLite fallback.

Supports:
  - snapshots, sources, hazard_reports (with submitted_by), moderation_events (with reviewer_id)
  - user_profiles (RBAC roles: user | moderator | admin — default 'user')
  - emergency_contacts (owner-scoped)
  - saved_locations (owner-scoped)
"""

from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("saferoute.db")


class SQLiteDatabase:
    backend = "sqlite"

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS snapshots (
                    id TEXT PRIMARY KEY,
                    graph_version TEXT NOT NULL,
                    evidence_version TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    model_version TEXT NOT NULL,
                    data_mode TEXT NOT NULL,
                    is_synthetic INTEGER NOT NULL,
                    verified_reports_merged INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS sources (
                    id TEXT PRIMARY KEY,
                    provider TEXT NOT NULL,
                    license TEXT NOT NULL,
                    resolution TEXT NOT NULL,
                    retrieved_at TEXT NOT NULL,
                    reliability REAL NOT NULL,
                    provenance_url TEXT NOT NULL,
                    is_synthetic INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_profiles (
                    id TEXT PRIMARY KEY,
                    display_name TEXT,
                    role TEXT NOT NULL DEFAULT 'user'
                        CHECK (role IN ('user', 'moderator', 'admin')),
                    preferred_mode TEXT NOT NULL DEFAULT 'drive'
                        CHECK (preferred_mode IN ('drive', 'two_wheeler', 'walk')),
                    preferred_lang TEXT NOT NULL DEFAULT 'en'
                        CHECK (preferred_lang IN ('en', 'mr', 'hi')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS emergency_contacts (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    relationship TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_emergency_contacts_user ON emergency_contacts (user_id);

                CREATE TABLE IF NOT EXISTS saved_locations (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    label TEXT NOT NULL,
                    lat REAL NOT NULL,
                    lon REAL NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_saved_locations_user ON saved_locations (user_id);

                CREATE TABLE IF NOT EXISTS hazard_reports (
                    id TEXT PRIMARY KEY,
                    type TEXT NOT NULL,
                    edge_id TEXT,
                    lat REAL,
                    lon REAL,
                    note TEXT,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending_review',
                    duplicate_of TEXT,
                    reviewer_note TEXT,
                    reviewed_at TEXT,
                    submitted_by TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_reports_edge_type
                    ON hazard_reports (edge_id, type, status);

                CREATE TABLE IF NOT EXISTS moderation_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    report_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    reviewer_note TEXT,
                    reviewer_id TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )
            # Safe additive migrations for existing SQLite DBs
            report_cols = {r["name"] for r in conn.execute("PRAGMA table_info(hazard_reports)").fetchall()}
            for col in ("reviewer_note", "reviewed_at", "submitted_by"):
                if col not in report_cols:
                    conn.execute(f"ALTER TABLE hazard_reports ADD COLUMN {col} TEXT")

            mod_cols = {r["name"] for r in conn.execute("PRAGMA table_info(moderation_events)").fetchall()}
            if "reviewer_id" not in mod_cols:
                conn.execute("ALTER TABLE moderation_events ADD COLUMN reviewer_id TEXT")

            snap_cols = {r["name"] for r in conn.execute("PRAGMA table_info(snapshots)").fetchall()}
            if "verified_reports_merged" not in snap_cols:
                conn.execute(
                    "ALTER TABLE snapshots ADD COLUMN verified_reports_merged INTEGER NOT NULL DEFAULT 0"
                )

    def sync_snapshot_metadata(
        self,
        snapshot: dict[str, Any],
        sources: list[dict[str, Any]],
        verified_reports_merged: int = 0,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO snapshots (
                    id, graph_version, evidence_version, created_at, model_version,
                    data_mode, is_synthetic, verified_reports_merged
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    graph_version=excluded.graph_version,
                    evidence_version=excluded.evidence_version,
                    model_version=excluded.model_version,
                    data_mode=excluded.data_mode,
                    is_synthetic=excluded.is_synthetic,
                    verified_reports_merged=excluded.verified_reports_merged
                """,
                (
                    snapshot["id"],
                    snapshot["graph_version"],
                    snapshot["evidence_version"],
                    snapshot["created_at"],
                    snapshot["model_version"],
                    snapshot.get("data_mode", "demo" if snapshot.get("is_synthetic", True) else "observed"),
                    1 if snapshot.get("is_synthetic", True) else 0,
                    int(verified_reports_merged),
                ),
            )
            for src in sources:
                conn.execute(
                    """
                    INSERT INTO sources (id, provider, license, resolution, retrieved_at, reliability, provenance_url, is_synthetic)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        provider=excluded.provider,
                        license=excluded.license,
                        resolution=excluded.resolution,
                        retrieved_at=excluded.retrieved_at,
                        reliability=excluded.reliability,
                        provenance_url=excluded.provenance_url,
                        is_synthetic=excluded.is_synthetic
                    """,
                    (
                        src["id"],
                        src["provider"],
                        src["license"],
                        src["resolution"],
                        src["retrieved_at"],
                        float(src["reliability"]),
                        src["provenance_url"],
                        1 if src.get("is_synthetic", True) else 0,
                    ),
                )

    # ---- User Profiles (RBAC) ----
    def ensure_user_profile(self, user_id: str, display_name: str | None = None) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM user_profiles WHERE id = ?", (user_id,)).fetchone()
            if existing:
                return dict(existing)
            clean_name = (display_name or "").strip()[:80] or None
            conn.execute(
                """
                INSERT INTO user_profiles (id, display_name, role, preferred_mode, preferred_lang, created_at, updated_at)
                VALUES (?, ?, 'user', 'drive', 'en', ?, ?)
                """,
                (user_id, clean_name, now, now),
            )
            row = conn.execute("SELECT * FROM user_profiles WHERE id = ?", (user_id,)).fetchone()
            return dict(row)

    def get_user_profile(self, user_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM user_profiles WHERE id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def update_user_profile(
        self,
        user_id: str,
        *,
        display_name: str | None = None,
        preferred_mode: str | None = None,
        preferred_lang: str | None = None,
    ) -> dict[str, Any]:
        # Intentionally CANNOT modify `role` via this method (anti-privilege-escalation).
        profile = self.ensure_user_profile(user_id)
        now = datetime.now(timezone.utc).isoformat()
        new_name = profile["display_name"] if display_name is None else display_name.strip()[:80]
        new_mode = preferred_mode or profile["preferred_mode"]
        new_lang = preferred_lang or profile["preferred_lang"]
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE user_profiles
                SET display_name = ?, preferred_mode = ?, preferred_lang = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_name, new_mode, new_lang, now, user_id),
            )
            row = conn.execute("SELECT * FROM user_profiles WHERE id = ?", (user_id,)).fetchone()
            return dict(row)

    def set_user_role_internal(self, user_id: str, role: str) -> dict[str, Any]:
        """Server-side / admin-test helper only — never bound to any public endpoint."""
        if role not in ("user", "moderator", "admin"):
            raise ValueError(f"Invalid role: {role}")
        self.ensure_user_profile(user_id)
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("UPDATE user_profiles SET role = ?, updated_at = ? WHERE id = ?", (role, now, user_id))
            row = conn.execute("SELECT * FROM user_profiles WHERE id = ?", (user_id,)).fetchone()
            return dict(row)

    # ---- Emergency Contacts (strict owner-scoped) ----
    def list_emergency_contacts(self, user_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, user_id, name, phone, relationship, created_at FROM emergency_contacts WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_emergency_contact(
        self, user_id: str, name: str, phone: str, relationship: str | None = None
    ) -> dict[str, Any]:
        self.ensure_user_profile(user_id)
        cid = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO emergency_contacts (id, user_id, name, phone, relationship, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (cid, user_id, name.strip()[:80], phone.strip()[:24], relationship.strip()[:40] if relationship else None, now),
            )
            row = conn.execute("SELECT * FROM emergency_contacts WHERE id = ? AND user_id = ?", (cid, user_id)).fetchone()
            return dict(row)

    def delete_emergency_contact(self, user_id: str, contact_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM emergency_contacts WHERE id = ? AND user_id = ?", (contact_id, user_id)
            )
            return cur.rowcount > 0

    # ---- Saved Locations (strict owner-scoped) ----
    def list_saved_locations(self, user_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, user_id, label, lat, lon, created_at FROM saved_locations WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_saved_location(self, user_id: str, label: str, lat: float, lon: float) -> dict[str, Any]:
        self.ensure_user_profile(user_id)
        lid = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO saved_locations (id, user_id, label, lat, lon, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (lid, user_id, label.strip()[:80], float(lat), float(lon), now),
            )
            row = conn.execute("SELECT * FROM saved_locations WHERE id = ? AND user_id = ?", (lid, user_id)).fetchone()
            return dict(row)

    def delete_saved_location(self, user_id: str, location_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM saved_locations WHERE id = ? AND user_id = ?", (location_id, user_id)
            )
            return cur.rowcount > 0

    # ---- Hazard Reports & Moderation ----
    def find_recent_duplicate_report(
        self,
        hazard_type: str,
        edge_id: str | None,
        lat: float | None,
        lon: float | None,
        window_hours: int = 24,
    ) -> str | None:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=window_hours)).isoformat()
        with self._connect() as conn:
            if edge_id:
                row = conn.execute(
                    """
                    SELECT id FROM hazard_reports
                    WHERE type = ? AND edge_id = ? AND status IN ('pending_review', 'approved') AND created_at >= ?
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (hazard_type, edge_id, cutoff),
                ).fetchone()
                if row:
                    return str(row["id"])
            if lat is not None and lon is not None:
                row = conn.execute(
                    """
                    SELECT id FROM hazard_reports
                    WHERE type = ?
                      AND lat IS NOT NULL AND lon IS NOT NULL
                      AND ABS(lat - ?) < 0.0012
                      AND ABS(lon - ?) < 0.0012
                      AND status IN ('pending_review', 'approved')
                      AND created_at >= ?
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (hazard_type, lat, lon, cutoff),
                ).fetchone()
                if row:
                    return str(row["id"])
        return None

    def insert_report(self, record: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO hazard_reports (
                    id, type, edge_id, lat, lon, note, created_at, expires_at, status, duplicate_of, submitted_by
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["id"],
                    record["type"],
                    record.get("edge_id"),
                    record.get("lat"),
                    record.get("lon"),
                    record.get("note"),
                    record["created_at"],
                    record["expires_at"],
                    record["status"],
                    record.get("duplicate_of"),
                    record.get("submitted_by"),
                ),
            )

    def list_reports(self, status: str | None = "pending_review", limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status and status != "all":
                rows = conn.execute(
                    """
                    SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                           status, duplicate_of, reviewer_note, reviewed_at, submitted_by
                    FROM hazard_reports
                    WHERE status = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                           status, duplicate_of, reviewer_note, reviewed_at, submitted_by
                    FROM hazard_reports
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def list_user_reports(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                       status, duplicate_of, reviewer_note, reviewed_at, submitted_by
                FROM hazard_reports
                WHERE submitted_by = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_pending_reports(self, limit: int = 25) -> list[dict[str, Any]]:
        return self.list_reports(status="pending_review", limit=limit)

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                       status, duplicate_of, reviewer_note, reviewed_at, submitted_by
                FROM hazard_reports
                WHERE id = ?
                """,
                (report_id,),
            ).fetchone()
            return dict(row) if row else None

    def review_report(
        self,
        report_id: str,
        action: str,
        new_status: str,
        reviewer_note: str | None = None,
        expires_at: str | None = None,
        reviewer_id: str | None = None,
    ) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            existing = conn.execute("SELECT id, expires_at FROM hazard_reports WHERE id = ?", (report_id,)).fetchone()
            if not existing:
                return None
            final_expires = expires_at or existing["expires_at"]
            conn.execute(
                """
                UPDATE hazard_reports
                SET status = ?, reviewer_note = ?, reviewed_at = ?, expires_at = ?
                WHERE id = ?
                """,
                (new_status, reviewer_note, now, final_expires, report_id),
            )
            conn.execute(
                """
                INSERT INTO moderation_events (report_id, action, reviewer_note, reviewer_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (report_id, action, reviewer_note, reviewer_id, now),
            )
        return self.get_report(report_id)

    def list_approved_active_reports(self) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                       status, duplicate_of, reviewer_note, reviewed_at, submitted_by
                FROM hazard_reports
                WHERE status = 'approved' AND expires_at >= ?
                ORDER BY reviewed_at DESC
                """,
                (now,),
            ).fetchall()
            return [dict(r) for r in rows]


class PostgresPostGISDatabase:
    """Supabase / Neon PostgreSQL + PostGIS repository implementation."""

    backend = "postgres_postgis"

    def __init__(self, database_url: str, *, auto_run_migrations: bool = True) -> None:
        import psycopg
        from psycopg.rows import dict_row

        self._psycopg = psycopg
        self._dict_row = dict_row
        self.database_url = database_url
        self.dialect = "postgres"
        self.has_supabase_auth_schema = False
        self._inspect_and_init_schema(auto_run_migrations=auto_run_migrations)

    def _connect(self):
        return self._psycopg.connect(self.database_url, row_factory=self._dict_row)

    def _inspect_and_init_schema(self, *, auto_run_migrations: bool = True) -> None:
        """Inspect Postgres dialect & Supabase auth schema; never silently fall back to mock data."""
        mig_dir = Path(__file__).resolve().parents[2] / "migrations"
        with self._connect() as conn:
            row = conn.execute(
                "SELECT (to_regclass('auth.users') IS NOT NULL) AS has_auth_users"
            ).fetchone()
            self.has_supabase_auth_schema = bool(row and row.get("has_auth_users"))
            self.dialect = "supabase_postgres" if self.has_supabase_auth_schema else "generic_postgres"

            if not auto_run_migrations:
                logger.info(
                    "Connected to %s (AUTO_RUN_MIGRATIONS=false; skipping schema bootstrap).",
                    self.dialect,
                )
                return

            p001 = mig_dir / "001_postgis_hazard_reports.sql"
            if p001.exists():
                conn.execute(p001.read_text(encoding="utf-8"))

            if self.has_supabase_auth_schema:
                p002 = mig_dir / "002_users_and_roles.sql"
                if p002.exists():
                    conn.execute(p002.read_text(encoding="utf-8"))
                logger.info("Connected to Supabase PostgreSQL + PostGIS; migrations 001 & 002 verified.")
            else:
                logger.warning(
                    "Connected to generic PostgreSQL (no auth.users schema detected). "
                    "Applied 001_postgis_hazard_reports.sql only; skipped Supabase-specific 002_users_and_roles.sql."
                )
            conn.commit()

    def _serialize_row(self, row: dict[str, Any]) -> dict[str, Any]:
        out = dict(row)
        for col in ("id", "user_id", "submitted_by", "reviewer_id"):
            if out.get(col) is not None:
                out[col] = str(out[col])
        for ts_col in ("created_at", "expires_at", "reviewed_at", "updated_at"):
            val = out.get(ts_col)
            if isinstance(val, datetime):
                out[ts_col] = val.isoformat()
        return out

    def sync_snapshot_metadata(
        self,
        snapshot: dict[str, Any],
        sources: list[dict[str, Any]],
        verified_reports_merged: int = 0,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO snapshots (
                    id, graph_version, evidence_version, created_at, model_version,
                    data_mode, is_synthetic, verified_reports_merged
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT(id) DO UPDATE SET
                    graph_version=EXCLUDED.graph_version,
                    evidence_version=EXCLUDED.evidence_version,
                    model_version=EXCLUDED.model_version,
                    data_mode=EXCLUDED.data_mode,
                    is_synthetic=EXCLUDED.is_synthetic,
                    verified_reports_merged=EXCLUDED.verified_reports_merged
                """,
                (
                    snapshot["id"],
                    snapshot["graph_version"],
                    snapshot["evidence_version"],
                    snapshot["created_at"],
                    snapshot["model_version"],
                    snapshot.get("data_mode", "demo" if snapshot.get("is_synthetic", True) else "observed"),
                    bool(snapshot.get("is_synthetic", True)),
                    int(verified_reports_merged),
                ),
            )
            for src in sources:
                conn.execute(
                    """
                    INSERT INTO sources (id, provider, license, resolution, retrieved_at, reliability, provenance_url, is_synthetic)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT(id) DO UPDATE SET
                        provider=EXCLUDED.provider,
                        license=EXCLUDED.license,
                        resolution=EXCLUDED.resolution,
                        retrieved_at=EXCLUDED.retrieved_at,
                        reliability=EXCLUDED.reliability,
                        provenance_url=EXCLUDED.provenance_url,
                        is_synthetic=EXCLUDED.is_synthetic
                    """,
                    (
                        src["id"],
                        src["provider"],
                        src["license"],
                        src["resolution"],
                        src["retrieved_at"],
                        float(src["reliability"]),
                        src["provenance_url"],
                        bool(src.get("is_synthetic", True)),
                    ),
                )
            conn.commit()

    def ensure_user_profile(self, user_id: str, display_name: str | None = None) -> dict[str, Any]:
        clean_name = (display_name or "").strip()[:80] or None
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO public.user_profiles (id, display_name, role)
                VALUES (%s, %s, 'user')
                ON CONFLICT (id) DO NOTHING
                """,
                (user_id, clean_name),
            )
            row = conn.execute("SELECT * FROM public.user_profiles WHERE id = %s", (user_id,)).fetchone()
            conn.commit()
            return self._serialize_row(row)

    def get_user_profile(self, user_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM public.user_profiles WHERE id = %s", (user_id,)).fetchone()
            return self._serialize_row(row) if row else None

    def update_user_profile(
        self,
        user_id: str,
        *,
        display_name: str | None = None,
        preferred_mode: str | None = None,
        preferred_lang: str | None = None,
    ) -> dict[str, Any]:
        profile = self.ensure_user_profile(user_id)
        new_name = profile["display_name"] if display_name is None else display_name.strip()[:80]
        new_mode = preferred_mode or profile["preferred_mode"]
        new_lang = preferred_lang or profile["preferred_lang"]
        with self._connect() as conn:
            row = conn.execute(
                """
                UPDATE public.user_profiles
                SET display_name = %s, preferred_mode = %s, preferred_lang = %s, updated_at = NOW()
                WHERE id = %s
                RETURNING *
                """,
                (new_name, new_mode, new_lang, user_id),
            ).fetchone()
            conn.commit()
            return self._serialize_row(row)

    def list_emergency_contacts(self, user_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, user_id, name, phone, relationship, created_at FROM public.emergency_contacts WHERE user_id = %s ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            return [self._serialize_row(r) for r in rows]

    def add_emergency_contact(
        self, user_id: str, name: str, phone: str, relationship: str | None = None
    ) -> dict[str, Any]:
        self.ensure_user_profile(user_id)
        with self._connect() as conn:
            row = conn.execute(
                """
                INSERT INTO public.emergency_contacts (user_id, name, phone, relationship)
                VALUES (%s, %s, %s, %s)
                RETURNING *
                """,
                (user_id, name.strip()[:80], phone.strip()[:24], relationship.strip()[:40] if relationship else None),
            ).fetchone()
            conn.commit()
            return self._serialize_row(row)

    def delete_emergency_contact(self, user_id: str, contact_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM public.emergency_contacts WHERE id = %s AND user_id = %s",
                (contact_id, user_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def list_saved_locations(self, user_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, user_id, label, lat, lon, created_at FROM public.saved_locations WHERE user_id = %s ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            return [self._serialize_row(r) for r in rows]

    def add_saved_location(self, user_id: str, label: str, lat: float, lon: float) -> dict[str, Any]:
        self.ensure_user_profile(user_id)
        with self._connect() as conn:
            row = conn.execute(
                """
                INSERT INTO public.saved_locations (user_id, label, lat, lon)
                VALUES (%s, %s, %s, %s)
                RETURNING *
                """,
                (user_id, label.strip()[:80], float(lat), float(lon)),
            ).fetchone()
            conn.commit()
            return self._serialize_row(row)

    def delete_saved_location(self, user_id: str, location_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM public.saved_locations WHERE id = %s AND user_id = %s",
                (location_id, user_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def find_recent_duplicate_report(
        self,
        hazard_type: str,
        edge_id: str | None,
        lat: float | None,
        lon: float | None,
        window_hours: int = 24,
    ) -> str | None:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=window_hours)
        with self._connect() as conn:
            if edge_id:
                row = conn.execute(
                    """
                    SELECT id FROM public.hazard_reports
                    WHERE type = %s AND edge_id = %s
                      AND status IN ('pending_review', 'approved')
                      AND created_at >= %s
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (hazard_type, edge_id, cutoff),
                ).fetchone()
                if row:
                    return str(row["id"])
            if lat is not None and lon is not None:
                row = conn.execute(
                    """
                    SELECT id FROM public.hazard_reports
                    WHERE type = %s
                      AND geom IS NOT NULL
                      AND ST_DWithin(geom, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, 120)
                      AND status IN ('pending_review', 'approved')
                      AND created_at >= %s
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (hazard_type, lon, lat, cutoff),
                ).fetchone()
                if row:
                    return str(row["id"])
        return None

    def insert_report(self, record: dict[str, Any]) -> None:
        lat = record.get("lat")
        lon = record.get("lon")
        with self._connect() as conn:
            if lat is not None and lon is not None:
                conn.execute(
                    """
                    INSERT INTO public.hazard_reports (
                        id, type, edge_id, lat, lon, geom, note, created_at, expires_at, status, duplicate_of, submitted_by
                    )
                    VALUES (%s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        record["id"],
                        record["type"],
                        record.get("edge_id"),
                        lat,
                        lon,
                        lon,
                        lat,
                        record.get("note"),
                        record["created_at"],
                        record["expires_at"],
                        record["status"],
                        record.get("duplicate_of"),
                        record.get("submitted_by"),
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO public.hazard_reports (
                        id, type, edge_id, note, created_at, expires_at, status, duplicate_of, submitted_by
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        record["id"],
                        record["type"],
                        record.get("edge_id"),
                        record.get("note"),
                        record["created_at"],
                        record["expires_at"],
                        record["status"],
                        record.get("duplicate_of"),
                        record.get("submitted_by"),
                    ),
                )
            conn.commit()

    def list_reports(self, status: str | None = "pending_review", limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status and status != "all":
                rows = conn.execute(
                    """
                    SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                           status, duplicate_of, reviewer_note, reviewed_at, submitted_by
                    FROM public.hazard_reports
                    WHERE status = %s
                    ORDER BY created_at DESC LIMIT %s
                    """,
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                           status, duplicate_of, reviewer_note, reviewed_at, submitted_by
                    FROM public.hazard_reports
                    ORDER BY created_at DESC LIMIT %s
                    """,
                    (limit,),
                ).fetchall()
            return [self._serialize_row(r) for r in rows]

    def list_user_reports(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                       status, duplicate_of, reviewer_note, reviewed_at, submitted_by
                FROM public.hazard_reports
                WHERE submitted_by = %s
                ORDER BY created_at DESC LIMIT %s
                """,
                (user_id, limit),
            ).fetchall()
            return [self._serialize_row(r) for r in rows]

    def list_pending_reports(self, limit: int = 25) -> list[dict[str, Any]]:
        return self.list_reports(status="pending_review", limit=limit)

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                       status, duplicate_of, reviewer_note, reviewed_at, submitted_by
                FROM public.hazard_reports WHERE id = %s
                """,
                (report_id,),
            ).fetchone()
            return self._serialize_row(row) if row else None

    def review_report(
        self,
        report_id: str,
        action: str,
        new_status: str,
        reviewer_note: str | None = None,
        expires_at: str | None = None,
        reviewer_id: str | None = None,
    ) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            existing = conn.execute("SELECT id, expires_at FROM public.hazard_reports WHERE id = %s", (report_id,)).fetchone()
            if not existing:
                return None
            final_expires = expires_at or existing["expires_at"]
            conn.execute(
                """
                UPDATE public.hazard_reports
                SET status = %s, reviewer_note = %s, reviewed_at = %s, expires_at = %s
                WHERE id = %s
                """,
                (new_status, reviewer_note, now, final_expires, report_id),
            )
            conn.execute(
                """
                INSERT INTO public.moderation_events (report_id, action, reviewer_note, reviewer_id, created_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (report_id, action, reviewer_note, reviewer_id, now),
            )
            conn.commit()
        return self.get_report(report_id)

    def list_approved_active_reports(self) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                       status, duplicate_of, reviewer_note, reviewed_at, submitted_by
                FROM public.hazard_reports
                WHERE status = 'approved' AND expires_at >= %s
                ORDER BY reviewed_at DESC
                """,
                (now,),
            ).fetchall()
            return [self._serialize_row(r) for r in rows]


def create_database(
    sqlite_path: Path,
    database_url: str = "",
    *,
    auto_run_migrations: bool = True,
) -> SQLiteDatabase | PostgresPostGISDatabase:
    if database_url.strip():
        # Do NOT catch & silently fall back to SQLite/mock when DATABASE_URL is configured!
        return PostgresPostGISDatabase(
            database_url.strip(),
            auto_run_migrations=auto_run_migrations,
        )
    return SQLiteDatabase(sqlite_path)


Database = SQLiteDatabase
