"""Hazard Trust, Verification Lifecycle & Routing Penalty Engine (SafeRoute AI v2.0 Phase 4).

Design guarantees:
  - Lifecycle states: pending | verified | disputed | resolved | expired
  - Strict state-transition matrix (resolved & expired are terminal).
  - Server-side deterministic trust score [0, 1] — NEVER accepts client-supplied trust scores.
  - Prevents self-confirmation and duplicate confirmation via UNIQUE(hazard_id, user_id).
  - Geospatial duplicate detection using Haversine radius + hazard type + active window.
  - Credible urgent reports trigger clearly labeled provisional warnings WITHOUT ever being
    described as verified or confirmed by municipal authorities.
  - Configurable expiry policies per hazard type.
"""

from __future__ import annotations

import math
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from app.risk.carre import FactorEvidence
from app.routing.engine import haversine_m

HazardLifecycleStatus = Literal["pending", "verified", "disputed", "resolved", "expired"]
ConfirmationVote = Literal["confirm", "dispute"]

URGENT_HAZARD_TYPES: frozenset[str] = frozenset({"flooding", "obstruction"})

HAZARD_SEVERITY: dict[str, float] = {
    "flooding": 0.90,
    "obstruction": 0.85,
    "road_surface": 0.65,
    "pothole": 0.60,
    "poor_lighting": 0.55,
    "other": 0.45,
}

HAZARD_TO_FACTOR: dict[str, str] = {
    "flooding": "weather",
    "obstruction": "road_surface",
    "road_surface": "road_surface",
    "pothole": "road_surface",
    "poor_lighting": "lighting",
    "other": "road_surface",
}

ALLOWED_TRANSITIONS: dict[HazardLifecycleStatus, frozenset[HazardLifecycleStatus]] = {
    "pending": frozenset({"verified", "disputed", "resolved", "expired"}),
    "verified": frozenset({"disputed", "resolved", "expired"}),
    "disputed": frozenset({"verified", "resolved", "expired"}),
    "resolved": frozenset(),  # terminal
    "expired": frozenset(),   # terminal
}


@dataclass(frozen=True)
class ExpiryPolicy:
    """Configurable TTL windows (hours) and duplicate detection radius."""

    ttl_hours_by_type: dict[str, int] | None = None
    duplicate_radius_m: float = 150.0
    duplicate_window_hours: int = 48

    def ttl_hours_for(self, hazard_type: str) -> int:
        defaults = {
            "flooding": 12,
            "obstruction": 24,
            "pothole": 24 * 30,
            "road_surface": 24 * 30,
            "poor_lighting": 24 * 30,
            "other": 24 * 14,
        }
        table = self.ttl_hours_by_type or defaults
        return int(table.get(hazard_type, 24 * 14))


def _parse_utc(ts: str | None) -> datetime | None:
    if not ts:
        return None
    text = str(ts).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def is_transition_allowed(current: HazardLifecycleStatus, target: HazardLifecycleStatus) -> bool:
    return target in ALLOWED_TRANSITIONS.get(current, frozenset())


def compute_trust_score(
    *,
    status: HazardLifecycleStatus,
    confirm_count: int,
    dispute_count: int,
    reporter_authenticated: bool,
    created_at: str,
    expires_at: str,
    reference_time: datetime | None = None,
) -> float:
    """Deterministic server-side trust score in [0.0, 1.0]. Never accepts client inputs."""
    ref = reference_time or datetime.now(timezone.utc)
    exp_dt = _parse_utc(expires_at)
    if status in ("expired", "resolved") or (exp_dt is not None and exp_dt <= ref):
        return 0.0

    # Base provenance score
    score = 0.36 if reporter_authenticated else 0.20
    # Independent corroborations (diminishing returns)
    score += min(0.40, max(0, int(confirm_count)) * 0.16)
    # Conflicting disputes lower trust sharply
    score -= min(0.60, max(0, int(dispute_count)) * 0.22)
    # Moderator verification bonus
    if status == "verified":
        score += 0.32
    elif status == "disputed":
        score -= 0.12

    # Gentle freshness decay across TTL lifetime
    crt_dt = _parse_utc(created_at)
    if crt_dt is not None and exp_dt is not None and exp_dt > crt_dt:
        total_sec = (exp_dt - crt_dt).total_seconds()
        elapsed_sec = max(0.0, (ref - crt_dt).total_seconds())
        fresh_factor = max(0.45, 1.0 - 0.55 * min(1.0, elapsed_sec / total_sec))
        score *= fresh_factor

    return round(max(0.0, min(1.0, score)), 3)


def is_provisional_warning(
    *,
    hazard_type: str,
    status: HazardLifecycleStatus,
    trust_score: float,
    reporter_authenticated: bool,
    confirm_count: int,
    expires_at: str,
    reference_time: datetime | None = None,
) -> bool:
    """Return True only for credible urgent unverified reports that warrant provisional warning."""
    if status != "pending" or hazard_type not in URGENT_HAZARD_TYPES:
        return False
    ref = reference_time or datetime.now(timezone.utc)
    exp_dt = _parse_utc(expires_at)
    if exp_dt is not None and exp_dt <= ref:
        return False
    credible = reporter_authenticated or confirm_count >= 1
    return bool(credible and trust_score >= 0.30)


def _point_to_segment_distance_m(
    plat: float, plon: float, alat: float, alon: float, blat: float, blon: float
) -> float:
    """Approximate perpendicular distance (meters) from point P to segment AB using local equirectangular projection."""
    ref_lat = math.radians((alat + blat + plat) / 3.0)
    m_per_lat = 111_320.0
    m_per_lon = 111_320.0 * math.cos(ref_lat)
    ax, ay = (alon - plon) * m_per_lon, (alat - plat) * m_per_lat
    bx, by = (blon - plon) * m_per_lon, (blat - plat) * m_per_lat
    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-9:
        return math.hypot(ax, ay)
    t = max(0.0, min(1.0, -(ax * dx + ay * dy) / seg_len_sq))
    cx, cy = ax + t * dx, ay + t * dy
    return math.hypot(cx, cy)


@dataclass(frozen=True)
class EdgeMatchResult:
    """Result of matching a coordinate-only hazard to a road-graph edge without guessing."""

    status: Literal["matched", "ambiguous", "no_match"]
    edge_id: str | None
    distance_m: float | None
    candidate_edge_ids: tuple[str, ...] = ()
    reason: str = ""


