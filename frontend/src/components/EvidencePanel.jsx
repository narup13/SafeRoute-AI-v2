import React from "react";
import { AlertTriangle, Database, ExternalLink } from "lucide-react";
import { buildGoogleMapsUrl, buildOpenStreetMapUrl } from "../api/client.js";
import EvidenceConfidenceCard from "./EvidenceConfidenceCard.jsx";

/**
 * Screen 03 — Why this route? (EvidencePanel)
 * Displays score, confidence, synthetic badge, up to 3 factor differences, hotspot, source button, and Maps handoff.
 */
export default function EvidencePanel({
  t,
  result,
  selectedRoute,
  travelMode = "drive",
  onOpenSources,
  onBackToCompare,
}) {
  if (!result || !selectedRoute) {
    return (
      <div className="form-stack">
        <h1 className="screen-heading">{t.whyHeading}</h1>
        <p className="screen-lead">Compare routes first to inspect segment evidence and confidence.</p>
      </div>
    );
  }

  const mapsUrl = buildGoogleMapsUrl(selectedRoute, travelMode);
  const osmUrl = buildOpenStreetMapUrl(selectedRoute, travelMode);

  return (
    <div className="form-stack">
      <div>
        <h1 className="screen-heading">{t.whyHeading}</h1>
        <p className="screen-lead">{selectedRoute.label}</p>
      </div>

      <div className="summary-box">
        <div className="summary-score">
          {selectedRoute.score.toFixed(0)} / 100 {t.estimatedScore}
        </div>
        <div className="summary-conf">
          {selectedRoute.confidence.toFixed(0)} / 100 {t.evidenceConf}
        </div>
        <div className="meta-text" style={{ marginTop: 4 }}>
          {result.is_synthetic ? "Synthetic snapshot · demo" : "Observed snapshot"} ·{" "}
          {result.snapshot.model_version}
        </div>
      </div>

      <EvidenceConfidenceCard summary={selectedRoute.evidence_summary || result.evidence_summary} />

      {Array.isArray(result.reasons) && result.reasons.length > 0 && (
        <div>
          <div className="field-label">{t.factorDiffs}</div>
          <div className="form-stack" style={{ gap: 8 }}>
            {result.reasons.map((item) => (
              <div key={item.factor} className="factor-card">
                <div className="factor-card-head">
                  <span>{item.title}</span>
                  <span className={`status-pill ${item.status}`}>
                    {item.status === "observed"
                      ? "Observed"
                      : item.status === "partial"
                      ? "Partial"
                      : "Unobserved"}
                  </span>
                </div>
                <div className="meta-text" style={{ marginTop: 4 }}>{item.summary}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {Array.isArray(selectedRoute.risk_breakdown) && selectedRoute.risk_breakdown.length > 0 && (
        <div>
          <div className="field-label">Top Risk &amp; Uncertainty Segments</div>
          <div className="form-stack" style={{ gap: 6 }}>
            {selectedRoute.risk_breakdown.map((seg) => (
              <div key={seg.edge_id} className="factor-card">
                <div className="factor-card-head">
                  <span>{seg.name}</span>
                  <span className={`ev-status-pill ${seg.evidence_status === "insufficient_evidence" ? "insufficient" : seg.evidence_status}`}>
                    {seg.evidence_status === "insufficient_evidence" ? "Insufficient" : seg.evidence_status}
                  </span>
                </div>
                <div className="meta-text" style={{ marginTop: 3 }}>
                  {seg.travel_min.toFixed(1)} min · {(seg.length_m / 1000).toFixed(2)} km · Risk{" "}
                  {seg.risk.toFixed(2)} · Uncertainty {seg.uncertainty.toFixed(2)} · Conf{" "}
                  {Number(seg.evidence_confidence_score).toFixed(0)}/100
                </div>
                {seg.missing_factors?.length > 0 && (
                  <div className="meta-text" style={{ fontSize: 12 }}>
                    Missing (prior 0.50): {seg.missing_factors.join(", ")}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {selectedRoute.hotspot && (
        <div className="hotspot-card" role="note">
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700 }}>
            <AlertTriangle size={16} aria-hidden="true" />
            Hotspot: segment {selectedRoute.hotspot.edge_id}
          </div>
          <div style={{ fontSize: 14, marginTop: 4 }}>
            {selectedRoute.hotspot.name} · {selectedRoute.hotspot.travel_min.toFixed(1)} min ·
            Risk {selectedRoute.hotspot.risk.toFixed(2)} · Conf {selectedRoute.hotspot.confidence.toFixed(0)}/100
          </div>
          {selectedRoute.hotspot.missing_factors.length > 0 && (
            <div style={{ fontSize: 13, marginTop: 4 }}>
              Missing/expired: {selectedRoute.hotspot.missing_factors.join(", ")}
            </div>
          )}
          <div style={{ fontSize: 13, marginTop: 4 }}>Review evidence before travel.</div>
        </div>
      )}

      {mapsUrl && (
        <a
          className="btn btn-primary"
          style={{ textDecoration: "none" }}
          href={mapsUrl}
          target="_blank"
          rel="noreferrer"
        >
          <ExternalLink size={17} aria-hidden="true" />
          {t.openGoogleMaps}
        </a>
      )}

      {osmUrl && (
        <a
          className="btn btn-secondary"
          style={{ textDecoration: "none" }}
          href={osmUrl}
          target="_blank"
          rel="noreferrer"
        >
          <ExternalLink size={17} aria-hidden="true" />
          {t.openOsmDirections || "Open in OpenStreetMap directions"}
        </a>
      )}

      <button type="button" className="btn btn-secondary" onClick={onOpenSources}>
        <Database size={17} aria-hidden="true" />
        {t.viewSources}
      </button>

      <button type="button" className="btn btn-secondary" onClick={onBackToCompare}>
        {t.backToCompare}
      </button>

      <div className="meta-text" style={{ textAlign: "center" }}>
        {t.riskProxyNote}
      </div>
    </div>
  );
}
