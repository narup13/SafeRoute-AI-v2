import React, { useEffect, useState } from "react";
import { Check, RefreshCw, ShieldCheck, X } from "lucide-react";
import {
  fetchAdminHazardsV2,
  fetchAdminReports,
  publishVerifiedSnapshot,
  reviewAdminReport,
  transitionHazardV2,
} from "../api/client.js";
import { useAuth } from "../context/AuthContext.jsx";
import StatusBanner from "./StatusBanner.jsx";

/**
 * Authenticated Moderator Review Queue (RBAC: moderator | admin).
 * Primary auth uses the signed-in Supabase session JWT.
 * Optional break-glass token fallback is provided for local CLI testing only (memory-only).
 */
export default function ModeratorModal({ onClose, onSnapshotPublished }) {
  const { loading: authLoading, accessToken, isModeratorOrAdmin, role, getValidAccessToken } = useAuth();
  const [manualToken, setManualToken] = useState("");
  const [showBreakGlass, setShowBreakGlass] = useState(false);
  const [statusFilter, setStatusFilter] = useState("pending_review");
  const [queueTab, setQueueTab] = useState("v2"); // v2 | legacy
  const [v2StatusFilter, setV2StatusFilter] = useState("all");
  const [v2Hazards, setV2Hazards] = useState([]);
  const [reviewerNote, setReviewerNote] = useState("");
  const [reports, setReports] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [message, setMessage] = useState(null);
  const [unlocked, setUnlocked] = useState(false);

  const effectiveToken = isModeratorOrAdmin && accessToken ? accessToken : manualToken.trim();

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const loadQueue = async (authToken = effectiveToken, filter = statusFilter) => {
    let tokenToUse = authToken;
    if (isModeratorOrAdmin && getValidAccessToken && !manualToken.trim()) {
      const fresh = await getValidAccessToken();
      if (fresh) tokenToUse = fresh;
    }
    if (!tokenToUse) {
      setError("Sign in as an Admin/Moderator account to review reports.");
      setUnlocked(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const list = await fetchAdminReports(tokenToUse, filter);
      const v2Data = await fetchAdminHazardsV2(tokenToUse, v2StatusFilter);
      setReports(Array.isArray(list) ? list : []);
      setV2Hazards(Array.isArray(v2Data?.hazards) ? v2Data.hazards : []);
      setUnlocked(true);
    } catch (err) {
      if (err?.status === 401) {
        setError("Your session expired or signing key changed. Please sign in again.");
      } else if (err?.status === 403) {
        setError("Access denied. This account does not have moderator or admin permissions.");
      } else {
        setError(err.message || "Authentication or role verification failed.");
      }
      setUnlocked(false);
    } finally {
      setLoading(false);
    }
  };

  const handleV2Transition = async (hazardId, targetStatus) => {
    setError(null);
    setMessage(null);
    try {
      await transitionHazardV2(effectiveToken, hazardId, targetStatus, reviewerNote.trim() || null);
      setReviewerNote("");
      setMessage(`Hazard ${hazardId} transitioned to '${targetStatus}'.`);
      const v2Data = await fetchAdminHazardsV2(effectiveToken, v2StatusFilter);
      setV2Hazards(Array.isArray(v2Data?.hazards) ? v2Data.hazards : []);
    } catch (err) {
      setError(err.message || "Could not transition hazard status.");
    }
  };

  useEffect(() => {
    if (!authLoading && isModeratorOrAdmin && accessToken) {
      loadQueue(accessToken, statusFilter);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [authLoading, isModeratorOrAdmin, accessToken]);

  const handleReview = async (reportId, action) => {
    setError(null);
    setMessage(null);
    try {
      await reviewAdminReport(effectiveToken, reportId, {
        action,
        reviewer_note: reviewerNote.trim() || undefined,
        expires_days: action === "approve" ? 14 : undefined,
      });
      setReviewerNote("");
      setMessage(`Report ${reportId} marked as ${action}.`);
      await loadQueue(effectiveToken, statusFilter);
    } catch (err) {
      setError(err.message || "Could not update report.");
    }
  };

  const handlePublish = async () => {
    setError(null);
    setMessage(null);
    setLoading(true);
    try {
      const res = await publishVerifiedSnapshot(effectiveToken);
      setMessage(res.message);
      if (onSnapshotPublished) onSnapshotPublished(res);
    } catch (err) {
      setError(err.message || "Snapshot publish failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="mod-title">
      <div className="modal-card">
        <div className="modal-header">
          <h2 id="mod-title" style={{ margin: 0, fontSize: 20, color: "#142B3D", display: "flex", alignItems: "center", gap: 6 }}>
            <ShieldCheck size={20} style={{ color: "#087D79" }} aria-hidden="true" />
            Moderator Review Queue
          </h2>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} aria-label="Close moderator queue">
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        <p className="meta-text" style={{ margin: 0 }}>
          Requires <strong>moderator</strong> or <strong>admin</strong> role. Current session role: <strong>{role}</strong>.
        </p>

        {error && <StatusBanner tone="danger" message={error} />}
        {message && <StatusBanner tone="info" message={message} />}

        {!isModeratorOrAdmin && (
          <div className="form-stack" style={{ gap: 8 }}>
            <div className="meta-text">
              Sign in with an authorized <strong>admin</strong> or <strong>moderator</strong> account to review reports.
            </div>
            <button
              type="button"
              className="pin-chip"
              style={{ alignSelf: "flex-start" }}
              onClick={() => setShowBreakGlass((v) => !v)}
            >
              {showBreakGlass ? "Hide emergency access" : "Emergency access (if enabled)"}
            </button>
            {showBreakGlass && (
              <div style={{ display: "flex", gap: 8 }}>
                <input
                  type="password"
                  className="input-control"
                  placeholder="Emergency MODERATOR_API_KEY"
                  aria-label="Moderator API token"
                  value={manualToken}
                  onChange={(e) => setManualToken(e.target.value)}
                />
                <button type="button" className="btn btn-primary" style={{ width: "auto" }} onClick={() => loadQueue()} disabled={loading}>
                  {loading ? "Loading…" : "Load"}
                </button>
              </div>
            )}
          </div>
        )}

        {unlocked && (
          <>
            <div className="nav-tabs" style={{ gridTemplateColumns: "1fr 1fr" }} role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={queueTab === "v2"}
                className={`nav-tab ${queueTab === "v2" ? "active" : ""}`}
                style={{ minHeight: 36 }}
                onClick={() => setQueueTab("v2")}
              >
                v2 Verification Lifecycle
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={queueTab === "legacy"}
                className={`nav-tab ${queueTab === "legacy" ? "active" : ""}`}
                style={{ minHeight: 36 }}
                onClick={() => setQueueTab("legacy")}
              >
                Legacy Snapshot Queue
              </button>
            </div>

            <input
              type="text"
              className="input-control"
              placeholder="Optional reviewer note (saved in audit log)…"
              aria-label="Optional reviewer note"
              value={reviewerNote}
              onChange={(e) => setReviewerNote(e.target.value)}
              maxLength={320}
            />

            {queueTab === "v2" ? (
              <>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <select
                    className="select-control"
                    style={{ width: "auto", minWidth: 160 }}
                    aria-label="Filter v2 hazard status"
                    value={v2StatusFilter}
                    onChange={async (e) => {
                      const next = e.target.value;
                      setV2StatusFilter(next);
                      try {
                        const v2Data = await fetchAdminHazardsV2(effectiveToken, next);
                        setV2Hazards(Array.isArray(v2Data?.hazards) ? v2Data.hazards : []);
                      } catch (err) {
                        setError(err.message);
                      }
                    }}
                  >
                    <option value="all">All states</option>
                    <option value="pending">Pending</option>
                    <option value="verified">Verified</option>
                    <option value="disputed">Disputed</option>
                    <option value="resolved">Resolved</option>
                    <option value="expired">Expired</option>
                  </select>
                </div>

                {v2Hazards.length === 0 ? (
                  <div className="meta-text">No v2 hazards matching this status filter.</div>
                ) : (
                  <div className="form-stack" style={{ gap: 8 }}>
                    {v2Hazards.map((h) => {
                      const isTerminal = h.status === "resolved" || h.status === "expired";
                      return (
                        <div key={h.id} className="report-item">
                          <div style={{ display: "flex", justifyContent: "space-between", gap: 6, flexWrap: "wrap" }}>
                            <strong style={{ textTransform: "capitalize" }}>
                              {h.type.replace("_", " ")} ({h.id})
                            </strong>
                            <span className={`status-pill ${h.status === "verified" ? "observed" : "unobserved"}`}>
                              {h.status}
                              {h.provisional_warning ? " · provisional" : ""}
                            </span>
                          </div>
                          <div className="meta-text" style={{ marginTop: 2 }}>
                            Trust <strong>{Math.round(h.trust_score * 100)}/100</strong> · Severity{" "}
                            {h.severity.toFixed(2)} · {h.confirm_count} confirm / {h.dispute_count} dispute
                            {h.edge_id ? ` · Seg ${h.edge_id}` : ""}
                            {h.duplicate_of ? ` · Dup of ${h.duplicate_of}` : ""}
                          </div>
                          {h.note && <div className="meta-text" style={{ marginTop: 2 }}>{h.note}</div>}
                          {!isTerminal && (
                            <div style={{ display: "flex", gap: 6, marginTop: 8, flexWrap: "wrap" }}>
                              {h.status !== "verified" && (
                                <button type="button" className="btn btn-primary btn-sm" style={{ width: "auto" }} onClick={() => handleV2Transition(h.id, "verified")}>
                                  Verify
                                </button>
                              )}
                              {h.status !== "disputed" && (
                                <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleV2Transition(h.id, "disputed")}>
                                  Dispute
                                </button>
                              )}
                              <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleV2Transition(h.id, "resolved")}>
                                Resolve
                              </button>
                              <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleV2Transition(h.id, "expired")}>
                                Expire
                              </button>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </>
            ) : (
              <>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <select
                    className="select-control"
                    style={{ width: "auto", minWidth: 160 }}
                    value={statusFilter}
                    onChange={(e) => {
                      setStatusFilter(e.target.value);
                      loadQueue(effectiveToken, e.target.value);
                    }}
                  >
                    <option value="pending_review">Pending review</option>
                    <option value="approved">Approved</option>
                    <option value="rejected">Rejected</option>
                    <option value="duplicate">Duplicate</option>
                    <option value="all">All reports</option>
                  </select>

                  <button type="button" className="btn btn-primary" style={{ width: "auto" }} onClick={handlePublish} disabled={loading}>
                    <RefreshCw size={16} aria-hidden="true" />
                    Publish verified snapshot
                  </button>
                </div>

                {reports.length === 0 ? (
                  <div className="meta-text">No reports matching this filter.</div>
                ) : (
                  <div className="form-stack" style={{ gap: 8 }}>
                    {reports.map((r) => (
                      <div key={r.id} className="report-item">
                        <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                          <strong style={{ textTransform: "capitalize" }}>
                            {r.type.replace("_", " ")} ({r.id})
                          </strong>
                          <span className={`status-pill ${r.status === "approved" ? "observed" : "unobserved"}`}>
                            {r.status}
                          </span>
                        </div>
                        <div className="meta-text" style={{ marginTop: 2 }}>
                          {r.edge_id ? `Segment ${r.edge_id}` : r.location ? `${r.location.lat}, ${r.location.lon}` : "No edge"}
                          {r.note ? ` · ${r.note}` : ""}
                          {r.duplicate_of ? ` · Corroborates ${r.duplicate_of}` : ""}
                        </div>
                        {r.status === "pending_review" && (
                          <div style={{ display: "flex", gap: 6, marginTop: 8 }}>
                            <button type="button" className="btn btn-primary btn-sm" style={{ width: "auto" }} onClick={() => handleReview(r.id, "approve")}>
                              <Check size={14} aria-hidden="true" /> Approve
                            </button>
                            <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleReview(r.id, "mark_duplicate")}>
                              Duplicate
                            </button>
                            <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleReview(r.id, "reject")}>
                              Reject
                            </button>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}
