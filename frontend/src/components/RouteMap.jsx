import React, { useEffect, useRef } from "react";
import L from "leaflet";

const PILOT_CENTER = [19.878, 75.335];
const TILE_URL =
  import.meta.env.VITE_TILE_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTRIBUTION =
  import.meta.env.VITE_TILE_ATTRIBUTION ||
  '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors';

function escapeHtml(raw) {
  return String(raw ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function makeBadgeIcon(label, className) {
  return L.divIcon({
    className: "",
    html: `<div class="marker-badge ${className}">${escapeHtml(label)}</div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
    popupAnchor: [0, -14],
  });
}

const ROUTE_STYLES = {
  fastest: { color: "#536575", dashArray: "9 7" },
  balanced: { color: "#1d5fa7", dashArray: "12 5 2 5" },
  lower_estimated_risk: { color: "#087D79", dashArray: undefined },
  shortest_distance: { color: "#7a5c3e", dashArray: "2 6" },
};

/**
 * Interactive Leaflet RouteMap with distinct line styles + legend + OSM attribution.
 * Never uses color alone to convey risk or route type.
 */
export default function RouteMap({
  origin,
  destination,
  routes = [],
  selectedRouteId,
  facilities = [],
  showFacilities = false,
  selectedFacilityId,
  reportLocation = null,
  pickMode,
  onMapPick,
}) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const layerGroupRef = useRef(null);
  const pickModeRef = useRef(pickMode);
  const onMapPickRef = useRef(onMapPick);

  useEffect(() => {
    pickModeRef.current = pickMode;
  }, [pickMode]);

  useEffect(() => {
    onMapPickRef.current = onMapPick;
  }, [onMapPick]);

  // Initialize Leaflet map once
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const map = L.map(containerRef.current, {
      center: PILOT_CENTER,
      zoom: 13,
      zoomControl: true,
    });

    L.tileLayer(TILE_URL, {
      attribution: TILE_ATTRIBUTION,
      maxZoom: 19,
    }).addTo(map);

    layerGroupRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;

    // Ensure Leaflet recalculates tile bounds after layout paint or viewport resize.
    const rafId = requestAnimationFrame(() => map.invalidateSize());
    let resizeObserver = null;
    if (typeof ResizeObserver !== "undefined" && containerRef.current) {
      resizeObserver = new ResizeObserver(() => {
        map.invalidateSize();
      });
      resizeObserver.observe(containerRef.current);
    }

    map.on("click", (e) => {
      if (pickModeRef.current && onMapPickRef.current) {
        onMapPickRef.current(
          pickModeRef.current,
          Number(e.latlng.lat.toFixed(5)),
          Number(e.latlng.lng.toFixed(5))
        );
      }
    });

    return () => {
      cancelAnimationFrame(rafId);
      if (resizeObserver) resizeObserver.disconnect();
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Re-render markers, polylines, facilities, and hazard pin when state changes
  useEffect(() => {
    const map = mapRef.current;
    const group = layerGroupRef.current;
    if (!map || !group) return;

    group.clearLayers();
    const boundsPoints = [];

    // Draw routes: fastest dashed slate, lower estimated risk solid teal
    const orderedRoutes = [...routes].sort((a, b) => {
      if (a.route_id === selectedRouteId) return 1;
      if (b.route_id === selectedRouteId) return -1;
      return 0;
    });

    orderedRoutes.forEach((route) => {
      const coords = (route.geometry?.coordinates || []).map(([lon, lat]) => [lat, lon]);
      if (coords.length < 2) return;
      coords.forEach((pt) => boundsPoints.push(pt));

      const style = ROUTE_STYLES[route.kind] || ROUTE_STYLES.fastest;
      const isSelected = route.route_id === selectedRouteId;

      const line = L.polyline(coords, {
        color: style.color,
        weight: isSelected ? 6 : 4,
        opacity: isSelected ? 0.95 : 0.72,
        dashArray: style.dashArray,
        lineCap: "round",
        lineJoin: "round",
      });

      line.bindTooltip(
        `${route.label}: ${route.travel_min.toFixed(1)} min · Score ${route.score.toFixed(0)} · Conf ${route.confidence.toFixed(0)}`,
        { sticky: true }
      );
      line.addTo(group);
    });

    // Origin marker A
    const oLat = Number(origin.lat);
    const oLon = Number(origin.lon);
    if (Number.isFinite(oLat) && Number.isFinite(oLon)) {
      L.marker([oLat, oLon], { icon: makeBadgeIcon("A", "marker-a") })
        .bindPopup(`<strong>Origin (A)</strong><br/>${escapeHtml(origin.label || "")}`)
        .addTo(group);
      boundsPoints.push([oLat, oLon]);
    }

    // Destination marker B
    const dLat = Number(destination.lat);
    const dLon = Number(destination.lon);
    if (Number.isFinite(dLat) && Number.isFinite(dLon)) {
      L.marker([dLat, dLon], { icon: makeBadgeIcon("B", "marker-b") })
        .bindPopup(`<strong>Destination (B)</strong><br/>${escapeHtml(destination.label || "")}`)
        .addTo(group);
      boundsPoints.push([dLat, dLon]);
    }

    // P1 Emergency Facilities (H / P)
    if (showFacilities) {
      facilities.forEach((fac) => {
        const isHospital = fac.category === "hospital";
        const marker = L.marker([fac.location.lat, fac.location.lon], {
          icon: makeBadgeIcon(isHospital ? "H" : "P", isHospital ? "marker-h" : "marker-p"),
        }).bindPopup(
          `<strong>${escapeHtml(fac.name)}</strong><br/>${escapeHtml(fac.address_hint)}<br/><em>Availability not verified</em>`
        );
        marker.addTo(group);
        if (fac.id === selectedFacilityId) {
          marker.openPopup();
          map.setView([fac.location.lat, fac.location.lon], Math.max(map.getZoom(), 14));
        }
      });
    }

    // P1 Report hazard pin (!)
    if (reportLocation && Number.isFinite(Number(reportLocation.lat)) && Number.isFinite(Number(reportLocation.lon))) {
      L.marker([Number(reportLocation.lat), Number(reportLocation.lon)], {
        icon: makeBadgeIcon("!", "marker-rpt"),
      })
        .bindPopup("<strong>Selected hazard location</strong><br/>Pending review only")
        .addTo(group);
    }

    // Fit bounds cleanly when routes exist and user isn't inspecting a specific facility
    if (!selectedFacilityId && boundsPoints.length >= 2) {
      const b = L.latLngBounds(boundsPoints);
      if (b.isValid()) {
        map.invalidateSize();
        map.fitBounds(b, { padding: [46, 46], maxZoom: 15 });
      }
    }
  }, [origin, destination, routes, selectedRouteId, facilities, showFacilities, selectedFacilityId, reportLocation]);

  return (
    <div className="map-stage" aria-label="Interactive route comparison map">
      <div ref={containerRef} className="leaflet-map-fill" />

      {pickMode && (
        <div className="map-pick-hint">
          {pickMode === "origin"
            ? "Click map to place Origin (A)"
            : pickMode === "destination"
            ? "Click map to place Destination (B)"
            : "Click map to place Hazard pin (!)"}
        </div>
      )}

      <div className="map-legend" aria-label="Map route legend">
        <div className="map-legend-row">
          <span className="swatch-line fastest" aria-hidden="true" />
          <span>Fastest (dashed gray)</span>
        </div>
        <div className="map-legend-row">
          <span className="swatch-line balanced" aria-hidden="true" />
          <span>Balanced (dash-dot blue)</span>
        </div>
        <div className="map-legend-row">
          <span className="swatch-line lower-risk" aria-hidden="true" />
          <span>Lower est. risk (solid teal)</span>
        </div>
        {routes.some((r) => r.kind === "shortest_distance") && (
          <div className="map-legend-row">
            <span className="swatch-line shortest-distance" aria-hidden="true" />
            <span>Shortest dist. (dotted brown)</span>
          </div>
        )}
        {showFacilities && (
          <div className="map-legend-row" style={{ marginTop: 2, fontSize: 12, color: "#536575" }}>
            <span><strong>H</strong> Hospital · <strong>P</strong> Police (unverified)</span>
          </div>
        )}
      </div>
    </div>
  );
}
