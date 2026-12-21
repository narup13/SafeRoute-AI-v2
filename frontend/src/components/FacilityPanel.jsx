import React from "react";
import { Building2, ExternalLink, Shield } from "lucide-react";
import StatusBanner from "./StatusBanner.jsx";

/**
 * Screen 06 — Nearby support [P1] (FacilityPanel)
 * Displays mapped hospitals & police stations with source age and unverified availability warning.
 */
export default function FacilityPanel({
  t,
  facilitiesData,
  loading,
  error,
  selectedFacilityId,
  onSelectFacility,
  onRetry,
}) {
  const facilities = facilitiesData?.facilities || [];
  const selected = facilities.find((f) => f.id === selectedFacilityId) || null;

  return (
    <div className="form-stack">
      <div>
        <h1 className="screen-heading">{t?.supportHeading || "Nearby support [P1]"}</h1>
        <p className="screen-lead">{t?.supportLead || "Mapped emergency facilities (demo reference locations)."}</p>
      </div>

      <StatusBanner
        tone="amber"
        message={
          facilitiesData?.warning ||
          "Availability not verified. Do not assume mapped facilities are open, staffed, or reachable."
        }
      />

      {loading && <div className="meta-text">Loading mapped facilities…</div>}

      {error && (
        <StatusBanner
          tone="danger"
          message={error.message}
          action={
            <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
              Retry
            </button>
          }
        />
      )}

      <div className="form-stack" style={{ gap: 8 }}>
        {!loading && !error && facilities.length === 0 && (
          <StatusBanner
            tone="info"
            title="No mapped facilities in this snapshot"
            message="The active real OSM snapshot does not include hospitals or police stations yet. Run scripts/fetch_facilities_osm.py to load real OSM locations."
          />
        )}
        {facilities.map((fac) => {
          const isHospital = fac.category === "hospital";
          return (
            <button
              key={fac.id}
              type="button"
              className={`facility-card ${selectedFacilityId === fac.id ? "selected" : ""}`}
              style={{ textAlign: "left", width: "100%", cursor: "pointer" }}
              onClick={() => onSelectFacility(fac.id)}
            >
              <div style={{ display: "flex", gap: 10 }}>
                <div
                  className={`marker-badge ${isHospital ? "marker-h" : "marker-p"}`}
                  style={{ width: 32, height: 32, flexShrink: 0 }}
                  aria-hidden="true"
                >
                  {isHospital ? <Building2 size={16} /> : <Shield size={16} />}
                </div>
                <div>
                  <div style={{ fontWeight: 700, color: "#142B3D", fontSize: 15 }}>
                    {fac.name}
                  </div>
                  <div className="meta-text">
                    {fac.address_hint} · status unknown
                  </div>
                  <div style={{ fontSize: 12, color: "#536575", marginTop: 2 }}>
                    Snapshot: {fac.observed_at?.slice(0, 10) || "unknown"}
                  </div>
                </div>
              </div>
            </button>
          );
        })}
      </div>

      {selected && (
        <a
          className="btn btn-primary"
          style={{ textDecoration: "none" }}
          href={`https://www.openstreetmap.org/?mlat=${selected.location.lat}&mlon=${selected.location.lon}#map=16/${selected.location.lat}/${selected.location.lon}`}
          target="_blank"
          rel="noreferrer"
        >
          <ExternalLink size={17} aria-hidden="true" />
          {t?.openFacilityOsm || "Open selected facility on OSM"}
        </a>
      )}

      <div className="meta-text" style={{ textAlign: "center", fontWeight: 600 }}>
        {t?.emergencyNotice || facilitiesData?.emergency_notice || "In an emergency, call local services (112)."}
      </div>
    </div>
  );
}
