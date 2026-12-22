import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, ClipboardCheck, Crosshair, MapPin, Send, ThumbsDown, ThumbsUp } from "lucide-react";
import StatusBanner from "./StatusBanner.jsx";
import TurnstileWidget, { isTurnstileConfigured } from "./TurnstileWidget.jsx";
import { confirmHazardV2, fetchHazardsV2 } from "../api/client.js";

const HAZARD_TYPES = [
  { value: "pothole", label: "Pothole" },
  { value: "poor_lighting", label: "Poor lighting" },
  { value: "flooding", label: "Waterlogging / flooding" },
  { value: "road_surface", label: "Damaged road surface" },
  { value: "obstruction", label: "Obstruction / closure" },
  { value: "other", label: "Other hazard" },
];

const AUDIT_CORRIDORS = [
  { id: "bamu", label: "Dr. BAMU / University Rd", lat: 19.8985, lon: 75.3130 },
  { id: "jalna", label: "Jalna Rd (Kranti – Seven Hills)", lat: 19.8754, lon: 75.3362 },
  { id: "cidco", label: "CIDCO / Cannaught corridor", lat: 19.8775, lon: 75.3575 },
  { id: "station", label: "Railway Station Rd", lat: 19.8615, lon: 75.3110 },
];

/**
 * Screen 05 — Report a hazard & Volunteer Campus Field Audit [P1/P3]
 * Both workflows feed the same moderated pending_review queue (never instant reroutes).
 */