def _vertical_layer_signature(data: dict[str, Any]) -> tuple[bool, bool, str]:
    osm_tags = data.get("osm_tags") or {}
    bridge = str(osm_tags.get("bridge") or data.get("bridge") or "").strip().lower() not in ("", "no", "false", "0", "none")
    tunnel = str(osm_tags.get("tunnel") or data.get("tunnel") or "").strip().lower() not in ("", "no", "false", "0", "none")
    layer = str(osm_tags.get("layer") or data.get("layer") or "0").strip().lower()
    if layer in ("", "none"):
        layer = "0"
    return (bridge, tunnel, layer)


def _edge_allows_mode(data: dict[str, Any], mode: str | None) -> bool:
    if data.get("is_closed", False):
        return False
    if mode is None:
        return True
    osm_tags = data.get("osm_tags") or {}
    access_tag = str(osm_tags.get("access") or "").strip().lower()
    if access_tag in ("no", "private", "military", "forbidden", "restricted"):
        return False
    hw = str(osm_tags.get("highway") or data.get("highway") or "").strip().lower()
    if mode == "walk" and hw in ("motorway", "motorway_link"):
        return False
    if mode == "drive" and hw in ("footway", "pedestrian", "steps", "bridleway", "cycleway"):
        return False
    if mode == "two_wheeler" and hw in ("footway", "pedestrian", "steps", "bridleway"):
        return False
    allowed = data.get("access")
    if isinstance(allowed, str):
        allowed = [allowed]
    if isinstance(allowed, list) and allowed:
        if mode in allowed:
            return True
        if mode in ("two_wheeler", "walk") and "drive" in allowed:
            return True
        return False
    return True


def match_coordinate_to_edge(
    graph: Any,
    lat: float,
    lon: float,
    *,
    max_distance_m: float = 100.0,
    ambiguity_margin_m: float = 15.0,
    vertical_ambiguity_radius_m: float = 25.0,
    mode: str | None = None,
) -> EdgeMatchResult:
    """Safely match a coordinate-only hazard to a unique road edge; refuse ambiguous matches.

    Refuses auto-assignment (`status='ambiguous'`, `edge_id=None`) when:
      - Multiple distinct accessible edges (e.g., parallel roads, service lanes, or opposing
        one-way carriageways u->v vs v->u) fall within `best_distance + ambiguity_margin_m`.
      - Nearby edges within `vertical_ambiguity_radius_m` differ in bridge/tunnel/layer
        attributes (flyovers / underpasses).
    """
    if graph is None:
        return EdgeMatchResult(status="no_match", edge_id=None, distance_m=None, reason="Graph unavailable.")

    candidates: list[tuple[float, str, tuple[bool, bool, str], str, str]] = []
    for u, v, data in graph.edges(data=True):
        eid = data.get("edge_id")
        if not eid or not _edge_allows_mode(data, mode):
            continue
        geom = data.get("geometry")
        min_d = float("inf")
        if isinstance(geom, list) and len(geom) >= 2:
            for i in range(len(geom) - 1):
                alon, alat = float(geom[i][0]), float(geom[i][1])
                blon, blat = float(geom[i + 1][0]), float(geom[i + 1][1])
                d = _point_to_segment_distance_m(lat, lon, alat, alon, blat, blon)
                if d < min_d:
                    min_d = d
        else:
            nu = graph.nodes.get(u)
            nv = graph.nodes.get(v)
            if nu and nv:
                min_d = _point_to_segment_distance_m(
                    lat, lon, float(nu["lat"]), float(nu["lon"]), float(nv["lat"]), float(nv["lon"])
                )
        if min_d <= max_distance_m:
            candidates.append((min_d, str(eid), _vertical_layer_signature(data), str(u), str(v)))

    if not candidates:
        return EdgeMatchResult(
            status="no_match",
            edge_id=None,
            distance_m=None,
            reason=f"No accessible road edge within {max_distance_m:.0f} m.",
        )

    candidates.sort(key=lambda item: item[0])
    best_d, best_eid, best_layer, best_u, best_v = candidates[0]

    # Check vertical-level ambiguity (flyover/bridge/tunnel/underpass vs surface road).
    vertical_neighbors = [
        c for c in candidates[1:]
        if c[0] <= max(best_d + ambiguity_margin_m, vertical_ambiguity_radius_m) and c[2] != best_layer
    ]
    if vertical_neighbors:
        ids = tuple(dict.fromkeys([best_eid] + [c[1] for c in vertical_neighbors[:4]]))
        return EdgeMatchResult(
            status="ambiguous",
            edge_id=None,
            distance_m=round(best_d, 1),
            candidate_edge_ids=ids,
            reason="Nearby bridge/tunnel/layer conflict (possible flyover or underpass); not auto-assigned.",
        )

    # Check horizontal / directional ambiguity (parallel roads, service lanes, opposing one-way edges).
    close_peers = [
        c for c in candidates[1:]
        if c[0] <= best_d + ambiguity_margin_m and c[1] != best_eid
    ]
    if close_peers:
        ids = tuple(dict.fromkeys([best_eid] + [c[1] for c in close_peers[:4]]))
        opposing = any(c[3] == best_v and c[4] == best_u for c in close_peers)
        reason = (
            "Opposing directional carriageways equally close; not auto-assigned."
            if opposing
            else f"Multiple parallel/nearby edges within {ambiguity_margin_m:.0f} m margin; not auto-assigned."
        )
        return EdgeMatchResult(
            status="ambiguous",
            edge_id=None,
            distance_m=round(best_d, 1),
            candidate_edge_ids=ids,
            reason=reason,
        )

    return EdgeMatchResult(
        status="matched",
        edge_id=best_eid,
        distance_m=round(best_d, 1),
        candidate_edge_ids=(best_eid,),
        reason="Unique accessible edge matched within tolerance.",
    )


def snap_coordinate_to_edge_id(
    graph: Any,
    lat: float,
    lon: float,
    *,
    max_distance_m: float = 100.0,
    ambiguity_margin_m: float = 15.0,
    mode: str | None = None,
) -> tuple[str, float] | None:
    """Match a coordinate-only hazard ONLY when uniquely unambiguous; otherwise return None."""
    res = match_coordinate_to_edge(
        graph,
        lat,
        lon,
        max_distance_m=max_distance_m,
        ambiguity_margin_m=ambiguity_margin_m,
        mode=mode,
    )
    if res.status != "matched" or res.edge_id is None or res.distance_m is None:
        return None
    return (res.edge_id, res.distance_m)


