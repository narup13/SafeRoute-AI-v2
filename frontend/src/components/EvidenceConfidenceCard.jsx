import React from "react";
import { AlertTriangle, CheckCircle2, Info, ShieldAlert } from "lucide-react";

const STATUS_META = {
  sufficient: {
    label: "Sufficient evidence",
    className: "sufficient",
    Icon: CheckCircle2,
  },
  limited: {
    label: "Limited evidence",
    className: "limited",
    Icon: Info,
  },
  insufficient_evidence: {
    label: "Insufficient evidence",
    className: "insufficient",
    Icon: ShieldAlert,
  },
};

function QualityBar({ label, value }) {
  const pct = Math.max(0, Math.min(100, Math.round((Number(value) || 0) * 100)));
  return (
    <div className="ev-bar-row">
      <div className="ev-bar-head">
        <span>{label}</span>
        <span className="ev-bar-pct">{pct}%</span>
      </div>
      <div
        className="ev-bar-track"
        role="progressbar"
        aria-label={label}
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div
          className={`ev-bar-fill ${pct < 40 ? "low" : pct < 65 ? "mid" : "high"}`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

/**
 * EvidenceConfidenceCard — Displays the three separate v2.0 heuristic scores,
 * four evidence quality components, unknown distance share, conflicts, and disclaimer.
 */
export default function EvidenceConfidenceCard({ summary }) {
  if (!summary) return null;

  const meta = STATUS_META[summary.evidence_status] || STATUS_META.limited;
  const StatusIcon = meta.Icon;
  const comps = summary.components || {
    coverage: 0,
    freshness: 0,
    source_reliability: 0,
    agreement: 0,
  };
  const unknownPct = Math.round((Number(summary.unknown_distance_share) || 0) * 100);

  return (
    <section className="ev-card" aria-label="Evidence confidence breakdown">
      <div className="ev-card-header">
        <span className="ev-card-title">Evidence-Aware Breakdown</span>
        <span className={`ev-status-pill ${meta.className}`}>
          <StatusIcon size={13} aria-hidden="true" />
          {meta.label}
        </span>
      </div>

      <div className="ev-score-grid">
        <div className="ev-score-tile">
          <div className="ev-score-label">Base safety proxy</div>
          <div className="ev-score-val">{Number(summary.base_safety_score).toFixed(1)}</div>
          <div className="ev-score-sub">/ 100</div>
        </div>
        <div className="ev-score-tile">
          <div className="ev-score-label">Evidence confidence</div>
          <div className="ev-score-val">{Number(summary.evidence_confidence_score).toFixed(1)}</div>
          <div className="ev-score-sub">/ 100</div>
        </div>
        <div className="ev-score-tile highlight">
          <div className="ev-score-label">Uncertainty-adjusted</div>
          <div className="ev-score-val">{Number(summary.uncertainty_adjusted_score).toFixed(1)}</div>
          <div className="ev-score-sub">/ 100</div>
        </div>
      </div>

      <div className="ev-bars">
        <QualityBar label="Coverage" value={comps.coverage} />
        <QualityBar label="Freshness" value={comps.freshness} />
        <QualityBar label="Source reliability" value={comps.source_reliability} />
        <QualityBar label="Agreement" value={comps.agreement} />
      </div>

      <div className="ev-meta-row">
        <span>Unknown/sparse road distance: <strong>{unknownPct}%</strong></span>
        <span className={`ev-origin-tag ${summary.has_synthetic_data ? "synthetic" : "observed"}`}>
          {summary.has_synthetic_data ? "Includes synthetic demo data" : "Observed/OSM provenance"}
        </span>
      </div>

      {summary.conflict_count > 0 && (
        <div className="ev-warning-line" role="alert">
          <AlertTriangle size={14} aria-hidden="true" />
          <span>
            Conflicting reports on {summary.conflict_count} segment(s)
            {summary.conflicting_factors?.length
              ? ` (${summary.conflicting_factors.join(", ")})`
              : ""}
            .
          </span>
        </div>
      )}

      {Array.isArray(summary.structured_explanations) && summary.structured_explanations.length > 0 && (
        <ul className="ev-expl-list">
          {summary.structured_explanations.map((item, idx) => (
            <li key={`${item.code || "exp"}-${idx}`}>{item.message}</li>
          ))}
        </ul>
      )}

      <p className="ev-disclaimer">
        {summary.disclaimer ||
          "Heuristic evidence-aware risk proxy — not a validated probability or ML prediction."}
      </p>
    </section>
  );
}
