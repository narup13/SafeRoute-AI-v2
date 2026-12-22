/**
 * SafeRoute AI API client.
 * Uses VITE_API_BASE_URL in production (e.g. Render backend), or relative /api/v1 via Vite proxy locally.
 */
const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");
const PREFIX = `${API_BASE}/api/v1`;

async function requestJson(path, options = {}) {
  let response;
  try {
    response = await fetch(`${PREFIX}${path}`, {
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        ...(options.headers || {}),
      },
      ...options,
    });
  } catch (err) {
    const error = new Error(
      "Could not reach the SafeRoute AI service. Check your connection or retry."
    );
    error.code = "NETWORK_ERROR";
    error.status = 0;
    throw error;
  }

  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }

  if (!response.ok) {
    const apiErr = data?.error || {};
    const msg =
      apiErr.message ||
      (response.status === 500 && !data
        ? "Backend API server is unreachable (port 8000). Check the backend terminal for startup errors (e.g., DATABASE_URL)."
        : `Request failed (HTTP ${response.status}).`);
    const error = new Error(msg);
    error.code = apiErr.code || `HTTP_${response.status}`;
    error.status = response.status;
    error.details = apiErr.details || null;
    throw error;
  }

  return data;
}

export function fetchHealth() {
  return requestJson("/health");
}

export function fetchLandmarks() {
  return requestJson("/landmarks");
}

export function compareRoutes(payload, signal) {
  return requestJson("/routes/compare", {
    method: "POST",
    body: JSON.stringify(payload),
    signal,
  });
}

export async function planRoutesV2(payload, signal) {
  const url = `${API_BASE}/api/v2/routes/plan`;
  let response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
      signal,
    });
  } catch (err) {
    if (err?.name === "AbortError") throw err;
    const error = new Error(
      "Could not reach the SafeRoute AI service. Check your connection or retry."
    );
    error.code = "NETWORK_ERROR";
    error.status = 0;
    throw error;
  }

  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    const apiErr = data?.error || {};
    const msg =
      apiErr.message ||
      (response.status === 500 && !data
        ? "Backend API server is unreachable (port 8000). Check the backend terminal for startup errors (e.g., DATABASE_URL)."
        : `Request failed (HTTP ${response.status}).`);
    const error = new Error(msg);
    error.code = apiErr.code || `HTTP_${response.status}`;
    error.status = response.status;
    error.details = apiErr.details || null;
    throw error;
  }
  return data;
}

