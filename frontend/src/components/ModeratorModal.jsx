import React, { useEffect, useState } from "react";
import { Check, RefreshCw, ShieldCheck, X } from "lucide-react";
import {
  fetchAdminReports,
  publishVerifiedSnapshot,
  reviewAdminReport,
} from "../api/client.js";
import { useAuth } from "../context/AuthContext.jsx";
import StatusBanner from "./StatusBanner.jsx";

/**
 * Authenticated Moderator Review Queue (RBAC: moderator | admin).
 * Primary auth uses the signed-in Supabase session JWT.
 * Optional break-glass token fallback is provided for local CLI testing only (memory-only).
 */
export default function ModeratorModal({ onClose, onSnapshotPublished }) {
  const { accessToken, isModeratorOrAdmin, role } = useAuth();
  const [manualToken, setManualToken] = useState("");
  const [showBreakGlass, setShowBreakGlass] = useState(false);
  const [statusFilter, setStatusFilter] = useState("pending_review");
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
    if (!authToken) {
      setError("Sign in as an Admin/Moderator account (or enter break-glass MODERATOR_API_KEY).");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const list = await fetchAdminReports(authToken, filter);
      setReports(Array.isArray(list) ? list : []);
      setUnlocked(true);
    } catch (err) {
      setError(err.message || "Authentication or role verification failed.");
      setUnlocked(false);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (isModeratorOrAdmin && accessToken) {
      loadQueue(accessToken, statusFilter);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isModeratorOrAdmin, accessToken]);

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

            <input
              type="text"
              className="input-control"
              placeholder="Optional reviewer note (saved in audit log)…"
              aria-label="Optional reviewer note"
              value={reviewerNote}
              onChange={(e) => setReviewerNote(e.target.value)}
              maxLength={320}
            />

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
      </div>
    </div>
  );
}
