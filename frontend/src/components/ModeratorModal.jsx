import React, { useEffect, useState } from "react";
import { Check, RefreshCw, ShieldCheck, X } from "lucide-react";
import {
  fetchAdminReports,
  publishVerifiedSnapshot,
  reviewAdminReport,
} from "../api/client.js";
import StatusBanner from "./StatusBanner.jsx";

/**
 * Authenticated Moderator Review Queue (Phase 2).
 * Token is kept only in component state (never persisted in localStorage).
 */
export default function ModeratorModal({ onClose, onSnapshotPublished }) {
  const [token, setToken] = useState("");
  const [statusFilter, setStatusFilter] = useState("pending_review");
  const [reports, setReports] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [message, setMessage] = useState(null);
  const [unlocked, setUnlocked] = useState(false);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const loadQueue = async (authToken = token, filter = statusFilter) => {
    if (!authToken.trim()) {
      setError("Enter your server MODERATOR_API_KEY token.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const list = await fetchAdminReports(authToken.trim(), filter);
      setReports(Array.isArray(list) ? list : []);
      setUnlocked(true);
    } catch (err) {
      setError(err.message || "Authentication failed.");
      setUnlocked(false);
    } finally {
      setLoading(false);
    }
  };

  const handleReview = async (reportId, action) => {
    setError(null);
    setMessage(null);
    try {
      await reviewAdminReport(token.trim(), reportId, {
        action,
        expires_days: action === "approve" ? 14 : undefined,
      });
      setMessage(`Report ${reportId} marked as ${action}.`);
      await loadQueue(token, statusFilter);
    } catch (err) {
      setError(err.message || "Could not update report.");
    }
  };

  const handlePublish = async () => {
    setError(null);
    setMessage(null);
    setLoading(true);
    try {
      const res = await publishVerifiedSnapshot(token.trim());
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
          Verify community reports before publishing a new versioned graph snapshot. Token is kept in memory only.
        </p>

        {error && <StatusBanner tone="danger" message={error} />}
        {message && <StatusBanner tone="info" message={message} />}

        <div style={{ display: "flex", gap: 8 }}>
          <input
            type="password"
            className="input-control"
            placeholder="Bearer MODERATOR_API_KEY"
            aria-label="Moderator API token"
            value={token}
            onChange={(e) => setToken(e.target.value)}
          />
          <button type="button" className="btn btn-primary" style={{ width: "auto" }} onClick={() => loadQueue()} disabled={loading}>
            {loading ? "Loading…" : "Load"}
          </button>
        </div>

        {unlocked && (
          <>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <select
                className="select-control"
                style={{ width: "auto", minWidth: 160 }}
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  loadQueue(token, e.target.value);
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
