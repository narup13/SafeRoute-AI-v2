"""Dual-backend persistence layer: PostgreSQL + PostGIS (Supabase/Neon) or local SQLite fallback.

- Set DATABASE_URL=postgresql://... to use Supabase or Neon with PostGIS ST_DWithin duplicate detection.
- Leave DATABASE_URL unset for zero-setup local development / CI using SQLite.
"""

from __future__ import annotations

import logging
import sqlite3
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
                    reviewed_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_reports_edge_type
                    ON hazard_reports (edge_id, type, status);

                CREATE TABLE IF NOT EXISTS moderation_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    report_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    reviewer_note TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )
            # Safe additive migrations for existing SQLite DBs created in v1.0
            existing_report_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(hazard_reports)").fetchall()
            }
            if "reviewer_note" not in existing_report_cols:
                conn.execute("ALTER TABLE hazard_reports ADD COLUMN reviewer_note TEXT")
            if "reviewed_at" not in existing_report_cols:
                conn.execute("ALTER TABLE hazard_reports ADD COLUMN reviewed_at TEXT")
            existing_snap_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(snapshots)").fetchall()
            }
            if "verified_reports_merged" not in existing_snap_cols:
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
                INSERT INTO hazard_reports (id, type, edge_id, lat, lon, note, created_at, expires_at, status, duplicate_of)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                ),
            )

    def list_reports(self, status: str | None = "pending_review", limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status and status != "all":
                rows = conn.execute(
                    """
                    SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                           status, duplicate_of, reviewer_note, reviewed_at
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
                           status, duplicate_of, reviewer_note, reviewed_at
                    FROM hazard_reports
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def list_pending_reports(self, limit: int = 25) -> list[dict[str, Any]]:
        return self.list_reports(status="pending_review", limit=limit)

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                       status, duplicate_of, reviewer_note, reviewed_at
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
                INSERT INTO moderation_events (report_id, action, reviewer_note, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (report_id, action, reviewer_note, now),
            )
        return self.get_report(report_id)

    def list_approved_active_reports(self) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                       status, duplicate_of, reviewer_note, reviewed_at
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

    def __init__(self, database_url: str) -> None:
        import psycopg  # imported lazily so SQLite environments don't need it
        from psycopg.rows import dict_row

        self._psycopg = psycopg
        self._dict_row = dict_row
        self.database_url = database_url
        self._init_schema()

    def _connect(self):
        return self._psycopg.connect(self.database_url, row_factory=self._dict_row)

    def _init_schema(self) -> None:
        migration_path = Path(__file__).resolve().parents[2] / "migrations" / "001_postgis_hazard_reports.sql"
        sql = migration_path.read_text(encoding="utf-8")
        with self._connect() as conn:
            conn.execute(sql)
            conn.commit()
        logger.info("Connected to PostgreSQL + PostGIS and verified schema.")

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
                    SELECT id FROM hazard_reports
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
                # PostGIS exact geodesic radius check (120 meters)
                row = conn.execute(
                    """
                    SELECT id FROM hazard_reports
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
                    INSERT INTO hazard_reports (
                        id, type, edge_id, lat, lon, geom, note, created_at, expires_at, status, duplicate_of
                    )
                    VALUES (%s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s, %s, %s, %s, %s)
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
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO hazard_reports (
                        id, type, edge_id, note, created_at, expires_at, status, duplicate_of
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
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
                    ),
                )
            conn.commit()

    def _serialize_row(self, row: dict[str, Any]) -> dict[str, Any]:
        out = dict(row)
        for ts_col in ("created_at", "expires_at", "reviewed_at"):
            val = out.get(ts_col)
            if isinstance(val, datetime):
                out[ts_col] = val.isoformat()
        return out

    def list_reports(self, status: str | None = "pending_review", limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status and status != "all":
                rows = conn.execute(
                    """
                    SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                           status, duplicate_of, reviewer_note, reviewed_at
                    FROM hazard_reports
                    WHERE status = %s
                    ORDER BY created_at DESC LIMIT %s
                    """,
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                           status, duplicate_of, reviewer_note, reviewed_at
                    FROM hazard_reports
                    ORDER BY created_at DESC LIMIT %s
                    """,
                    (limit,),
                ).fetchall()
            return [self._serialize_row(r) for r in rows]

    def list_pending_reports(self, limit: int = 25) -> list[dict[str, Any]]:
        return self.list_reports(status="pending_review", limit=limit)

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                       status, duplicate_of, reviewer_note, reviewed_at
                FROM hazard_reports WHERE id = %s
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
    ) -> dict[str, Any] | None:
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            existing = conn.execute("SELECT id, expires_at FROM hazard_reports WHERE id = %s", (report_id,)).fetchone()
            if not existing:
                return None
            final_expires = expires_at or existing["expires_at"]
            conn.execute(
                """
                UPDATE hazard_reports
                SET status = %s, reviewer_note = %s, reviewed_at = %s, expires_at = %s
                WHERE id = %s
                """,
                (new_status, reviewer_note, now, final_expires, report_id),
            )
            conn.execute(
                """
                INSERT INTO moderation_events (report_id, action, reviewer_note, created_at)
                VALUES (%s, %s, %s, %s)
                """,
                (report_id, action, reviewer_note, now),
            )
            conn.commit()
        return self.get_report(report_id)

    def list_approved_active_reports(self) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, type, edge_id, lat, lon, note, created_at, expires_at,
                       status, duplicate_of, reviewer_note, reviewed_at
                FROM hazard_reports
                WHERE status = 'approved' AND expires_at >= %s
                ORDER BY reviewed_at DESC
                """,
                (now,),
            ).fetchall()
            return [self._serialize_row(r) for r in rows]


def create_database(sqlite_path: Path, database_url: str = "") -> SQLiteDatabase | PostgresPostGISDatabase:
    if database_url.strip():
        return PostgresPostGISDatabase(database_url.strip())
    return SQLiteDatabase(sqlite_path)


# Backwards-compatible alias for existing imports/tests
Database = SQLiteDatabase
