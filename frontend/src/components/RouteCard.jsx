import React from "react";
import { AlertTriangle, CheckCircle2, Info, ShieldAlert } from "lucide-react";

const EV_BADGE_MAP = {
  sufficient: { label: "Sufficient", className: "sufficient", Icon: CheckCircle2 },
  limited: { label: "Limited", className: "limited", Icon: Info },
  insufficient_evidence: { label: "Insufficient", className: "insufficient", Icon: ShieldAlert },
};

/**
 * RouteCard — Screen 02 comparison card showing ETA, distance, exposure, score, and confidence together.
 */
export default function RouteCard({ route, selected, onSelect }) {
  const kindClass =
    route.kind === "lower_estimated_risk"
      ? "lower-risk"
      : route.kind === "balanced"
      ? "balanced"
      : route.kind === "shortest_distance"
      ? "shortest-distance"
      : "fastest";
  const evSummary = route.evidence_summary;
  const evBadge = evSummary ? EV_BADGE_MAP[evSummary.evidence_status] : null;
  const BadgeIcon = evBadge ? evBadge.Icon : null;
  const classes = [
    "route-card",
    kindClass,
    selected ? "selected" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <button type="button" className={classes} onClick={() => onSelect(route.route_id)} aria-pressed={selected}>
      <div className="route-card-top">
        <span className="route-label">
          <span className={`swatch-line ${kindClass}`} aria-hidden="true" />
          {route.label}
        </span>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
          {route.eligible_within_cap === false && (
            <span className="status-pill unobserved">Over cap</span>
          )}
          {evBadge ? (
            <span className={`ev-status-pill ${evBadge.className}`}>
              <BadgeIcon size={12} aria-hidden="true" />
              {evBadge.label}
            </span>
          ) : route.risk_estimate_uncertain ? (
            <span className="status-pill unobserved" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
              <AlertTriangle size={12} aria-hidden="true" />
              Uncertain
            </span>
          ) : null}
        </span>
      </div>

      <div className="route-stats">
        {route.travel_min.toFixed(1)} min · {route.distance_km.toFixed(1)} km ·{" "}
        {route.exposure_risk_min.toFixed(1)} risk-min
        {evSummary?.evidence_status === "insufficient_evidence" && " (time × prior)"}
      </div>

      <div className="route-metrics">
        {evSummary?.evidence_status === "insufficient_evidence"
          ? `Neutral prior ${route.score.toFixed(0)}/100 (not safety %) | Conf ${route.confidence.toFixed(0)}/100`
          : `Risk proxy ${route.score.toFixed(0)}/100 (not safety %) | Conf ${route.confidence.toFixed(0)}/100`}
        {route.overhead_min > 0.05 && ` · +${route.overhead_min.toFixed(1)} min (+${route.overhead_pct.toFixed(0)}%)`}
      </div>
      {route.is_combined && Array.isArray(route.labels) && route.labels.length > 1 && (
        <div className="meta-text" style={{ fontSize: 11, marginTop: 4 }}>
          Matches {route.labels.length} objectives: {route.labels.join(", ")}
        </div>
      )}
      {evSummary && (
        <div className="route-ev-line">
          Base {Number(evSummary.base_safety_score).toFixed(0)} · EvConf{" "}
          {Number(evSummary.evidence_confidence_score).toFixed(0)} · Adj{" "}
          {Number(evSummary.uncertainty_adjusted_score).toFixed(0)}
          {evSummary.unknown_distance_share > 0 &&
            ` · ${Math.round(evSummary.unknown_distance_share * 100)}% unknown`}
        </div>
      )}
    </button>
  );
}
