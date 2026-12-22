import React, { useState } from "react";
import { Clock, CloudRain } from "lucide-react";
import { compareDeparturesV2 } from "../api/client.js";
import StatusBanner from "./StatusBanner.jsx";

function fmtTime(iso) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString([], {
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

/**
 * ArrivalRiskPanel — Phase 5 departure-time comparison using hourly Open-Meteo forecasts.
 * Clearly displays forecast timestamps, uncertainty/quality, and non-flooding limitations.
 */
export default function ArrivalRiskPanel({ origin, destination, travelMode }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const handleLoad = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await compareDeparturesV2({
        origin: { lat: Number(origin.lat), lon: Number(origin.lon) },
        destination: { lat: Number(destination.lat), lon: Number(destination.lon) },
        mode: travelMode,
        offset_hours: [0, 2, 6, 12],
      });
      setData(res);
    } catch (err) {
      setError(err.message || "Could not load departure-time forecast comparison.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="mode-compare-card" aria-label="Arrival-time forecast comparison">
      <div className="mode-compare-head" style={{ marginBottom: 6 }}>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 5, fontWeight: 700, fontSize: 13 }}>
          <Clock size={14} aria-hidden="true" />
          Arrival-Time Forecast Risk
        </span>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={handleLoad}
          disabled={loading}
        >
          <CloudRain size={13} aria-hidden="true" />
          {loading ? "Loading…" : data ? "Refresh" : "Compare times"}
        </button>
      </div>

      {error && <StatusBanner tone="amber" message={error} />}

      {!data && !error && (
        <div className="meta-text" style={{ fontSize: 12 }}>
          Compare heuristic weather-risk exposure across departure times (Now, +2h, +6h, +12h) using segment arrival times.
        </div>
      )}

      {data && Array.isArray(data.comparisons) && (
        <div className="mode-compare-list" style={{ marginTop: 6 }}>
          {data.comparisons.map((c, idx) => {
            const firstSeg = c.segments?.[0];
            return (
              <div key={`${c.departure_time}-${idx}`} className="mode-compare-row">
                <div className="mode-compare-head">
                  <strong>Depart {fmtTime(c.departure_time)}</strong>
                  <span className="mode-compare-badge">
                    Hazard {(c.avg_weather_hazard * 100).toFixed(0)}/100 · Q{" "}
                    {Math.round(c.avg_forecast_quality * 100)}%
                  </span>
                </div>
                <div className="meta-text" style={{ fontSize: 12 }}>
                  ETA {fmtTime(c.estimated_arrival_time)} ({c.travel_min.toFixed(1)} min) ·{" "}
                  {firstSeg?.condition || "—"}
                  {firstSeg?.precipitation_mm != null ? ` · ${firstSeg.precipitation_mm} mm/h` : ""}
                  {firstSeg?.visibility_m != null ? ` · Vis ${(firstSeg.visibility_m / 1000).toFixed(1)} km` : ""}
                  {c.hazard_delta_vs_first !== 0 &&
                    ` · ${c.hazard_delta_vs_first > 0 ? "+" : ""}${(c.hazard_delta_vs_first * 100).toFixed(0)} pts vs now`}
                </div>
                <div className="meta-text" style={{ fontSize: 11 }}>
                  Status: {c.source_statuses?.join(", ")} · Peak {(c.peak_weather_hazard * 100).toFixed(0)}/100
                  {c.fetched_timestamps?.[0] ? ` · Fetched ${fmtTime(c.fetched_timestamps[0])}` : ""}
                </div>
              </div>
            );
          })}
          <div className="profile-hint-tag" style={{ marginTop: 4 }}>
            {data.disclaimer}
          </div>
        </div>
      )}
    </section>
  );
}