export async function fetchMobilityProfiles() {
  const response = await fetch(`${API_BASE}/api/v2/routes/profiles`, {
    headers: { Accept: "application/json" },
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

export async function compareModesV2(payload, signal) {
  const response = await fetch(`${API_BASE}/api/v2/routes/compare-modes`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
    signal,
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

export function fetchDataStatus() {
  return requestJson("/data/status");
}

export function fetchFacilities() {
  return requestJson("/facilities");
}

export function fetchReports() {
  return requestJson("/reports");
}

export function submitHazardReport(payload, accessToken = null) {
  const headers = accessToken ? { Authorization: `Bearer ${accessToken}` } : {};
  return requestJson("/reports", {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
}

// ---- Authenticated User Profile, Emergency Contacts & Saved Locations ----
export function fetchMyProfile(accessToken) {
  return requestJson("/me", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}

export function updateMyProfile(accessToken, payload) {
  return requestJson("/me", {
    method: "PATCH",
    headers: { Authorization: `Bearer ${accessToken}` },
    body: JSON.stringify(payload),
  });
}

export function fetchMyReports(accessToken) {
  return requestJson("/me/reports", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}

export function fetchMyContacts(accessToken) {
  return requestJson("/me/contacts", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}

export function addMyContact(accessToken, payload) {
  return requestJson("/me/contacts", {
    method: "POST",
    headers: { Authorization: `Bearer ${accessToken}` },
    body: JSON.stringify(payload),
  });
}

export function deleteMyContact(accessToken, contactId) {
  return requestJson(`/me/contacts/${encodeURIComponent(contactId)}`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}

export function fetchMyLocations(accessToken) {
  return requestJson("/me/locations", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}

export function addMyLocation(accessToken, payload) {
  return requestJson("/me/locations", {
    method: "POST",
    headers: { Authorization: `Bearer ${accessToken}` },
    body: JSON.stringify(payload),
  });
}

export function deleteMyLocation(accessToken, locationId) {
  return requestJson(`/me/locations/${encodeURIComponent(locationId)}`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}

export function fetchWeatherCurrent(refresh = false) {
  return requestJson(`/weather/current${refresh ? "?refresh=true" : ""}`);
}

export function searchPlaces(query) {
  return requestJson(`/geocode?q=${encodeURIComponent(query)}&limit=6`);
}

/**
 * Build a Google Maps turn-by-turn handoff URL with sampled waypoints along the chosen GeoJSON route.
 */
export function buildGoogleMapsUrl(route, mode = "drive") {
  const coords = route?.geometry?.coordinates || [];
  if (coords.length < 2) return null;
  const origin = `${coords[0][1]},${coords[0][0]}`;
  const dest = `${coords[coords.length - 1][1]},${coords[coords.length - 1][0]}`;

  // Sample up to 6 intermediate waypoints so Google Maps follows the chosen corridor.
  const inner = coords.slice(1, -1);
  const waypoints = [];
  if (inner.length > 0) {
    const step = Math.max(1, Math.ceil(inner.length / 6));
    for (let i = 0; i < inner.length && waypoints.length < 6; i += step) {
      waypoints.push(`${inner[i][1]},${inner[i][0]}`);
    }
  }

  const gMode = mode === "walk" ? "walking" : mode === "two_wheeler" ? "two-wheeler" : "driving";
  const params = new URLSearchParams({
    api: "1",
    origin,
    destination: dest,
    travelmode: gMode,
  });
  if (waypoints.length > 0) {
    params.set("waypoints", waypoints.join("|"));
  }
  return `https://www.google.com/maps/dir/?${params.toString()}`;
}

/**
 * Build an OpenStreetMap directions handoff URL (GraphHopper/FOSSGIS routing).
 */
export function buildOpenStreetMapUrl(route, mode = "drive") {
  const coords = route?.geometry?.coordinates || [];
  if (coords.length < 2) return null;
  const oLat = coords[0][1];
  const oLon = coords[0][0];
  const dLat = coords[coords.length - 1][1];
  const dLon = coords[coords.length - 1][0];
  const engine = mode === "walk" ? "fossgis_osrm_foot" : "fossgis_osrm_car";
  return `https://www.openstreetmap.org/directions?engine=${engine}&route=${oLat}%2C${oLon}%3B${dLat}%2C${dLon}`;
}

export function fetchAdminReports(token, status = "pending_review") {
  return requestJson(`/admin/reports?status=${encodeURIComponent(status)}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
}

export function reviewAdminReport(token, reportId, payload) {
  return requestJson(`/admin/reports/${encodeURIComponent(reportId)}/review`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: JSON.stringify(payload),
  });
}

export function publishVerifiedSnapshot(token) {
  return requestJson("/admin/snapshots/publish", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
}

// ---- Phase 4: Hazard Trust & Verification Lifecycle (v2 API) ----
async function requestV2(path, options = {}) {
  const response = await fetch(`${API_BASE}/api/v2${path}`, {
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    const apiErr = data?.error || {};
    const err = new Error(apiErr.message || `Request failed (HTTP ${response.status}).`);
    err.code = apiErr.code || `HTTP_${response.status}`;
    err.status = response.status;
    throw err;
  }
  return data;
}

export function fetchHazardsV2(status = "all") {
  return requestV2(`/hazards?status=${encodeURIComponent(status)}`);
}

export function createHazardV2(token, payload) {
  return requestV2("/hazards", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: JSON.stringify(payload),
  });
}

export function confirmHazardV2(token, hazardId, vote, note = null) {
  return requestV2(`/hazards/${encodeURIComponent(hazardId)}/confirm`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: JSON.stringify({ vote, note: note || null }),
  });
}

export function fetchAdminHazardsV2(token, status = "all") {
  return requestV2(`/hazards/admin/queue?status=${encodeURIComponent(status)}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
}

export function transitionHazardV2(token, hazardId, targetStatus, reviewerNote = null) {
  return requestV2(`/hazards/${encodeURIComponent(hazardId)}/transition`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: JSON.stringify({
      target_status: targetStatus,
      reviewer_note: reviewerNote || null,
    }),
  });
}

// ---- Phase 5: Arrival-Time Weather Risk Assessment (v2 API) ----
export function compareDeparturesV2(payload, signal) {
  return requestV2("/arrival/compare-departures", {
    method: "POST",
    body: JSON.stringify(payload),
    signal,
  });
}

// ---- Phase 6: Emergency Accessibility (v2 API) ----
export function assessEmergencyAccessV2(payload, signal) {
  return requestV2("/emergency/assess", {
    method: "POST",
    body: JSON.stringify(payload),
    signal,
  });
}
