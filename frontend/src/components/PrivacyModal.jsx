import React, { useEffect } from "react";
import { Shield, X } from "lucide-react";

/**
 * In-app plain-language Privacy Policy modal (links to full policy in docs/PRIVACY_POLICY.md).
 */
export default function PrivacyModal({ onClose }) {
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="privacy-title">
      <div className="modal-card">
        <div className="modal-header">
          <h2 id="privacy-title" style={{ margin: 0, fontSize: 20, color: "#142B3D", display: "flex", alignItems: "center", gap: 6 }}>
            <Shield size={20} style={{ color: "#087D79" }} aria-hidden="true" />
            Privacy &amp; Safety Notice
          </h2>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={onClose}
            aria-label="Close privacy policy"
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        <div className="form-stack" style={{ gap: 10, fontSize: 14, color: "#142B3D", lineHeight: 1.5 }}>
          <div>
            <strong>No accounts or journey logging:</strong> Origin and destination coordinates are
            processed transiently in memory and are not logged on our servers.
          </div>
          <div>
            <strong>Opt-in GPS only:</strong> Location permission is never requested automatically.
          </div>
          <div>
            <strong>Hazard reports &amp; audits:</strong> Only hazard type, road segment/pin, optional
            note, and timestamps (14-day default expiry) are stored. Do not enter personal info.
          </div>
          <div>
            <strong>No demographic profiling:</strong> Scores use road, surface, lighting, weather, and
            licensed incident evidence only — never demographic proxies.
          </div>
          <div>
            <strong>Offline cache:</strong> Your browser keeps your latest route comparison inside
            IndexedDB with a saved date/time so offline results are clearly dated.
          </div>
          <div>
            <strong>External services:</strong> OpenStreetMap tiles, Open-Meteo weather (city center
            coordinates only), and Photon/Nominatim search.
          </div>
          <div className="banner amber">
            Estimates only. SafeRoute AI never guarantees a safe journey. In an emergency, call <strong>112</strong>.
          </div>
        </div>
      </div>
    </div>
  );
}
