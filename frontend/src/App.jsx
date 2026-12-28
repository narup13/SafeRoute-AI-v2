import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Compass,
  ExternalLink,
  Flag,
  HelpCircle,
  Hospital,
  Route as RouteIcon,
  User,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  buildGoogleMapsUrl,
  buildOpenStreetMapUrl,
  compareRoutes,
  fetchDataStatus,
  fetchFacilities,
  fetchHealth,
  fetchLandmarks,
  fetchReports,
  fetchWeatherCurrent,
  planRoutesV2,
  submitHazardReport,
} from "./api/client.js";
import { LANGUAGE_OPTIONS } from "./i18n/index.js";
import { loadCachedComparison, saveCachedComparison } from "./utils/offlineCache.js";
import TripForm from "./components/TripForm.jsx";
import RouteMap from "./components/RouteMap.jsx";
import RouteCard from "./components/RouteCard.jsx";
import EvidencePanel from "./components/EvidencePanel.jsx";
import ReportForm from "./components/ReportForm.jsx";
import FacilityPanel from "./components/FacilityPanel.jsx";
import SourceModal from "./components/SourceModal.jsx";
import ArrivalRiskPanel from "./components/ArrivalRiskPanel.jsx";
import EmergencyAccessPanel from "./components/EmergencyAccessPanel.jsx";
import ModeratorModal from "./components/ModeratorModal.jsx";
import PrivacyModal from "./components/PrivacyModal.jsx";
import AuthModal from "./components/AuthModal.jsx";
import StatusBanner from "./components/StatusBanner.jsx";
import { useAuth } from "./context/AuthContext.jsx";

const DEFAULT_ORIGIN = {
  lat: 19.9016,
  lon: 75.3118,
  label: "Campus Gate (Dr. BAMU)",
};

const DEFAULT_DEST = {
  lat: 19.8775,
  lon: 75.3575,
  label: "CIDCO Bus Stand / Cannaught",
};

const FALLBACK_LANDMARKS = [
  { id: "lm_bamu", name: "Campus Gate (Dr. BAMU)", short_label: "Campus gate", location: { lat: 19.9016, lon: 75.3118 } },
  { id: "lm_library", name: "City Library / Town Hall", short_label: "City library", location: { lat: 19.8878, lon: 75.3245 } },
  { id: "lm_kranti", name: "Kranti Chowk", short_label: "Kranti Chowk", location: { lat: 19.8762, lon: 75.3282 } },
  { id: "lm_station", name: "Aurangabad Railway Station", short_label: "Railway station", location: { lat: 19.8615, lon: 75.3110 } },
  { id: "lm_cidco", name: "CIDCO Bus Stand / Cannaught", short_label: "CIDCO Bus Stand", location: { lat: 19.8775, lon: 75.3575 } },
  { id: "lm_prozone", name: "Prozone Mall / API Corner", short_label: "Prozone Mall", location: { lat: 19.8732, lon: 75.3672 } },
  { id: "lm_sutgirni", name: "Sutgirni Chowk / Garkheda", short_label: "Sutgirni Chowk", location: { lat: 19.8612, lon: 75.3488 } },
];