def build_hazard_evidence_overlay(
    active_hazards: list[dict[str, Any]],
    *,
    reference_time: datetime | None = None,
    graph: Any | None = None,
    max_snap_distance_m: float = 100.0,
    ambiguity_margin_m: float = 15.0,
    mode: str | None = None,
) -> tuple[dict[str, dict[str, FactorEvidence]], list[dict[str, Any]]]:
    """Convert active verified / disputed / provisional hazards into routing evidence overlays.

    Returns: (edge_id -> factor -> FactorEvidence overlay, provisional_warnings list)
    Resolved/expired hazards produce ZERO routing penalty.
    Coordinate-only hazards (edge_id=None) are snapped ONLY when uniquely unambiguous;
    ambiguous pins (parallel roads, flyovers, opposing one-way edges) are NEVER assigned to a guessed edge.
    """
    ref = reference_time or datetime.now(timezone.utc)
    overlay: dict[str, dict[str, FactorEvidence]] = {}
    provisional_warnings: list[dict[str, Any]] = []

    for h in active_hazards:
        status = h.get("status", "pending")
        if status in ("resolved", "expired"):
            continue
        exp_dt = _parse_utc(h.get("expires_at"))
        if exp_dt is not None and exp_dt <= ref:
            continue

        h_type = str(h.get("type", "other"))
        severity = float(h.get("severity", HAZARD_SEVERITY.get(h_type, 0.5)))
        trust = float(h.get("trust_score", 0.0))
        is_prov = bool(h.get("provisional_warning", False))
        edge_id = h.get("edge_id")
        match_note = ""
        if not edge_id and graph is not None:
            loc = h.get("location")
            if isinstance(loc, dict) and loc.get("lat") is not None and loc.get("lon") is not None:
                m_res = match_coordinate_to_edge(
                    graph,
                    float(loc["lat"]),
                    float(loc["lon"]),
                    max_distance_m=max_snap_distance_m,
                    ambiguity_margin_m=ambiguity_margin_m,
                    mode=mode,
                )
                if m_res.status == "matched" and m_res.edge_id is not None:
                    edge_id = m_res.edge_id
                elif m_res.status == "ambiguous":
                    match_note = f" Exact road segment ambiguous ({m_res.reason})"

        if status == "verified":
            quality = max(0.55, min(0.90, 0.45 + 0.45 * trust))
            source_id = "src-verified-community-hazard"
            eff_val = max(0.0, min(1.0, severity * (0.65 + 0.35 * trust)))
        elif status == "disputed":
            # Conflicting evidence gets lower quality and moderate severity — never overstated.
            quality = max(0.25, min(0.45, 0.25 + 0.25 * trust))
            source_id = "src-disputed-hazard"
            eff_val = max(0.0, min(1.0, severity * 0.65))
        elif is_prov:
            # Urgent credible unverified report: cautious provisional penalty + explicit warning!
            quality = 0.32
            source_id = "src-provisional-hazard"
            eff_val = max(0.0, min(1.0, severity * 0.70))
            provisional_warnings.append(
                {
                    "hazard_id": str(h["id"]),
                    "type": h_type,
                    "edge_id": edge_id,
                    "status": "pending",
                    "verified": False,
                    "provisional": True,
                    "trust_score": round(trust, 3),
                    "severity": round(severity, 3),
                    "message": (
                        f"Provisional warning (UNVERIFIED — not confirmed by moderators or municipal authorities): "
                        f"reported {h_type.replace('_', ' ')} "
                        + (f"on segment {edge_id}." if edge_id else f"near this corridor.{match_note}")
                    ),
                }
            )
        else:
            # Ordinary low-severity unverified pending report: NO routing penalty!
            continue

        if not edge_id:
            continue

        factor = HAZARD_TO_FACTOR.get(h_type, "road_surface")
        ev = FactorEvidence(
            factor=factor,
            value=round(eff_val, 3),
            quality=round(quality, 3),
            is_expired=False,
            is_synthetic=False,
            observed_at=h.get("created_at"),
            expires_at=h.get("expires_at"),
            source_id=source_id,
        )
        existing = overlay.setdefault(str(edge_id), {}).get(factor)
        if existing is None or (existing.value or 0.0) < (ev.value or 0.0):
            overlay[str(edge_id)][factor] = ev

    return overlay, provisional_warnings


