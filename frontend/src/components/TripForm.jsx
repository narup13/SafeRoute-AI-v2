import React, { useState } from "react";
import { Bike, Car, CloudRain, Crosshair, Footprints, MapPin, Navigation } from "lucide-react";

const VEHICLE_OPTIONS = [
  {
    value: "drive",
    label: "Car",
    Icon: Car,
    summary: "Crash-history weight 0.38 · excludes footways & cycleways",
    note: "Unvalidated heuristic default",
  },
  {
    value: "two_wheeler",
    label: "Motorcycle",
    Icon: Bike,
    summary: "Road-surface weight 0.34 (1.35× penalty) · weather 1.25×",
    note: "Unvalidated heuristic default",
  },
  {
    value: "walk",
    label: "Pedestrian",
    Icon: Footprints,
    summary: "Lighting weight 0.37 (1.30× night) · excludes motorways & trunk roads",
    note: "Unvalidated heuristic default",
  },
];
import StatusBanner from "./StatusBanner.jsx";
import PlaceSearchInput from "./PlaceSearchInput.jsx";

/**
 * Screen 01 — Plan your journey (TripForm)
 * Phase 1: Place-search autocomplete, drive/two-wheeler/walk modes, live weather pill, and i18n.
 */
export default function TripForm({
  t,
  landmarks,
  origin,
  destination,
  travelMode,
  detourCap,
  departureTime,
  limitedDemo,
  weather,
  pickMode,
  loading,
  error,
  onOriginChange,
  onDestinationChange,
  onTravelModeChange,
  onDetourCapChange,
  onDepartureTimeChange,
  onLimitedDemoChange,
  onPickModeChange,
  onSubmit,
  onRetry,
}) {
  const [validationError, setValidationError] = useState(null);
  const [geoMessage, setGeoMessage] = useState(null);

  const handleLandmarkSelect = (which, id) => {
    const lm = landmarks.find((item) => item.id === id);
    if (!lm) return;
    if (which === "origin") {
      onOriginChange({ lat: lm.location.lat, lon: lm.location.lon, label: lm.name });
    } else {
      onDestinationChange({ lat: lm.location.lat, lon: lm.location.lon, label: lm.name });
    }
    setValidationError(null);
  };

  const handleUseMyLocation = () => {
    if (!navigator.geolocation) {
      setGeoMessage("Geolocation is not supported in this browser.");
      return;
    }
    setGeoMessage("Requesting location permission…");
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        onOriginChange({
          lat: Number(pos.coords.latitude.toFixed(5)),
          lon: Number(pos.coords.longitude.toFixed(5)),
          label: "Current location (GPS)",
        });
        setGeoMessage("Origin updated from your device location.");
      },
      () => {
        setGeoMessage("Location permission denied or unavailable. Use map pins or search instead.");
      },
      { enableHighAccuracy: false, timeout: 8000 }
    );
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    const oLat = Number(origin.lat);
    const oLon = Number(origin.lon);
    const dLat = Number(destination.lat);
    const dLon = Number(destination.lon);

    if (
      !Number.isFinite(oLat) ||
      !Number.isFinite(oLon) ||
      oLat < -90 ||
      oLat > 90 ||
      oLon < -180 ||
      oLon > 180
    ) {
      setValidationError({ field: "origin", msg: "Enter valid origin latitude/longitude coordinates." });
      document.getElementById("origin-lat")?.focus();
      return;
    }
    if (
      !Number.isFinite(dLat) ||
      !Number.isFinite(dLon) ||
      dLat < -90 ||
      dLat > 90 ||
      dLon < -180 ||
      dLon > 180
    ) {
      setValidationError({ field: "destination", msg: "Enter valid destination latitude/longitude coordinates." });
      document.getElementById("dest-lat")?.focus();
      return;
    }
    setValidationError(null);
    onSubmit();
  };

  return (
    <form className="form-stack" onSubmit={handleSubmit} noValidate>
      <div>
        <h1 className="screen-heading">{t.planHeading}</h1>
        <p className="screen-lead">{t.planLead}</p>
      </div>

      {weather && (
        <div className={`weather-chip ${weather.status === "live" ? "" : "stale"}`} role="status">
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <CloudRain size={15} aria-hidden="true" />
            <strong>{t.liveWeatherLabel}:</strong>{" "}
            {weather.status === "unavailable" ? t.weatherUnavailable : weather.condition}
          </span>
          {weather.temperature_c != null && <strong>{weather.temperature_c}°C</strong>}
        </div>
      )}

      {error && (
        <StatusBanner
          tone={error.code === "NETWORK_ERROR" || error.status === 503 ? "danger" : "amber"}
          title={error.code === "NO_ROUTE_FOUND" ? "No connected route" : "Could not compare routes"}
          message={error.message}
          action={
            error.code === "NETWORK_ERROR" || error.status === 503 ? (
              <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
                Retry request
              </button>
            ) : null
          }
        />
      )}

      {/* FROM */}
      <div>
        <label className="field-label" htmlFor="origin-search">
          {t.fromLabel}
        </label>
        <PlaceSearchInput
          id="origin-search"
          placeholder={t.searchPlaceholder}
          onSelect={(item) => {
            onOriginChange(item);
            setValidationError(null);
          }}
        />
        <select
          id="origin-preset"
          className="select-control"
          aria-label="Origin preset"
          value={
            landmarks.find(
              (l) =>
                Math.abs(l.location.lat - Number(origin.lat)) < 0.0002 &&
                Math.abs(l.location.lon - Number(origin.lon)) < 0.0002
            )?.id || ""
          }
          onChange={(e) => handleLandmarkSelect("origin", e.target.value)}
        >
          <option value="">{origin.label || "Custom pin / coordinates"}</option>
          {landmarks.map((lm) => (
            <option key={lm.id} value={lm.id}>
              {lm.name}
            </option>
          ))}
        </select>
        <div className="coord-row">
          <input
            id="origin-lat"
            type="number"
            step="0.0001"
            className="input-control"
            aria-label="Origin latitude"
            placeholder="Lat"
            value={origin.lat}
            onChange={(e) => onOriginChange({ ...origin, lat: e.target.value, label: "Custom pin A" })}
          />
          <input
            type="number"
            step="0.0001"
            className="input-control"
            aria-label="Origin longitude"
            placeholder="Lon"
            value={origin.lon}
            onChange={(e) => onOriginChange({ ...origin, lon: e.target.value, label: "Custom pin A" })}
          />
        </div>
        <div className="pin-btn-row">
          <button
            type="button"
            className={`pin-chip ${pickMode === "origin" ? "active" : ""}`}
            onClick={() => onPickModeChange(pickMode === "origin" ? null : "origin")}
          >
            <MapPin size={14} aria-hidden="true" />
            {pickMode === "origin" ? t.tapMapA : t.setAOnMap}
          </button>
          <button type="button" className="pin-chip" onClick={handleUseMyLocation}>
            <Crosshair size={14} aria-hidden="true" />
            {t.useGps}
          </button>
        </div>
        {geoMessage && <div className="meta-text" style={{ marginTop: 4 }}>{geoMessage}</div>}
        {validationError?.field === "origin" && (
          <div className="inline-error">{validationError.msg}</div>
        )}
      </div>

      {/* TO */}
      <div>
        <label className="field-label" htmlFor="dest-search">
          {t.toLabel}
        </label>
        <PlaceSearchInput
          id="dest-search"
          placeholder={t.searchPlaceholder}
          onSelect={(item) => {
            onDestinationChange(item);
            setValidationError(null);
          }}
        />
        <select
          id="dest-preset"
          className="select-control"
          aria-label="Destination preset"
          value={
            landmarks.find(
              (l) =>
                Math.abs(l.location.lat - Number(destination.lat)) < 0.0002 &&
                Math.abs(l.location.lon - Number(destination.lon)) < 0.0002
            )?.id || ""
          }
          onChange={(e) => handleLandmarkSelect("destination", e.target.value)}
        >
          <option value="">{destination.label || "Custom pin / coordinates"}</option>
          {landmarks.map((lm) => (
            <option key={lm.id} value={lm.id}>
              {lm.name}
            </option>
          ))}
        </select>
        <div className="coord-row">
          <input
            id="dest-lat"
            type="number"
            step="0.0001"
            className="input-control"
            aria-label="Destination latitude"
            placeholder="Lat"
            value={destination.lat}
            onChange={(e) =>
              onDestinationChange({ ...destination, lat: e.target.value, label: "Custom pin B" })
            }
          />
          <input
            type="number"
            step="0.0001"
            className="input-control"
            aria-label="Destination longitude"
            placeholder="Lon"
            value={destination.lon}
            onChange={(e) =>
              onDestinationChange({ ...destination, lon: e.target.value, label: "Custom pin B" })
            }
          />
        </div>
        <div className="pin-btn-row">
          <button
            type="button"
            className={`pin-chip ${pickMode === "destination" ? "active" : ""}`}
            onClick={() => onPickModeChange(pickMode === "destination" ? null : "destination")}
          >
            <MapPin size={14} aria-hidden="true" />
            {pickMode === "destination" ? t.tapMapB : t.setBOnMap}
          </button>
        </div>
        {validationError?.field === "destination" && (
          <div className="inline-error">{validationError.msg}</div>
        )}
      </div>

      {/* TRAVEL MODE / VEHICLE SELECTOR */}
      <div>
        <span className="field-label" id="travel-mode-label">
          {t.travelMode}
        </span>
        <div
          className="vehicle-selector"
          role="radiogroup"
          aria-labelledby="travel-mode-label"
        >
          {VEHICLE_OPTIONS.map((opt) => {
            const VIcon = opt.Icon;
            const active = travelMode === opt.value;
            return (
              <button
                key={opt.value}
                type="button"
                role="radio"
                aria-checked={active}
                className={`vehicle-btn ${active ? "active" : ""}`}
                onClick={() => onTravelModeChange(opt.value)}
              >
                <VIcon size={18} aria-hidden="true" />
                <span>{opt.label}</span>
              </button>
            );
          })}
        </div>
        {(() => {
          const activeOpt =
            VEHICLE_OPTIONS.find((o) => o.value === travelMode) || VEHICLE_OPTIONS[0];
          return (
            <div className="profile-hint" role="note">
              <div>{activeOpt.summary}</div>
              <div className="profile-hint-tag">{activeOpt.note}</div>
            </div>
          );
        })()}
      </div>

      {/* MAXIMUM EXTRA TIME */}
      <div className="detour-box">
        <div className="detour-header">
          <label htmlFor="detour-cap-slider">{t.maxExtraTime}</label>
          <span>
            {Math.round(detourCap * 100)}% {t.detourLimit}
          </span>
        </div>
        <input
          id="detour-cap-slider"
          type="range"
          min="0"
          max="50"
          step="5"
          className="range-input"
          value={Math.round(detourCap * 100)}
          onChange={(e) => onDetourCapChange(Number(e.target.value) / 100)}
        />
        <div className="meta-text" style={{ display: "flex", justifyContent: "space-between" }}>
          <span>0%</span>
          <span>Default 25%</span>
          <span>50%</span>
        </div>
      </div>

      {/* DEPARTURE TIME */}
      <div>
        <label className="field-label" htmlFor="departure-time">
          {t.departureTime}
        </label>
        <input
          id="departure-time"
          type="datetime-local"
          className="input-control"
          value={departureTime}
          onChange={(e) => onDepartureTimeChange(e.target.value)}
        />
      </div>

      {/* DEMO SCENARIO TOGGLE */}
      <label className="toggle-row" htmlFor="limited-evidence-toggle">
        <span>{t.simulateLimited}</span>
        <input
          id="limited-evidence-toggle"
          type="checkbox"
          checked={limitedDemo}
          onChange={(e) => onLimitedDemoChange(e.target.checked)}
        />
      </label>

      <button type="submit" className="btn btn-primary" disabled={loading}>
        <Navigation size={18} aria-hidden="true" />
        {loading ? t.comparingBtn : t.compareBtn}
      </button>

      <div className="meta-text" style={{ textAlign: "center" }}>
        {t.estimatesOnly}
      </div>
    </form>
  );
}