export default function App() {
  const { t: tr, i18n } = useTranslation();
  const { user, accessToken, profile, passwordRecovery } = useAuth();
  const compareAbortRef = useRef(null);
  const [activeTab, setActiveTab] = useState("plan"); // plan | compare | why | report | support
  const [health, setHealth] = useState(null);
  const [weather, setWeather] = useState(null);
  const [landmarks, setLandmarks] = useState(FALLBACK_LANDMARKS);
  const [isOffline, setIsOffline] = useState(!navigator.onLine);
  const [cachedTimestamp, setCachedTimestamp] = useState(null);

  const lang = i18n.resolvedLanguage || i18n.language || "en";
  const t = useMemo(() => new Proxy({}, { get: (_target, key) => tr(String(key)) }), [tr]);

  const handleLangChange = (code) => {
    i18n.changeLanguage(code);
    try {
      localStorage.setItem("sr_lang", code);
    } catch {
      // ignore storage restrictions
    }
  };

  // Screen 01 inputs (preserved across tabs & loading)
  const [origin, setOrigin] = useState(DEFAULT_ORIGIN);
  const [destination, setDestination] = useState(DEFAULT_DEST);
  const [travelMode, setTravelMode] = useState("drive");
  const [detourCap, setDetourCap] = useState(0.25);
  const [departureTime, setDepartureTime] = useState("");
  const [limitedDemo, setLimitedDemo] = useState(false);
  const [pickMode, setPickMode] = useState(null); // origin | destination | report | null

  // Route comparison state (Screens 02, 03, 04)
  const [compareLoading, setCompareLoading] = useState(false);
  const [compareError, setCompareError] = useState(null);
  const [compareResult, setCompareResult] = useState(null);
  const [selectedRouteId, setSelectedRouteId] = useState(null);

  // Source, Moderator, Privacy & Auth modals
  const [showSources, setShowSources] = useState(false);
  const [showModerator, setShowModerator] = useState(false);
  const [showPrivacy, setShowPrivacy] = useState(false);
  const [showAuth, setShowAuth] = useState(false);

  useEffect(() => {
    if (passwordRecovery) setShowAuth(true);
  }, [passwordRecovery]);
  const [dataStatus, setDataStatus] = useState(null);
  const [sourcesLoading, setSourcesLoading] = useState(false);
  const [sourcesError, setSourcesError] = useState(null);

  // P1 Report Hazard (Screen 05)
  const [reportLocation, setReportLocation] = useState(null);
  const [pendingReports, setPendingReports] = useState([]);

  // P1 Nearby Facilities (Screen 06)
  const [facilitiesData, setFacilitiesData] = useState(null);
  const [facilitiesLoading, setFacilitiesLoading] = useState(false);
  const [facilitiesError, setFacilitiesError] = useState(null);
  const [selectedFacilityId, setSelectedFacilityId] = useState(null);

  useEffect(() => {
    const goOnline = () => setIsOffline(false);
    const goOffline = () => setIsOffline(true);
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    return () => {
      window.removeEventListener("online", goOnline);
      window.removeEventListener("offline", goOffline);
    };
  }, []);

  useEffect(() => {
    fetchHealth()
      .then((h) => setHealth(h))
      .catch(() => setHealth(null));
    fetchWeatherCurrent()
      .then((w) => setWeather(w))
      .catch(() => setWeather(null));
    fetchLandmarks()
      .then((list) => {
        if (Array.isArray(list) && list.length > 0) setLandmarks(list);
      })
      .catch(() => {});
  }, []);

  const loadFacilities = useCallback(async () => {
    setFacilitiesLoading(true);
    setFacilitiesError(null);
    try {
      const data = await fetchFacilities();
      setFacilitiesData(data);
    } catch (err) {
      setFacilitiesError(err);
    } finally {
      setFacilitiesLoading(false);
    }
  }, []);

  const loadReports = useCallback(async () => {
    try {
      const list = await fetchReports();
      setPendingReports(Array.isArray(list) ? list : []);
    } catch {
      // Non-blocking for demo UX
    }
  }, []);

  useEffect(() => {
    if (activeTab === "support" && !facilitiesData && !facilitiesLoading && !facilitiesError) {
      loadFacilities();
    }
    if (activeTab === "report") {
      loadReports();
    }
  }, [activeTab, facilitiesData, facilitiesLoading, facilitiesError, loadFacilities, loadReports]);

  const handleCompare = useCallback(async () => {
    if (compareAbortRef.current) {
      compareAbortRef.current.abort();
    }
    const controller = new AbortController();
    compareAbortRef.current = controller;

    setCompareLoading(true);
    setCompareError(null);
    setPickMode(null);
    setSelectedFacilityId(null);

    try {
      const payload = {
        origin: { lat: Number(origin.lat), lon: Number(origin.lon) },
        destination: { lat: Number(destination.lat), lon: Number(destination.lon) },
        mode: travelMode,
        detour_cap: Number(detourCap),
        scenario: limitedDemo ? "limited_evidence" : "default",
        compare_modes: true,
      };
      if (departureTime) {
        payload.departure_time = new Date(departureTime).toISOString();
      }
      const res = await planRoutesV2(payload, controller.signal);
      setCompareResult(res);
      setCachedTimestamp(null);
      saveCachedComparison(res, {
        originLabel: origin.label,
        destLabel: destination.label,
        mode: travelMode,
      });
      const recKind = res.recommended_alternative;
      const preferred =
        (recKind && res.routes.find((r) => r.kind === recKind)) ||
        res.routes.find((r) => r.kind === "lower_estimated_risk") ||
        res.routes[0];
      setSelectedRouteId(preferred?.route_id || null);
      setActiveTab("compare");
    } catch (err) {
      if (err?.name === "AbortError") return;
      if (err.code === "NETWORK_ERROR" || !navigator.onLine) {
        const cached = await loadCachedComparison();
        if (cached?.result) {
          setCompareResult(cached.result);
          setCachedTimestamp(cached.cachedAt);
          const preferred =
            cached.result.routes.find((r) => r.kind === "lower_estimated_risk") ||
            cached.result.routes[0];
          setSelectedRouteId(preferred?.route_id || null);
          setCompareError(null);
          setActiveTab("compare");
          return;
        }
      }
      setCompareError(err);
      setActiveTab("plan");
    } finally {
      setCompareLoading(false);
    }
  }, [origin, destination, travelMode, detourCap, departureTime, limitedDemo]);

  const handleOpenSources = useCallback(async () => {
    setShowSources(true);
    setSourcesLoading(true);
    setSourcesError(null);
    try {
      const st = await fetchDataStatus();
      setDataStatus(st);
    } catch (err) {
      setSourcesError(err);
    } finally {
      setSourcesLoading(false);
    }
  }, []);

  const handleMapPick = useCallback((mode, lat, lon) => {
    if (mode === "origin") {
      setOrigin({ lat, lon, label: `Map pin (${lat}, ${lon})` });
    } else if (mode === "destination") {
      setDestination({ lat, lon, label: `Map pin (${lat}, ${lon})` });
    } else if (mode === "report") {
      setReportLocation({ lat, lon });
    }
    setPickMode(null);
  }, []);

  const displayRoutes = (() => {
    if (!compareResult) return [];
    if (Array.isArray(compareResult.distinct_routes) && compareResult.distinct_routes.length > 0) {
      return compareResult.distinct_routes;
    }
    const raw = Array.isArray(compareResult.routes) ? compareResult.routes : [];
    const seen = new Map();
    const out = [];
    for (const r of raw) {
      const key =
        Array.isArray(r.edge_ids) && r.edge_ids.length > 0
          ? r.edge_ids.join(",")
          : r.route_id;
      if (seen.has(key)) {
        const existing = seen.get(key);
        existing.labels = [...existing.labels, r.label];
        existing.label = existing.labels.join(" · ");
        existing.is_combined = true;
      } else {
        const clone = { ...r, labels: r.labels ? [...r.labels] : [r.label], is_combined: false };
        seen.set(key, clone);
        out.push(clone);
      }
    }
    return out;
  })();

  const selectedRoute =
    displayRoutes.find((r) => r.route_id === selectedRouteId) ||
    compareResult?.routes?.find((r) => r.route_id === selectedRouteId) ||
    displayRoutes[0] ||
    compareResult?.routes?.[0] ||
    null;

  const isDemo = health ? health.data_mode === "demo" : true;
  const isLimitedState = Boolean(
    compareResult &&
      ((compareResult.comparison &&
        compareResult.comparison.badge_suppressed &&
        !compareResult.comparison.lower_risk_recommended) ||
        (!compareResult.comparison && !compareResult.recommended_alternative))
  );
  const safetyUnavailable = Boolean(
    compareResult &&
      (compareResult.safety_comparison_available === false ||
        (isLimitedState &&
          (compareResult.routes?.[0]?.evidence_summary?.evidence_status === "insufficient_evidence" ||
            (compareResult.routes?.[0]?.confidence ?? 0) < 40)))
  );

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand-group">
          <div className="brand-mark" aria-hidden="true">
            <Compass size={20} />
          </div>
          <div style={{ minWidth: 0 }}>
            <div className="brand-title">SafeRoute AI</div>
            <div className="brand-sub">{t.brandSub}</div>
          </div>
        </div>
        <div className="header-right">
          <div className="lang-switcher" role="group" aria-label="Language selector">
            {LANGUAGE_OPTIONS.map((opt) => (
              <button
                key={opt.code}
                type="button"
                className={`lang-btn ${lang === opt.code ? "active" : ""}`}
                onClick={() => handleLangChange(opt.code)}
                aria-pressed={lang === opt.code}
              >
                {opt.label}
              </button>
            ))}
          </div>
          <span className={`demo-badge ${isDemo ? "" : "live"}`}>
            {isDemo ? "DEMO" : "OBSERVED"}
          </span>
          <button
            type="button"
            className="pin-chip"
            style={{ minHeight: 32, padding: "4px 10px", fontSize: 12 }}
            onClick={() => setShowAuth(true)}
            aria-label="Open account sign in"
          >
            <User size={14} aria-hidden="true" />
            {user ? profile?.display_name || "Account" : "Sign In"}
          </button>
        </div>
      </header>

      <main className="workspace">
        <section className="side-panel" aria-label="SafeRoute controls and route details">
          <nav className="nav-tabs" aria-label="Application screens">
            <button
              type="button"
              className={`nav-tab ${activeTab === "plan" ? "active" : ""}`}
              onClick={() => setActiveTab("plan")}
            >
              <RouteIcon size={16} aria-hidden="true" />
              {t.tabPlan}
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === "compare" ? "active" : ""}`}
              onClick={() => setActiveTab("compare")}
              disabled={!compareResult}
            >
              <HelpCircle size={16} aria-hidden="true" />
              {t.tabCompare}
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === "report" ? "active" : ""}`}
              onClick={() => setActiveTab("report")}
            >
              <Flag size={16} aria-hidden="true" />
              {t.tabReport}
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === "support" ? "active" : ""}`}
              onClick={() => setActiveTab("support")}
            >
              <Hospital size={16} aria-hidden="true" />
              {t.tabSupport}
            </button>
          </nav>

          {isOffline && (
            <StatusBanner
              tone="danger"
              title="You appear to be offline"
              message={
                cachedTimestamp
                  ? `${t.offlineCachedPrefix} ${new Date(cachedTimestamp).toLocaleString()}.`
                  : "Live route comparison is unavailable without a connection. Cached results (if any) may be stale."
              }
            />
          )}

          {!isOffline && cachedTimestamp && activeTab === "compare" && (
            <StatusBanner
              tone="amber"
              title="Cached offline result"
              message={`${t.offlineCachedPrefix} ${new Date(cachedTimestamp).toLocaleString()}.`}
            />
          )}

          {activeTab === "plan" && (
            <TripForm
              t={t}
              landmarks={landmarks}
              origin={origin}
              destination={destination}
              travelMode={travelMode}
              detourCap={detourCap}
              departureTime={departureTime}
              limitedDemo={limitedDemo}
              weather={weather}
              pickMode={pickMode}
              loading={compareLoading}
              error={compareError}
              onOriginChange={setOrigin}
              onDestinationChange={setDestination}
              onTravelModeChange={setTravelMode}
              onDetourCapChange={setDetourCap}
              onDepartureTimeChange={setDepartureTime}
              onLimitedDemoChange={setLimitedDemo}
              onPickModeChange={setPickMode}
              onSubmit={handleCompare}
              onRetry={handleCompare}
            />
          )}

          {activeTab === "compare" && compareResult && (
            <div className="form-stack">
              <div>
                <h1 className="screen-heading">
                  {isLimitedState ? t.limitedHeading : t.compareHeading}
                </h1>
                <p className="screen-lead">
                  {origin.label} → {destination.label} · {travelMode.replace("_", " ")}
                </p>
              </div>

              {Array.isArray(compareResult.provisional_warnings) &&
                compareResult.provisional_warnings.length > 0 && (
                  <StatusBanner
                    tone="amber"
                    title="Provisional Urgent Warning (Unverified)"
                    message={compareResult.provisional_warnings.map((w) => w.message).join(" ")}
                  />
                )}

              {isLimitedState && (
                <StatusBanner
                  tone="amber"
                  title={
                    safetyUnavailable
                      ? "Safety comparison unavailable"
                      : `Confidence ${compareResult.routes[0].confidence.toFixed(0)} / 100 — No lower-risk recommendation`
                  }
                  message={
                    safetyUnavailable
                      ? `Evidence confidence is ${compareResult.routes[0].confidence.toFixed(0)}/100 (missing road data uses neutral prior 50/100 — not "safe"). Differences in risk-min reflect travel time under uniform priors, not evidence-backed safer roads.`
                      : compareResult.comparison?.suppression_reason ||
                        compareResult.warnings?.[0] ||
                        "Evidence quality is insufficient to recommend an alternative route."
                  }
                />
              )}

              {compareResult.route_dedup_summary &&
                compareResult.route_dedup_summary.duplicate_count > 0 && (
                  <div className="meta-text" style={{ fontSize: 12 }}>
                    Showing {compareResult.route_dedup_summary.distinct_physical_routes} distinct
                    physical route(s) from {compareResult.route_dedup_summary.total_candidates}{" "}
                    optimization objectives (identical road sequences are grouped).
                  </div>
                )}

              <div className="form-stack" style={{ gap: 10 }}>
                {displayRoutes.map((route) => (
                  <RouteCard
                    key={route.route_id}
                    route={route}
                    selected={route.route_id === selectedRouteId}
                    onSelect={setSelectedRouteId}
                  />
                ))}
              </div>

              {Array.isArray(compareResult.baseline_comparisons) &&
                compareResult.baseline_comparisons.length > 0 && (
                  <div className="baseline-card">
                    <div className="field-label" style={{ marginBottom: 6 }}>
                      Comparison vs. Baselines (Heuristic Proxies)
                    </div>
                    <table className="baseline-table">
                      <thead>
                        <tr>
                          <th>Option vs Baseline</th>
                          <th>Time</th>
                          <th>Dist</th>
                          <th>Exp.</th>
                        </tr>
                      </thead>
                      <tbody>
                        {compareResult.baseline_comparisons.map((bc) => (
                          <tr key={`${bc.candidate_kind}-${bc.baseline_kind}`}>
                            <td>
                              {bc.candidate_kind.replace(/_/g, " ")} vs{" "}
                              {bc.baseline_kind.replace(/_/g, " ")}
                            </td>
                            <td>
                              {bc.time_delta_min >= 0 ? "+" : ""}
                              {bc.time_delta_min.toFixed(1)}m
                            </td>
                            <td>
                              {bc.distance_delta_km >= 0 ? "+" : ""}
                              {bc.distance_delta_km.toFixed(2)}km
                            </td>
                            <td>
                              {bc.exposure_delta_pct >= 0 ? "+" : ""}
                              {bc.exposure_delta_pct.toFixed(0)}%
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

              {compareResult.comparison?.lower_risk_recommended && (
                <div className="tradeoff-callout">
                  <div className="tradeoff-main">
                    +{compareResult.comparison.time_delta_min.toFixed(1)} min |{" "}
                    {compareResult.comparison.exposure_delta_pct.toFixed(0)}% modeled exposure
                  </div>
                  <div className="meta-text">
                    {compareResult.is_synthetic ? "Illustrative demo values" : "Observed values"} ·{" "}
                    {Math.round(compareResult.comparison.detour_cap * 100)}% cap (max{" "}
                    {compareResult.comparison.max_allowed_min.toFixed(1)} min)
                  </div>
                </div>
              )}

              {Array.isArray(compareResult.mode_explanations) &&
                compareResult.mode_explanations.length > 0 && (
                  <div className="mode-compare-card" aria-label="Travel mode route comparison">
                    <div className="field-label" style={{ marginBottom: 6 }}>
                      How Route Varies by Travel Mode
                    </div>
                    <div className="mode-compare-list">
                      {compareResult.mode_explanations.map((item) => (
                        <div
                          key={item.mode}
                          className={`mode-compare-row ${item.mode === travelMode ? "current" : ""}`}
                        >
                          <div className="mode-compare-head">
                            <strong>{item.label}</strong>
                            <span className="mode-compare-badge">
                              {item.accessible
                                ? `${item.travel_min.toFixed(1)} min · ${item.distance_km.toFixed(1)} km`
                                : "No access"}
                            </span>
                          </div>
                          <div className="meta-text" style={{ fontSize: 12 }}>
                            {item.primary_reason}
                          </div>
                        </div>
                      ))}
                    </div>
                    {compareResult.mode_profile && !compareResult.mode_profile.is_calibrated && (
                      <div className="profile-hint-tag" style={{ marginTop: 6 }}>
                        {compareResult.mode_profile.assumption_note}
                      </div>
                    )}
                  </div>
                )}

              {Array.isArray(compareResult.warnings) && compareResult.warnings.length > 0 && (
                <div className="meta-text" style={{ display: "flex", gap: 6, alignItems: "flex-start" }}>
                  <AlertTriangle size={15} style={{ color: "#9A5B13", flexShrink: 0, marginTop: 2 }} aria-hidden="true" />
                  <span>{compareResult.warnings[0]}</span>
                </div>
              )}

              <ArrivalRiskPanel
                origin={origin}
                destination={destination}
                travelMode={travelMode}
              />

              <EmergencyAccessPanel
                selectedRoute={selectedRoute}
                travelMode={travelMode}
              />

              <button
                type="button"
                className="btn btn-primary"
                onClick={() => setActiveTab("why")}
              >
                {isLimitedState ? t.reviewFastest : t.viewReasons}
              </button>

              {selectedRoute && buildGoogleMapsUrl(selectedRoute, travelMode) && (
                <a
                  className="btn btn-secondary"
                  style={{ textDecoration: "none" }}
                  href={buildGoogleMapsUrl(selectedRoute, travelMode)}
                  target="_blank"
                  rel="noreferrer"
                >
                  <ExternalLink size={16} aria-hidden="true" />
                  {t.openGoogleMaps}
                </a>
              )}

              {selectedRoute && buildOpenStreetMapUrl(selectedRoute, travelMode) && (
                <a
                  className="btn btn-secondary"
                  style={{ textDecoration: "none" }}
                  href={buildOpenStreetMapUrl(selectedRoute, travelMode)}
                  target="_blank"
                  rel="noreferrer"
                >
                  <ExternalLink size={16} aria-hidden="true" />
                  {t.openOsmDirections}
                </a>
              )}

              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setActiveTab("plan")}
              >
                {t.adjustPins}
              </button>

              <div className="meta-text" style={{ textAlign: "center" }}>
                {compareResult.disclaimer}
              </div>
            </div>
          )}

          {activeTab === "why" && (
            <EvidencePanel
              t={t}
              result={compareResult}
              selectedRoute={selectedRoute}
              travelMode={travelMode}
              onOpenSources={handleOpenSources}
              onBackToCompare={() => setActiveTab("compare")}
            />
          )}

          {activeTab === "report" && (
            <ReportForm
              t={t}
              selectedEdgeIds={selectedRoute?.edge_ids || []}
              reportLocation={reportLocation}
              pickMode={pickMode}
              pendingReports={pendingReports}
              onPickModeChange={setPickMode}
              onReportLocationChange={setReportLocation}
              onSubmitReport={(payload) => submitHazardReport(payload, accessToken)}
              onRefreshReports={loadReports}
              accessToken={accessToken}
            />
          )}

          {activeTab === "support" && (
            <FacilityPanel
              t={t}
              facilitiesData={facilitiesData}
              loading={facilitiesLoading}
              error={facilitiesError}
              selectedFacilityId={selectedFacilityId}
              onSelectFacility={setSelectedFacilityId}
              onRetry={loadFacilities}
            />
          )}

          <div className="footer-note" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span>
              Snapshot: <strong>{health?.snapshot?.id || "demo-csn-2026-12-21-v1"}</strong> ·{" "}
              {t.guestFooter}
            </span>
            <div style={{ display: "flex", gap: 6 }}>
              <button
                type="button"
                className="pin-chip"
                style={{ minHeight: 28, padding: "2px 8px", fontSize: 12 }}
                onClick={() => setShowPrivacy(true)}
              >
                Privacy
              </button>
              <button
                type="button"
                className="pin-chip"
                style={{ minHeight: 28, padding: "2px 8px", fontSize: 12 }}
                onClick={() => setShowModerator(true)}
              >
                Moderator
              </button>
            </div>
          </div>
        </section>

        <RouteMap
          origin={origin}
          destination={destination}
          routes={displayRoutes}
          selectedRouteId={selectedRouteId}
          facilities={facilitiesData?.facilities || []}
          showFacilities={activeTab === "support"}
          selectedFacilityId={activeTab === "support" ? selectedFacilityId : null}
          reportLocation={activeTab === "report" ? reportLocation : null}
          pickMode={pickMode}
          onMapPick={handleMapPick}
        />
      </main>

      {showSources && (
        <SourceModal
          dataStatus={dataStatus}
          loading={sourcesLoading}
          error={sourcesError}
          onClose={() => setShowSources(false)}
        />
      )}

      {showModerator && (
        <ModeratorModal
          onClose={() => setShowModerator(false)}
          onSnapshotPublished={() => {
            fetchHealth().then((h) => setHealth(h)).catch(() => {});
          }}
        />
      )}

      {showPrivacy && <PrivacyModal onClose={() => setShowPrivacy(false)} />}

      {showAuth && (
        <AuthModal
          onClose={() => setShowAuth(false)}
          onSelectSavedLocation={(loc) => {
            setDestination({ lat: loc.lat, lon: loc.lon, label: loc.label });
            setActiveTab("plan");
          }}
        />
      )}
    </div>
  );
}