class HazardStoreError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class SQLiteHazardTrustStore:
    """SQLite persistence for Phase 4 hazard verification lifecycle (mirrors migration 004)."""

    def __init__(self, db_path: Path, expiry_policy: ExpiryPolicy | None = None) -> None:
        self.db_path = db_path
        self.policy = expiry_policy or ExpiryPolicy()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS hazard_reports_v2 (
                    id TEXT PRIMARY KEY,
                    type TEXT NOT NULL,
                    edge_id TEXT,
                    lat REAL,
                    lon REAL,
                    note TEXT,
                    source_type TEXT NOT NULL DEFAULT 'authenticated_user',
                    severity REAL NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('pending','verified','disputed','resolved','expired')),
                    trust_score REAL NOT NULL CHECK (trust_score >= 0.0 AND trust_score <= 1.0),
                    provisional_warning INTEGER NOT NULL DEFAULT 0,
                    confirm_count INTEGER NOT NULL DEFAULT 0,
                    dispute_count INTEGER NOT NULL DEFAULT 0,
                    duplicate_of TEXT,
                    submitted_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    reviewer_id TEXT,
                    reviewer_note TEXT,
                    reviewed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS hazard_confirmations_v2 (
                    id TEXT PRIMARY KEY,
                    hazard_id TEXT NOT NULL REFERENCES hazard_reports_v2(id) ON DELETE CASCADE,
                    user_id TEXT NOT NULL,
                    vote TEXT NOT NULL CHECK (vote IN ('confirm','dispute')),
                    note TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(hazard_id, user_id)
                );

                CREATE TABLE IF NOT EXISTS hazard_audit_log_v2 (
                    id TEXT PRIMARY KEY,
                    hazard_id TEXT NOT NULL REFERENCES hazard_reports_v2(id) ON DELETE CASCADE,
                    actor_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    from_status TEXT,
                    to_status TEXT NOT NULL,
                    note TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )

    def _expire_stale(self, conn: sqlite3.Connection, ref: datetime) -> None:
        rows = conn.execute(
            "SELECT id, status, expires_at FROM hazard_reports_v2 WHERE status IN ('pending','verified','disputed')"
        ).fetchall()
        for r in rows:
            exp_dt = _parse_utc(r["expires_at"])
            if exp_dt is not None and exp_dt <= ref:
                conn.execute(
                    "UPDATE hazard_reports_v2 SET status='expired', trust_score=0.0, provisional_warning=0, updated_at=? WHERE id=?",
                    (ref.isoformat(), r["id"]),
                )
                conn.execute(
                    "INSERT INTO hazard_audit_log_v2 (id, hazard_id, actor_id, action, from_status, to_status, note, created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (f"aud-{uuid.uuid4().hex[:10]}", r["id"], "system", "auto_expire", r["status"], "expired", "TTL elapsed", ref.isoformat()),
                )

    def _row_to_dict(self, row: sqlite3.Row, *, include_private: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": str(row["id"]),
            "type": str(row["type"]),
            "edge_id": row["edge_id"],
            "location": (
                {"lat": float(row["lat"]), "lon": float(row["lon"])}
                if (row["lat"] is not None and row["lon"] is not None)
                else None
            ),
            "source_type": str(row["source_type"]),
            "severity": float(row["severity"]),
            "status": str(row["status"]),
            "trust_score": float(row["trust_score"]),
            "provisional_warning": bool(row["provisional_warning"]),
            "confirm_count": int(row["confirm_count"]),
            "dispute_count": int(row["dispute_count"]),
            "duplicate_of": row["duplicate_of"],
            "created_at": str(row["created_at"]),
            "expires_at": str(row["expires_at"]),
            "updated_at": str(row["updated_at"]),
            "verified": str(row["status"]) == "verified",
            "municipality_confirmed": False,
        }
        if include_private:
            out["note"] = row["note"]
            out["submitted_by"] = row["submitted_by"]
            out["reviewer_id"] = row["reviewer_id"]
            out["reviewer_note"] = row["reviewer_note"]
            out["reviewed_at"] = row["reviewed_at"]
        return out

    def _find_duplicate(
        self,
        conn: sqlite3.Connection,
        *,
        hazard_type: str,
        edge_id: str | None,
        lat: float | None,
        lon: float | None,
        ref: datetime,
    ) -> str | None:
        cutoff = ref - timedelta(hours=self.policy.duplicate_window_hours)
        rows = conn.execute(
            "SELECT id, edge_id, lat, lon, created_at FROM hazard_reports_v2 WHERE type=? AND status IN ('pending','verified','disputed')",
            (hazard_type,),
        ).fetchall()
        for r in rows:
            crt = _parse_utc(r["created_at"])
            if crt is not None and crt < cutoff:
                continue
            if edge_id and r["edge_id"] and str(edge_id) == str(r["edge_id"]):
                return str(r["id"])
            if lat is not None and lon is not None and r["lat"] is not None and r["lon"] is not None:
                d_m = haversine_m(lat, lon, float(r["lat"]), float(r["lon"]))
                if d_m <= self.policy.duplicate_radius_m:
                    return str(r["id"])
        return None

    def create_hazard(
        self,
        *,
        hazard_type: str,
        submitted_by: str,
        edge_id: str | None = None,
        lat: float | None = None,
        lon: float | None = None,
        note: str | None = None,
        source_type: str = "authenticated_user",
        ttl_hours: int | None = None,
        reference_time: datetime | None = None,
    ) -> dict[str, Any]:
        if not edge_id and (lat is None or lon is None):
            raise HazardStoreError(422, "MISSING_LOCATION", "Provide either edge_id or lat/lon coordinates.")
        ref = reference_time or datetime.now(timezone.utc)
        eff_ttl = int(ttl_hours) if ttl_hours is not None else self.policy.ttl_hours_for(hazard_type)
        if eff_ttl < 1 or eff_ttl > 24 * 90:
            raise HazardStoreError(422, "INVALID_TTL", "TTL must be between 1 and 2160 hours.")
        expires = ref + timedelta(hours=eff_ttl)
        severity = HAZARD_SEVERITY.get(hazard_type, 0.50)

        with self._connect() as conn:
            self._expire_stale(conn, ref)
            dup = self._find_duplicate(
                conn, hazard_type=hazard_type, edge_id=edge_id, lat=lat, lon=lon, ref=ref
            )
            trust = compute_trust_score(
                status="pending",
                confirm_count=0,
                dispute_count=0,
                reporter_authenticated=True,
                created_at=ref.isoformat(),
                expires_at=expires.isoformat(),
                reference_time=ref,
            )
            prov = is_provisional_warning(
                hazard_type=hazard_type,
                status="pending",
                trust_score=trust,
                reporter_authenticated=True,
                confirm_count=0,
                expires_at=expires.isoformat(),
                reference_time=ref,
            )
            hid = f"hz-{uuid.uuid4().hex[:10]}"
            clean_note = note.strip()[:320] if note else None
            conn.execute(
                """
                INSERT INTO hazard_reports_v2 (
                    id, type, edge_id, lat, lon, note, source_type, severity, status,
                    trust_score, provisional_warning, confirm_count, dispute_count,
                    duplicate_of, submitted_by, created_at, expires_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    hid, hazard_type, edge_id, lat, lon, clean_note, source_type, severity, "pending",
                    trust, 1 if prov else 0, 0, 0,
                    dup, submitted_by, ref.isoformat(), expires.isoformat(), ref.isoformat(),
                ),
            )
            conn.execute(
                "INSERT INTO hazard_audit_log_v2 (id, hazard_id, actor_id, action, from_status, to_status, note, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (f"aud-{uuid.uuid4().hex[:10]}", hid, submitted_by, "create", None, "pending", f"duplicate_of={dup}" if dup else "initial submission", ref.isoformat()),
            )
            row = conn.execute("SELECT * FROM hazard_reports_v2 WHERE id=?", (hid,)).fetchone()
            return self._row_to_dict(row, include_private=True)

    def confirm_or_dispute(
        self,
        *,
        hazard_id: str,
        user_id: str,
        vote: ConfirmationVote,
        note: str | None = None,
        reference_time: datetime | None = None,
    ) -> dict[str, Any]:
        ref = reference_time or datetime.now(timezone.utc)
        with self._connect() as conn:
            self._expire_stale(conn, ref)
            row = conn.execute("SELECT * FROM hazard_reports_v2 WHERE id=?", (hazard_id,)).fetchone()
            if row is None:
                raise HazardStoreError(404, "HAZARD_NOT_FOUND", f"Hazard '{hazard_id}' not found.")

            cur_status: HazardLifecycleStatus = row["status"]
            if cur_status in ("resolved", "expired"):
                raise HazardStoreError(
                    409,
                    "INVALID_STATE_TRANSITION",
                    f"Cannot confirm or dispute a hazard in terminal status '{cur_status}'.",
                )
            if str(row["submitted_by"]) == str(user_id):
                raise HazardStoreError(
                    403,
                    "SELF_CONFIRMATION_FORBIDDEN",
                    "Reporters cannot independently confirm or dispute their own hazard report.",
                )

            existing = conn.execute(
                "SELECT id FROM hazard_confirmations_v2 WHERE hazard_id=? AND user_id=?",
                (hazard_id, user_id),
            ).fetchone()
            if existing is not None:
                raise HazardStoreError(
                    409,
                    "ALREADY_CONFIRMED",
                    "You have already submitted independent feedback for this hazard.",
                )

            conn.execute(
                "INSERT INTO hazard_confirmations_v2 (id, hazard_id, user_id, vote, note, created_at) VALUES (?,?,?,?,?,?)",
                (f"cnf-{uuid.uuid4().hex[:10]}", hazard_id, user_id, vote, note.strip()[:240] if note else None, ref.isoformat()),
            )

            confirms = conn.execute(
                "SELECT COUNT(*) FROM hazard_confirmations_v2 WHERE hazard_id=? AND vote='confirm'",
                (hazard_id,),
            ).fetchone()[0]
            disputes = conn.execute(
                "SELECT COUNT(*) FROM hazard_confirmations_v2 WHERE hazard_id=? AND vote='dispute'",
                (hazard_id,),
            ).fetchone()[0]

            # Automatically transition to 'disputed' when conflicting disputes reach >= 2 or exceed confirms
            new_status: HazardLifecycleStatus = cur_status
            if disputes >= 2 and disputes >= confirms and cur_status in ("pending", "verified"):
                new_status = "disputed"

            trust = compute_trust_score(
                status=new_status,
                confirm_count=confirms,
                dispute_count=disputes,
                reporter_authenticated=True,
                created_at=row["created_at"],
                expires_at=row["expires_at"],
                reference_time=ref,
            )
            prov = is_provisional_warning(
                hazard_type=row["type"],
                status=new_status,
                trust_score=trust,
                reporter_authenticated=True,
                confirm_count=confirms,
                expires_at=row["expires_at"],
                reference_time=ref,
            )

            conn.execute(
                """
                UPDATE hazard_reports_v2
                SET status=?, trust_score=?, provisional_warning=?, confirm_count=?, dispute_count=?, updated_at=?
                WHERE id=?
                """,
                (new_status, trust, 1 if prov else 0, confirms, disputes, ref.isoformat(), hazard_id),
            )
            conn.execute(
                "INSERT INTO hazard_audit_log_v2 (id, hazard_id, actor_id, action, from_status, to_status, note, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (f"aud-{uuid.uuid4().hex[:10]}", hazard_id, user_id, f"vote_{vote}", cur_status, new_status, note.strip()[:240] if note else None, ref.isoformat()),
            )
            updated = conn.execute("SELECT * FROM hazard_reports_v2 WHERE id=?", (hazard_id,)).fetchone()
            return self._row_to_dict(updated, include_private=False)

    def transition_status(
        self,
        *,
        hazard_id: str,
        target_status: HazardLifecycleStatus,
        reviewer_id: str,
        reviewer_note: str | None = None,
        expires_hours: int | None = None,
        reference_time: datetime | None = None,
    ) -> dict[str, Any]:
        ref = reference_time or datetime.now(timezone.utc)
        with self._connect() as conn:
            self._expire_stale(conn, ref)
            row = conn.execute("SELECT * FROM hazard_reports_v2 WHERE id=?", (hazard_id,)).fetchone()
            if row is None:
                raise HazardStoreError(404, "HAZARD_NOT_FOUND", f"Hazard '{hazard_id}' not found.")

            cur_status: HazardLifecycleStatus = row["status"]
            if not is_transition_allowed(cur_status, target_status):
                raise HazardStoreError(
                    409,
                    "INVALID_STATE_TRANSITION",
                    f"Transition from '{cur_status}' to '{target_status}' is not allowed.",
                )

            new_expires = (
                (ref + timedelta(hours=int(expires_hours))).isoformat()
                if expires_hours is not None
                else row["expires_at"]
            )
            trust = compute_trust_score(
                status=target_status,
                confirm_count=int(row["confirm_count"]),
                dispute_count=int(row["dispute_count"]),
                reporter_authenticated=True,
                created_at=row["created_at"],
                expires_at=new_expires,
                reference_time=ref,
            )
            prov = is_provisional_warning(
                hazard_type=row["type"],
                status=target_status,
                trust_score=trust,
                reporter_authenticated=True,
                confirm_count=int(row["confirm_count"]),
                expires_at=new_expires,
                reference_time=ref,
            )
            conn.execute(
                """
                UPDATE hazard_reports_v2
                SET status=?, trust_score=?, provisional_warning=?, expires_at=?, updated_at=?,
                    reviewer_id=?, reviewer_note=?, reviewed_at=?
                WHERE id=?
                """,
                (
                    target_status,
                    trust,
                    1 if prov else 0,
                    new_expires,
                    ref.isoformat(),
                    reviewer_id,
                    reviewer_note.strip()[:320] if reviewer_note else None,
                    ref.isoformat(),
                    hazard_id,
                ),
            )
            conn.execute(
                "INSERT INTO hazard_audit_log_v2 (id, hazard_id, actor_id, action, from_status, to_status, note, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (f"aud-{uuid.uuid4().hex[:10]}", hazard_id, reviewer_id, f"moderate_{target_status}", cur_status, target_status, reviewer_note.strip()[:320] if reviewer_note else None, ref.isoformat()),
            )
            updated = conn.execute("SELECT * FROM hazard_reports_v2 WHERE id=?", (hazard_id,)).fetchone()
            return self._row_to_dict(updated, include_private=True)

    def list_hazards(
        self,
        *,
        status: str | None = None,
        include_private: bool = False,
        limit: int = 50,
        reference_time: datetime | None = None,
    ) -> list[dict[str, Any]]:
        ref = reference_time or datetime.now(timezone.utc)
        with self._connect() as conn:
            self._expire_stale(conn, ref)
            if status and status != "all":
                rows = conn.execute(
                    "SELECT * FROM hazard_reports_v2 WHERE status=? ORDER BY created_at DESC LIMIT ?",
                    (status, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM hazard_reports_v2 ORDER BY created_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [self._row_to_dict(r, include_private=include_private) for r in rows]

    def list_active_for_routing(self, *, reference_time: datetime | None = None) -> list[dict[str, Any]]:
        ref = reference_time or datetime.now(timezone.utc)
        with self._connect() as conn:
            self._expire_stale(conn, ref)
            rows = conn.execute(
                "SELECT * FROM hazard_reports_v2 WHERE status IN ('verified','disputed','pending') ORDER BY updated_at DESC LIMIT 500"
            ).fetchall()
            return [self._row_to_dict(r, include_private=False) for r in rows]

    def get_audit_log(self, hazard_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM hazard_audit_log_v2 WHERE hazard_id=? ORDER BY created_at ASC",
                (hazard_id,),
            ).fetchall()
            return [dict(r) for r in rows]


class PostgresHazardTrustStore:
    """PostgreSQL + PostGIS persistence for Phase 4 hazard verification lifecycle (migration 004).

    Uses PostGIS geography(Point, 4326) + ST_DWithin for geospatial duplicate detection and
    enforces UNIQUE(hazard_id, user_id), strict state transitions, and server-side trust scoring.
    """

    backend = "postgres"

    def __init__(self, database_url: str, expiry_policy: ExpiryPolicy | None = None) -> None:
        import psycopg
        from psycopg.rows import dict_row

        self._psycopg = psycopg
        self._dict_row = dict_row
        self.database_url = database_url
        self.policy = expiry_policy or ExpiryPolicy()

    def _connect(self):
        return self._psycopg.connect(self.database_url, row_factory=self._dict_row)

    def _expire_stale(self, conn, ref: datetime) -> None:
        rows = conn.execute(
            "SELECT id, status, expires_at FROM public.hazard_reports_v2 "
            "WHERE status IN ('pending','verified','disputed') AND expires_at <= %s",
            (ref,),
        ).fetchall()
        for r in rows:
            conn.execute(
                "UPDATE public.hazard_reports_v2 "
                "SET status='expired', trust_score=0.0, provisional_warning=FALSE, updated_at=%s "
                "WHERE id=%s",
                (ref, r["id"]),
            )
            conn.execute(
                "INSERT INTO public.hazard_audit_log "
                "(id, hazard_id, actor_id, action, from_status, to_status, note, created_at) "
                "VALUES (%s,%s,NULL,'auto_expire',%s,'expired','TTL elapsed',%s)",
                (f"aud-{uuid.uuid4().hex[:10]}", r["id"], r["status"], ref),
            )

    def _row_to_dict(self, row: dict[str, Any], *, include_private: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": str(row["id"]),
            "type": str(row["type"]),
            "edge_id": row.get("edge_id"),
            "location": (
                {"lat": float(row["lat"]), "lon": float(row["lon"])}
                if (row.get("lat") is not None and row.get("lon") is not None)
                else None
            ),
            "source_type": str(row.get("source_type", "authenticated_user")),
            "severity": float(row["severity"]),
            "status": str(row["status"]),
            "trust_score": float(row["trust_score"]),
            "provisional_warning": bool(row.get("provisional_warning", False)),
            "confirm_count": int(row.get("confirm_count", 0)),
            "dispute_count": int(row.get("dispute_count", 0)),
            "duplicate_of": row.get("duplicate_of"),
            "created_at": str(row["created_at"].isoformat() if hasattr(row["created_at"], "isoformat") else row["created_at"]),
            "expires_at": str(row["expires_at"].isoformat() if hasattr(row["expires_at"], "isoformat") else row["expires_at"]),
            "updated_at": str(row["updated_at"].isoformat() if hasattr(row["updated_at"], "isoformat") else row["updated_at"]),
            "verified": str(row["status"]) == "verified",
            "municipality_confirmed": False,
        }
        if include_private:
            out["note"] = row.get("note")
            out["submitted_by"] = str(row["submitted_by"]) if row.get("submitted_by") else None
            out["reviewer_id"] = str(row["reviewer_id"]) if row.get("reviewer_id") else None
            out["reviewer_note"] = row.get("reviewer_note")
            out["reviewed_at"] = (
                row["reviewed_at"].isoformat()
                if hasattr(row.get("reviewed_at"), "isoformat")
                else row.get("reviewed_at")
            )
        return out

    def _find_duplicate(
        self,
        conn,
        *,
        hazard_type: str,
        edge_id: str | None,
        lat: float | None,
        lon: float | None,
        ref: datetime,
    ) -> str | None:
        cutoff = ref - timedelta(hours=self.policy.duplicate_window_hours)
        if edge_id:
            row = conn.execute(
                "SELECT id FROM public.hazard_reports_v2 "
                "WHERE type=%s AND edge_id=%s AND status IN ('pending','verified','disputed') "
                "AND created_at >= %s ORDER BY created_at ASC LIMIT 1",
                (hazard_type, edge_id, cutoff),
            ).fetchone()
            if row:
                return str(row["id"])
        if lat is not None and lon is not None:
            row = conn.execute(
                "SELECT id FROM public.hazard_reports_v2 "
                "WHERE type=%s AND location IS NOT NULL AND status IN ('pending','verified','disputed') "
                "AND created_at >= %s "
                "AND ST_DWithin(location, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s) "
                "ORDER BY created_at ASC LIMIT 1",
                (hazard_type, cutoff, lon, lat, float(self.policy.duplicate_radius_m)),
            ).fetchone()
            if row:
                return str(row["id"])
        return None

    def create_hazard(
        self,
        *,
        hazard_type: str,
        submitted_by: str,
        edge_id: str | None = None,
        lat: float | None = None,
        lon: float | None = None,
        note: str | None = None,
        source_type: str = "authenticated_user",
        ttl_hours: int | None = None,
        reference_time: datetime | None = None,
    ) -> dict[str, Any]:
        if not edge_id and (lat is None or lon is None):
            raise HazardStoreError(422, "MISSING_LOCATION", "Provide either edge_id or lat/lon coordinates.")
        ref = reference_time or datetime.now(timezone.utc)
        eff_ttl = int(ttl_hours) if ttl_hours is not None else self.policy.ttl_hours_for(hazard_type)
        if eff_ttl < 1 or eff_ttl > 24 * 90:
            raise HazardStoreError(422, "INVALID_TTL", "TTL must be between 1 and 2160 hours.")
        expires = ref + timedelta(hours=eff_ttl)
        severity = HAZARD_SEVERITY.get(hazard_type, 0.50)

        with self._connect() as conn:
            self._expire_stale(conn, ref)
            dup = self._find_duplicate(
                conn, hazard_type=hazard_type, edge_id=edge_id, lat=lat, lon=lon, ref=ref
            )
            trust = compute_trust_score(
                status="pending",
                confirm_count=0,
                dispute_count=0,
                reporter_authenticated=True,
                created_at=ref.isoformat(),
                expires_at=expires.isoformat(),
                reference_time=ref,
            )
            prov = is_provisional_warning(
                hazard_type=hazard_type,
                status="pending",
                trust_score=trust,
                reporter_authenticated=True,
                confirm_count=0,
                expires_at=expires.isoformat(),
                reference_time=ref,
            )
            hid = f"hz-{uuid.uuid4().hex[:10]}"
            clean_note = note.strip()[:320] if note else None
            geog_expr = (
                "ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography"
                if (lat is not None and lon is not None)
                else "NULL"
            )
            params: list[Any] = [hid, hazard_type, edge_id]
            if lat is not None and lon is not None:
                params.extend([lon, lat])
            params.extend(
                [
                    lat, lon, clean_note, source_type, severity, "pending",
                    trust, prov, 0, 0, dup, submitted_by, ref, expires, ref,
                ]
            )
            conn.execute(
                f"""
                INSERT INTO public.hazard_reports_v2 (
                    id, type, edge_id, location, lat, lon, note, source_type, severity, status,
                    trust_score, provisional_warning, confirm_count, dispute_count,
                    duplicate_of, submitted_by, created_at, expires_at, updated_at
                ) VALUES (%s,%s,%s,{geog_expr},%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                params,
            )
            conn.execute(
                "INSERT INTO public.hazard_audit_log "
                "(id, hazard_id, actor_id, action, from_status, to_status, note, created_at) "
                "VALUES (%s,%s,%s,'create',NULL,'pending',%s,%s)",
                (f"aud-{uuid.uuid4().hex[:10]}", hid, submitted_by, f"duplicate_of={dup}" if dup else "initial submission", ref),
            )
            row = conn.execute("SELECT * FROM public.hazard_reports_v2 WHERE id=%s", (hid,)).fetchone()
            conn.commit()
            return self._row_to_dict(row, include_private=True)

    def confirm_or_dispute(
        self,
        *,
        hazard_id: str,
        user_id: str,
        vote: ConfirmationVote,
        note: str | None = None,
        reference_time: datetime | None = None,
    ) -> dict[str, Any]:
        ref = reference_time or datetime.now(timezone.utc)
        with self._connect() as conn:
            self._expire_stale(conn, ref)
            row = conn.execute("SELECT * FROM public.hazard_reports_v2 WHERE id=%s FOR UPDATE", (hazard_id,)).fetchone()
            if row is None:
                raise HazardStoreError(404, "HAZARD_NOT_FOUND", f"Hazard '{hazard_id}' not found.")
            cur_status: HazardLifecycleStatus = row["status"]
            if cur_status in ("resolved", "expired"):
                raise HazardStoreError(409, "INVALID_STATE_TRANSITION", f"Cannot update terminal hazard '{cur_status}'.")
            if str(row["submitted_by"]) == str(user_id):
                raise HazardStoreError(403, "SELF_CONFIRMATION_FORBIDDEN", "Reporters cannot confirm/dispute their own report.")
            exists = conn.execute(
                "SELECT id FROM public.hazard_confirmations WHERE hazard_id=%s AND user_id=%s",
                (hazard_id, user_id),
            ).fetchone()
            if exists:
                raise HazardStoreError(409, "ALREADY_CONFIRMED", "Already submitted feedback for this hazard.")

            conn.execute(
                "INSERT INTO public.hazard_confirmations (id, hazard_id, user_id, vote, note, created_at) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (f"cnf-{uuid.uuid4().hex[:10]}", hazard_id, user_id, vote, note.strip()[:240] if note else None, ref),
            )
            confirms = conn.execute(
                "SELECT COUNT(*) AS cnt FROM public.hazard_confirmations WHERE hazard_id=%s AND vote='confirm'",
                (hazard_id,),
            ).fetchone()["cnt"]
            disputes = conn.execute(
                "SELECT COUNT(*) AS cnt FROM public.hazard_confirmations WHERE hazard_id=%s AND vote='dispute'",
                (hazard_id,),
            ).fetchone()["cnt"]
            new_status: HazardLifecycleStatus = cur_status
            if disputes >= 2 and disputes >= confirms and cur_status in ("pending", "verified"):
                new_status = "disputed"
            crt_iso = row["created_at"].isoformat() if hasattr(row["created_at"], "isoformat") else str(row["created_at"])
            exp_iso = row["expires_at"].isoformat() if hasattr(row["expires_at"], "isoformat") else str(row["expires_at"])
            trust = compute_trust_score(
                status=new_status,
                confirm_count=int(confirms),
                dispute_count=int(disputes),
                reporter_authenticated=True,
                created_at=crt_iso,
                expires_at=exp_iso,
                reference_time=ref,
            )
            prov = is_provisional_warning(
                hazard_type=row["type"],
                status=new_status,
                trust_score=trust,
                reporter_authenticated=True,
                confirm_count=int(confirms),
                expires_at=exp_iso,
                reference_time=ref,
            )
            conn.execute(
                "UPDATE public.hazard_reports_v2 "
                "SET status=%s, trust_score=%s, provisional_warning=%s, confirm_count=%s, dispute_count=%s, updated_at=%s "
                "WHERE id=%s",
                (new_status, trust, prov, int(confirms), int(disputes), ref, hazard_id),
            )
            conn.execute(
                "INSERT INTO public.hazard_audit_log "
                "(id, hazard_id, actor_id, action, from_status, to_status, note, created_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (f"aud-{uuid.uuid4().hex[:10]}", hazard_id, user_id, f"vote_{vote}", cur_status, new_status, note.strip()[:240] if note else None, ref),
            )
            updated = conn.execute("SELECT * FROM public.hazard_reports_v2 WHERE id=%s", (hazard_id,)).fetchone()
            conn.commit()
            return self._row_to_dict(updated, include_private=False)

    def transition_status(
        self,
        *,
        hazard_id: str,
        target_status: HazardLifecycleStatus,
        reviewer_id: str,
        reviewer_note: str | None = None,
        expires_hours: int | None = None,
        reference_time: datetime | None = None,
    ) -> dict[str, Any]:
        ref = reference_time or datetime.now(timezone.utc)
        with self._connect() as conn:
            self._expire_stale(conn, ref)
            row = conn.execute("SELECT * FROM public.hazard_reports_v2 WHERE id=%s FOR UPDATE", (hazard_id,)).fetchone()
            if row is None:
                raise HazardStoreError(404, "HAZARD_NOT_FOUND", f"Hazard '{hazard_id}' not found.")
            cur_status: HazardLifecycleStatus = row["status"]
            if not is_transition_allowed(cur_status, target_status):
                raise HazardStoreError(409, "INVALID_STATE_TRANSITION", f"Transition '{cur_status}' -> '{target_status}' not allowed.")
            new_expires = ref + timedelta(hours=int(expires_hours)) if expires_hours is not None else row["expires_at"]
            crt_iso = row["created_at"].isoformat() if hasattr(row["created_at"], "isoformat") else str(row["created_at"])
            exp_iso = new_expires.isoformat() if hasattr(new_expires, "isoformat") else str(new_expires)
            trust = compute_trust_score(
                status=target_status,
                confirm_count=int(row["confirm_count"]),
                dispute_count=int(row["dispute_count"]),
                reporter_authenticated=True,
                created_at=crt_iso,
                expires_at=exp_iso,
                reference_time=ref,
            )
            prov = is_provisional_warning(
                hazard_type=row["type"],
                status=target_status,
                trust_score=trust,
                reporter_authenticated=True,
                confirm_count=int(row["confirm_count"]),
                expires_at=exp_iso,
                reference_time=ref,
            )
            conn.execute(
                "UPDATE public.hazard_reports_v2 "
                "SET status=%s, trust_score=%s, provisional_warning=%s, expires_at=%s, updated_at=%s, "
                "reviewer_id=%s, reviewer_note=%s, reviewed_at=%s WHERE id=%s",
                (target_status, trust, prov, new_expires, ref, reviewer_id, reviewer_note.strip()[:320] if reviewer_note else None, ref, hazard_id),
            )
            conn.execute(
                "INSERT INTO public.hazard_audit_log "
                "(id, hazard_id, actor_id, action, from_status, to_status, note, created_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (f"aud-{uuid.uuid4().hex[:10]}", hazard_id, reviewer_id, f"moderate_{target_status}", cur_status, target_status, reviewer_note.strip()[:320] if reviewer_note else None, ref),
            )
            updated = conn.execute("SELECT * FROM public.hazard_reports_v2 WHERE id=%s", (hazard_id,)).fetchone()
            conn.commit()
            return self._row_to_dict(updated, include_private=True)

    def list_hazards(
        self,
        *,
        status: str | None = None,
        include_private: bool = False,
        limit: int = 50,
        reference_time: datetime | None = None,
    ) -> list[dict[str, Any]]:
        ref = reference_time or datetime.now(timezone.utc)
        with self._connect() as conn:
            self._expire_stale(conn, ref)
            if status and status != "all":
                rows = conn.execute(
                    "SELECT * FROM public.hazard_reports_v2 WHERE status=%s ORDER BY created_at DESC LIMIT %s",
                    (status, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM public.hazard_reports_v2 ORDER BY created_at DESC LIMIT %s",
                    (int(limit),),
                ).fetchall()
            conn.commit()
            return [self._row_to_dict(r, include_private=include_private) for r in rows]

    def list_active_for_routing(self, *, reference_time: datetime | None = None) -> list[dict[str, Any]]:
        ref = reference_time or datetime.now(timezone.utc)
        with self._connect() as conn:
            self._expire_stale(conn, ref)
            rows = conn.execute(
                "SELECT * FROM public.hazard_reports_v2 "
                "WHERE status IN ('verified','disputed','pending') ORDER BY updated_at DESC LIMIT 500"
            ).fetchall()
            conn.commit()
            return [self._row_to_dict(r, include_private=False) for r in rows]

    def get_audit_log(self, hazard_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM public.hazard_audit_log WHERE hazard_id=%s ORDER BY created_at ASC",
                (hazard_id,),
            ).fetchall()
            return [
                {
                    **dict(r),
                    "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"]),
                }
                for r in rows
            ]