export default function ReportForm({
  t,
  selectedEdgeIds = [],
  reportLocation,
  pickMode,
  pendingReports = [],
  onPickModeChange,
  onReportLocationChange,
  onSubmitReport,
  onRefreshReports,
  accessToken = null,
}) {
  const [subMode, setSubMode] = useState("quick"); // quick | audit
  const [hazardType, setHazardType] = useState("pothole");
  const [edgeId, setEdgeId] = useState(selectedEdgeIds[0] || "");
  const [note, setNote] = useState("");

  // Campus Field Audit fields
  const [corridor, setCorridor] = useState(AUDIT_CORRIDORS[0].id);
  const [lightingCond, setLightingCond] = useState("unlit");
  const [surfaceCond, setSurfaceCond] = useState("potholes");
  const [geoMsg, setGeoMsg] = useState(null);

  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState(null);
  const [err, setErr] = useState(null);
  const [turnstileToken, setTurnstileToken] = useState(null);
  const [turnstileResetKey, setTurnstileResetKey] = useState(0);
  const [v2Hazards, setV2Hazards] = useState([]);
  const [voteFeedback, setVoteFeedback] = useState(null);

  const loadV2Hazards = async () => {
    try {
      const data = await fetchHazardsV2("all");
      setV2Hazards(Array.isArray(data?.hazards) ? data.hazards : []);
    } catch {
      // non-blocking
    }
  };

  useEffect(() => {
    loadV2Hazards();
  }, []);

  const handleVote = async (hazardId, vote) => {
    setVoteFeedback(null);
    if (!accessToken) {
      setVoteFeedback({ tone: "amber", msg: "Sign in to independently confirm or dispute hazards." });
      return;
    }
    try {
      await confirmHazardV2(accessToken, hazardId, vote);
      setVoteFeedback({ tone: "info", msg: `Recorded independent ${vote} for ${hazardId}.` });
      loadV2Hazards();
    } catch (error) {
      setVoteFeedback({ tone: "danger", msg: error.message || "Could not submit feedback." });
    }
  };

  useEffect(() => {
    if (selectedEdgeIds.length > 0 && (!edgeId || !selectedEdgeIds.includes(edgeId))) {
      setEdgeId(selectedEdgeIds[0]);
    }
  }, [selectedEdgeIds]);

  const handleUseAuditGps = () => {
    if (!navigator.geolocation) {
      setGeoMsg("Geolocation not supported in this browser.");
      return;
    }
    setGeoMsg("Requesting GPS permission…");
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        if (onReportLocationChange) {
          onReportLocationChange({
            lat: Number(pos.coords.latitude.toFixed(5)),
            lon: Number(pos.coords.longitude.toFixed(5)),
          });
        }
        setGeoMsg("Audit coordinate captured from GPS.");
      },
      () => setGeoMsg("Location permission denied. Using selected corridor coordinates."),
      { enableHighAccuracy: true, timeout: 8000 }
    );
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setErr(null);
    setFeedback(null);
    setSubmitting(true);

    try {
      if (subMode === "quick") {
        if (!edgeId && !reportLocation) {
          setErr("Select a road segment ID or click the map to place a hazard pin.");
          setSubmitting(false);
          return;
        }
        const resp = await onSubmitReport({
          type: hazardType,
          edge_id: edgeId || null,
          location: reportLocation || null,
          note: note.trim() || null,
          cf_turnstile_token: turnstileToken || undefined,
        });
        setFeedback(resp);
        setNote("");
        setTurnstileToken(null);
        setTurnstileResetKey((k) => k + 1);
      } else {
        // Campus Field Audit submits observed lighting and/or surface items to the same moderation queue.
        const selectedCorridor =
          AUDIT_CORRIDORS.find((c) => c.id === corridor) || AUDIT_CORRIDORS[0];
        const loc = reportLocation || { lat: selectedCorridor.lat, lon: selectedCorridor.lon };
        const created = [];

        if (lightingCond === "dim" || lightingCond === "unlit") {
          created.push(
            await onSubmitReport({
              type: "poor_lighting",
              edge_id: edgeId || null,
              location: loc,
              note: `[AUDIT:${selectedCorridor.label}] lighting=${lightingCond}${note.trim() ? ` | ${note.trim()}` : ""}`,
              cf_turnstile_token: turnstileToken || undefined,
            })
          );
        }
        // Single-use Turnstile token: only attach to first request in a multi-item audit submission
        // and reset the widget cleanly afterward so no spent token is ever redeemed twice.
        if (surfaceCond === "potholes" || surfaceCond === "severe_damage") {
          created.push(
            await onSubmitReport({
              type: surfaceCond === "potholes" ? "pothole" : "road_surface",
              edge_id: edgeId || null,
              location: loc,
              note: `[AUDIT:${selectedCorridor.label}] surface=${surfaceCond}${note.trim() ? ` | ${note.trim()}` : ""}`,
              cf_turnstile_token: created.length === 0 ? turnstileToken || undefined : undefined,
            })
          );
        }
        if (created.length === 0) {
          created.push(
            await onSubmitReport({
              type: "other",
              edge_id: edgeId || null,
              location: loc,
              note: `[AUDIT:${selectedCorridor.label}] lighting=${lightingCond}, surface=${surfaceCond}${note.trim() ? ` | ${note.trim()}` : ""}`,
              cf_turnstile_token: turnstileToken || undefined,
            })
          );
        }
        setTurnstileToken(null);
        setTurnstileResetKey((k) => k + 1);
        setFeedback({
          id: created.map((c) => c.id).join(", "),
          status: "pending_review",
          message: `Logged ${created.length} field-audit observation(s) for moderator verification.`,
        });
        setNote("");
      }
      onRefreshReports();
    } catch (error) {
      setErr(error.message || "Could not submit hazard report.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form className="form-stack" onSubmit={handleSubmit}>
      <div>
        <h1 className="screen-heading">{t?.reportHeading || "Report a hazard [P1]"}</h1>
        <p className="screen-lead">
          {t?.reportLead || "Reports enter moderation review and never immediately change route scores."}
        </p>
      </div>

      {/* Mode toggle: Quick Report vs Campus Field Audit */}
      <div className="nav-tabs" style={{ gridTemplateColumns: "1fr 1fr" }} role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={subMode === "quick"}
          className={`nav-tab ${subMode === "quick" ? "active" : ""}`}
          style={{ flexDirection: "row", gap: 6 }}
          onClick={() => {
            setSubMode("quick");
            setFeedback(null);
            setErr(null);
          }}
        >
          <Send size={14} aria-hidden="true" />
          {t?.quickHazardTab || "Quick Hazard"}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={subMode === "audit"}
          className={`nav-tab ${subMode === "audit" ? "active" : ""}`}
          style={{ flexDirection: "row", gap: 6 }}
          onClick={() => {
            setSubMode("audit");
            setFeedback(null);
            setErr(null);
          }}
        >
          <ClipboardCheck size={14} aria-hidden="true" />
          {t?.campusAuditTab || "Campus Field Audit"}
        </button>
      </div>

      <StatusBanner
        tone="amber"
        message={t?.reportSafety || "Submit only when safely stopped. Do not use while driving."}
      />

      {err && <StatusBanner tone="danger" message={err} />}

      {feedback && (
        <div className="banner" role="status">
          <CheckCircle2 size={18} style={{ color: "#087D79", flexShrink: 0, marginTop: 2 }} />
          <div>
            <div className="banner-title">Submitted ({feedback.status})</div>
            <div>{feedback.message}</div>
            <div className="meta-text" style={{ marginTop: 4 }}>
              Ref ID: <code>{feedback.id}</code>
            </div>
          </div>
        </div>
      )}

      {subMode === "quick" ? (
        <div>
          <label className="field-label" htmlFor="hazard-type">
            {t?.hazardType || "Hazard type"}
          </label>
          <select
            id="hazard-type"
            className="select-control"
            value={hazardType}
            onChange={(e) => setHazardType(e.target.value)}
          >
            {HAZARD_TYPES.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
      ) : (
        <>
          <div>
            <label className="field-label" htmlFor="audit-corridor">
              {t?.corridorLabel || "Priority corridor"}
            </label>
            <select
              id="audit-corridor"
              className="select-control"
              value={corridor}
              onChange={(e) => setCorridor(e.target.value)}
            >
              {AUDIT_CORRIDORS.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
          <div className="coord-row">
            <div>
              <label className="field-label" htmlFor="audit-lighting">
                {t?.lightingCondLabel || "Street lighting"}
              </label>
              <select
                id="audit-lighting"
                className="select-control"
                value={lightingCond}
                onChange={(e) => setLightingCond(e.target.value)}
              >
                <option value="well_lit">Well lit</option>
                <option value="dim">Dim / patchy</option>
                <option value="unlit">Unlit / dark</option>
                <option value="not_observed">Not observed</option>
              </select>
            </div>
            <div>
              <label className="field-label" htmlFor="audit-surface">
                {t?.surfaceCondLabel || "Road surface"}
              </label>
              <select
                id="audit-surface"
                className="select-control"
                value={surfaceCond}
                onChange={(e) => setSurfaceCond(e.target.value)}
              >
                <option value="smooth">Smooth / good</option>
                <option value="minor_wear">Minor wear</option>
                <option value="potholes">Potholes</option>
                <option value="severe_damage">Severe damage</option>
                <option value="not_observed">Not observed</option>
              </select>
            </div>
          </div>
          <div className="pin-btn-row">
            <button type="button" className="pin-chip" onClick={handleUseAuditGps}>
              <Crosshair size={14} aria-hidden="true" />
              Capture GPS (optional)
            </button>
          </div>
          {geoMsg && <div className="meta-text">{geoMsg}</div>}
        </>
      )}

      <div>
        <label className="field-label" htmlFor="hazard-edge">
          {t?.hazardLoc || "Location / road segment"}
        </label>
        {selectedEdgeIds.length > 0 ? (
          <select
            id="hazard-edge"
            className="select-control"
            value={edgeId}
            onChange={(e) => setEdgeId(e.target.value)}
          >
            <option value="">Use map pin / corridor only</option>
            {selectedEdgeIds.map((id) => (
              <option key={id} value={id}>
                Segment {id}
              </option>
            ))}
          </select>
        ) : (
          <input
            id="hazard-edge"
            type="text"
            className="input-control"
            placeholder="e.g., OSM-00415 (optional if pin placed)"
            value={edgeId}
            onChange={(e) => setEdgeId(e.target.value)}
          />
        )}
        <div className="pin-btn-row">
          <button
            type="button"
            className={`pin-chip ${pickMode === "report" ? "active" : ""}`}
            onClick={() => onPickModeChange(pickMode === "report" ? null : "report")}
          >
            <MapPin size={14} aria-hidden="true" />
            {pickMode === "report" ? "Tap map to place pin…" : "Place pin on map"}
          </button>
          {reportLocation && (
            <span className="meta-text" style={{ alignSelf: "center" }}>
              {reportLocation.lat}, {reportLocation.lon}
            </span>
          )}
        </div>
      </div>

      <div>
        <label className="field-label" htmlFor="hazard-note">
          {t?.optionalNote || "Optional note"}
        </label>
        <textarea
          id="hazard-note"
          className="textarea-control"
          maxLength={240}
          placeholder="Describe the observation (no personal info)…"
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
      </div>

      <TurnstileWidget
        onVerify={setTurnstileToken}
        onExpire={() => setTurnstileToken(null)}
        resetKey={turnstileResetKey}
      />

      <button type="submit" className="btn btn-primary" disabled={submitting || (isTurnstileConfigured && !turnstileToken)}>
        <Send size={17} aria-hidden="true" />
        {submitting ? "Submitting…" : t?.submitReview || "Submit for review"}
      </button>

      {pendingReports.length > 0 && (
        <div>
          <div className="field-label" style={{ marginTop: 6 }}>
            Recent pending reports ({pendingReports.length})
          </div>
          <div className="form-stack" style={{ gap: 8 }}>
            {pendingReports.slice(0, 4).map((r) => (
              <div key={r.id} className="report-item">
                <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                  <strong style={{ textTransform: "capitalize" }}>
                    {r.type.replace("_", " ")}
                  </strong>
                  <span className="status-pill unobserved">Pending</span>
                </div>
                <div className="meta-text">
                  {r.edge_id ? `Segment ${r.edge_id}` : "Pinned coordinate"}
                  {r.note ? ` · ${r.note}` : ""}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {v2Hazards.length > 0 && (
        <div>
          <div className="field-label" style={{ marginTop: 6 }}>
            Community Hazard Verification ({v2Hazards.length})
          </div>
          {voteFeedback && (
            <div style={{ marginBottom: 6 }}>
              <StatusBanner tone={voteFeedback.tone} message={voteFeedback.msg} />
            </div>
          )}
          <div className="form-stack" style={{ gap: 8 }}>
            {v2Hazards.slice(0, 5).map((h) => {
              const active = h.status === "pending" || h.status === "verified" || h.status === "disputed";
              return (
                <div key={h.id} className="report-item">
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 6, flexWrap: "wrap" }}>
                    <strong style={{ textTransform: "capitalize" }}>
                      {h.type.replace("_", " ")}
                    </strong>
                    <span className={`status-pill ${h.status === "verified" ? "observed" : "unobserved"}`}>
                      {h.status}
                      {h.provisional_warning ? " · provisional" : ""}
                    </span>
                  </div>
                  <div className="meta-text" style={{ marginTop: 2 }}>
                    Trust {Math.round(h.trust_score * 100)}/100 · {h.confirm_count} confirm / {h.dispute_count} dispute
                    {h.edge_id ? ` · Seg ${h.edge_id}` : ""}
                  </div>
                  {active && (
                    <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleVote(h.id, "confirm")}>
                        <ThumbsUp size={13} aria-hidden="true" /> Confirm
                      </button>
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleVote(h.id, "dispute")}>
                        <ThumbsDown size={13} aria-hidden="true" /> Dispute
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      <div className="meta-text" style={{ textAlign: "center", display: "flex", gap: 6, justifyContent: "center" }}>
        <AlertTriangle size={14} aria-hidden="true" style={{ marginTop: 2 }} />
        {t?.pendingNote || "Pending review; no instant reroute."}
      </div>
    </form>
  );
}
