import React, { useEffect } from "react";
import { X } from "lucide-react";

/**
 * Source metadata & provenance modal opened from Screen 03 ("View source details").
 */
export default function SourceModal({ dataStatus, loading, error, onClose }) {
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="sources-title">
      <div className="modal-card">
        <div className="modal-header">
          <h2 id="sources-title" style={{ margin: 0, fontSize: 20, color: "#142B3D" }}>
            Sources &amp; Data Quality
          </h2>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={onClose}
            aria-label="Close source details"
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        {loading && <div className="meta-text">Loading source metadata…</div>}
        {error && <div className="inline-error">{error.message}</div>}

        {dataStatus && (
          <>
            <div className="summary-box">
              <div style={{ fontWeight: 700, color: "#142B3D" }}>
                Snapshot: {dataStatus.snapshot.id}
              </div>
              <div className="meta-text">
                Mode:{" "}
                <strong>
                  {dataStatus.is_synthetic
                    ? "Synthetic DEMO"
                    : dataStatus.overall_avg_confidence < 60
                    ? "Observed graph (sparse evidence)"
                    : "Observed"}
                </strong>{" "}
                · Edges: {dataStatus.total_edges} ({dataStatus.closed_edges} closed) · Avg
                confidence: {dataStatus.overall_avg_confidence}/100
              </div>
            </div>

            <div>
              <div className="field-label">Factor coverage</div>
              <div className="form-stack" style={{ gap: 6 }}>
                {dataStatus.factors.map((f) => {
                  const pillCls =
                    f.coverage_pct >= 80
                      ? "observed"
                      : f.coverage_pct > 0
                      ? "partial"
                      : "unobserved";
                  return (
                    <div key={f.factor} className="factor-card">
                      <div className="factor-card-head">
                        <span>
                          {f.label} (w={f.weight})
                        </span>
                        <span className={`status-pill ${pillCls}`}>{f.coverage_pct}% valid</span>
                      </div>
                      <div className="meta-text" style={{ marginTop: 2 }}>
                        {f.observed_edges}/{f.total_edges} edges · Expired: {f.expired_records}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            <div>
              <div className="field-label">Provenance</div>
              <div className="form-stack" style={{ gap: 6 }}>
                {dataStatus.sources.map((src) => (
                  <div key={src.id} className="report-item">
                    <div style={{ fontWeight: 600, color: "#142B3D" }}>{src.provider}</div>
                    <div className="meta-text">
                      License: {src.license} · Retrieved: {src.retrieved_at.slice(0, 10)}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div>
              <div className="field-label">Known limitations</div>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13, color: "#536575" }}>
                {dataStatus.limitations.map((lim, idx) => (
                  <li key={idx} style={{ marginBottom: 4 }}>
                    {lim}
                  </li>
                ))}
              </ul>
            </div>

            {dataStatus.overall_avg_confidence < 60 && (
              <div className="hotspot-card" role="note">
                <strong>How to improve coverage honestly:</strong> Submit daytime surface &amp;
                night lighting checks under <strong>Report → Campus Field Audit</strong> for Dr.
                BAMU, Jalna Rd, CIDCO, and Railway Station Rd, then verify them in{" "}
                <strong>Moderator</strong> and publish a new snapshot.
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