def create_hazard_store(
    sqlite_path: Path,
    database_url: str,
    *,
    environment: str = "development",
) -> SQLiteHazardTrustStore | PostgresHazardTrustStore:
    """Select PostgreSQL/PostGIS when migration 004 is applied; fail fast in production!

    NEVER silently falls back to ephemeral SQLite when ENVIRONMENT=production.
    """
    import logging as _logging

    _log = _logging.getLogger("saferoute.hazards")
    is_prod = environment.strip().lower() == "production"
    url = (database_url or "").strip()

    if not url:
        if is_prod:
            raise RuntimeError(
                "DATABASE_URL is required in production; refusing ephemeral SQLite fallback for hazard_reports_v2."
            )
        return SQLiteHazardTrustStore(sqlite_path)

    import psycopg

    with psycopg.connect(url, connect_timeout=8) as conn:
        exists = conn.execute("SELECT to_regclass('public.hazard_reports_v2')").fetchone()[0]

    if exists is not None:
        _log.info("Using persistent PostgresHazardTrustStore (migration 004 active).")
        return PostgresHazardTrustStore(url)

    if is_prod:
        raise RuntimeError(
            "Migration 004 (public.hazard_reports_v2) is NOT applied in PostgreSQL. "
            "Refusing silent fallback to ephemeral SQLite in production. "
            "Run backend/migrations/004_hazard_trust_and_verification.sql after review."
        )

    _log.warning(
        "Migration 004 (public.hazard_reports_v2) not yet applied in Postgres; "
        "using local SQLiteHazardTrustStore for development ONLY."
    )
    return SQLiteHazardTrustStore(sqlite_path)
