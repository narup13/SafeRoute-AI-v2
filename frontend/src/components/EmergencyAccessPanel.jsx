import React, { useState } from "react";
import { Building2, Shield, ShieldAlert } from "lucide-react";
import { assessEmergencyAccessV2 } from "../api/client.js";
import StatusBanner from "./StatusBanner.jsx";

function FacilityRow({ label, item, Icon }) {
  if (!item) {
    return (
      <div className="mode-compare-row">
        <div className="mode-compare-head">
          <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
            <Icon size={13} aria-hidden="true" />
            <strong>{label}</strong>
          </span>
          <span className="mode-compare-badge">None reachable</span>
        </div>
      </div>
    );
  }
  return (
    <div className="mode-compare-row">
      <div className="mode-compare-head">
        <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
          <Icon size={13} aria-hidden="true" />
          <strong>{item.name}</strong>
        </span>
        <span className={`ev-status-pill ${item.is_verified ? "sufficient" : "limited"}`}>
          {item.is_verified ? "Verified location" : "Unverified map record"}
        </span>
      </div>
      <div className="meta-text" style={{ fontSize: 12 }}>
        Road {item.road_distance_km?.toFixed(2)} km · ~{item.estimated_travel_min?.toFixed(1)} min
        {item.straight_line_km != null ? ` (direct ${item.straight_line_km.toFixed(2)} km)` : ""}
      </div>
      <div className="meta-text" style={{ fontSize: 11 }}>
        {item.open_status_verified
          ? "Operational status supported by verified source."
          : "Open/staffed status NOT verified — do not assume available."}
      </div>
    </div>
  );
}

/**
 * EmergencyAccessPanel — Phase 6 road-network emergency facility accessibility along selected route.
 * Never claims unverified facilities are open, staffed, or guarantee emergency response.
 */
export default function EmergencyAccessPanel({ selectedRoute, travelMode }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  if (!selectedRoute) return null;

  const handleCheck = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await assessEmergencyAccessV2({
        edge_ids: selectedRoute.edge_ids || [],
        coordinates: selectedRoute.geometry?.coordinates || [],
        mode: travelMode,
      });
      setData(res);
    } catch (err) {
      setError(err.message || "Could not assess emergency accessibility.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="mode-compare-card" aria-label="Emergency facility accessibility">
      <div className="mode-compare-head" style={{ marginBottom: 6 }}>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 5, fontWeight: 700, fontSize: 13 }}>
          <ShieldAlert size={14} aria-hidden="true" />
          Emergency Accessibility Along Route
        </span>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={handleCheck}
          disabled={loading}
        >
          {loading ? "Checking…" : data ? "Refresh" : "Check access"}
        </button>
      </div>

      {error && (
        <StatusBanner
          tone="amber"
          message={error}
          action={
            <button type="button" className="btn btn-secondary btn-sm" onClick={handleCheck}>
              Retry
            </button>
          }
        />
      )}

      {!data && !error && (
        <div className="meta-text" style={{ fontSize: 12 }}>
          Calculate legal road-network distance and ETA to mapped hospitals, police stations, and verified assistance locations.
        </div>
      )}

      {data && (
        <div className="mode-compare-list" style={{ marginTop: 6 }}>
          <div className="meta-text" style={{ fontSize: 12 }}>
            Tier: <strong style={{ textTransform: "capitalize" }}>{String(data.accessibility_tier).replace(/_/g, " ")}</strong> ·{" "}
            {data.reachable_count} reachable / {data.unreachable_count} unreachable ·{" "}
            {data.verified_count} verified / {data.unverified_count} unverified
          </div>
          {data.accessibility_tier === "no_facilities_mapped" ? (
            <StatusBanner
              tone="info"
              message="No emergency facilities are loaded in the active snapshot yet."
            />
          ) : (
            <>
              <FacilityRow label="Nearest hospital" item={data.nearest_hospital} Icon={Building2} />
              <FacilityRow label="Nearest police" item={data.nearest_police} Icon={Shield} />
              {data.nearest_assistance && (
                <FacilityRow label="Verified assistance" item={data.nearest_assistance} Icon={ShieldAlert} />
              )}
            </>
          )}
          <div className="profile-hint-tag" style={{ marginTop: 4 }}>
            {data.emergency_notice} {data.limitations?.[0]}
          </div>
        </div>
      )}
    </section>
  );
}
