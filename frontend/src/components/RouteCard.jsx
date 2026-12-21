import React from "react";
import { AlertTriangle } from "lucide-react";

/**
 * RouteCard — Screen 02 comparison card showing ETA, distance, exposure, score, and confidence together.
 */
export default function RouteCard({ route, selected, onSelect }) {
  const isLowerRisk = route.kind === "lower_estimated_risk";
  const classes = [
    "route-card",
    isLowerRisk ? "lower-risk" : "fastest",
    selected ? "selected" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <button type="button" className={classes} onClick={() => onSelect(route.route_id)} aria-pressed={selected}>
      <div className="route-card-top">
        <span className="route-label">
          <span className={`swatch-line ${isLowerRisk ? "lower-risk" : "fastest"}`} aria-hidden="true" />
          {route.label}
        </span>
        {route.risk_estimate_uncertain && (
          <span className="status-pill unobserved" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
            <AlertTriangle size={12} aria-hidden="true" />
            Uncertain
          </span>
        )}
      </div>

      <div className="route-stats">
        {route.travel_min.toFixed(1)} min · {route.distance_km.toFixed(1)} km ·{" "}
        {route.exposure_risk_min.toFixed(1)} risk-min
      </div>

      <div className="route-metrics">
        Risk proxy {route.score.toFixed(0)}/100 (not safety %) | Conf {route.confidence.toFixed(0)}/100
        {route.overhead_min > 0.05 && ` · +${route.overhead_min.toFixed(1)} min (+${route.overhead_pct.toFixed(0)}%)`}
      </div>
    </button>
  );
}
