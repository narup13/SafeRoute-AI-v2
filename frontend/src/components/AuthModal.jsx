import React, { useEffect, useState } from "react";
import { Bookmark, LogOut, Phone, ShieldCheck, Trash2, User, X } from "lucide-react";
import {
  addMyContact,
  addMyLocation,
  deleteMyContact,
  deleteMyLocation,
  fetchMyContacts,
  fetchMyLocations,
  fetchMyReports,
  updateMyProfile,
} from "../api/client.js";
import { useAuth } from "../context/AuthContext.jsx";
import StatusBanner from "./StatusBanner.jsx";
import TurnstileWidget, { isTurnstileConfigured } from "./TurnstileWidget.jsx";

/**
 * Supabase Auth Modal: Sign In, Register, Email Verification hint, Forgot/Reset Password,
 * and Signed-In Account panel (Profile, Emergency Contacts, Saved Locations, My Reports, Sign Out).
 */
export default function AuthModal({ onClose, onSelectSavedLocation }) {
  const {
    configured,
    user,
    profile,
    role,
    accessToken,
    authNotice,
    clearAuthNotice,
    getValidAccessToken,
    passwordRecovery,
    signIn,
    signUp,
    signOut,
    sendPasswordReset,
    updatePassword,
    refreshProfile,
  } = useAuth();

  const [mode, setMode] = useState(passwordRecovery ? "update_password" : "signin"); // signin | signup | forgot | update_password
  const [accountTab, setAccountTab] = useState("profile"); // profile | contacts | locations | reports
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [captchaToken, setCaptchaToken] = useState(null);
  const [captchaResetKey, setCaptchaResetKey] = useState(0);

  // Account data
  const [contacts, setContacts] = useState([]);
  const [locations, setLocations] = useState([]);
  const [myReports, setMyReports] = useState([]);
  const [contactForm, setContactForm] = useState({ name: "", phone: "", relationship: "" });
  const [locForm, setLocForm] = useState({ label: "", lat: "19.8762", lon: "75.3282" });
  const [prefName, setPrefName] = useState(profile?.display_name || "");
  const [prefMode, setPrefMode] = useState(profile?.preferred_mode || "drive");

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    if (profile) {
      setPrefName(profile.display_name || "");
      setPrefMode(profile.preferred_mode || "drive");
    }
  }, [profile]);

  useEffect(() => {
    if (!accessToken) return;
    let active = true;
    const run = async () => {
      const token = (getValidAccessToken ? await getValidAccessToken() : accessToken) || accessToken;
      if (!token || !active) return;
      try {
        if (accountTab === "contacts") {
          const rows = await fetchMyContacts(token);
          if (active) setContacts(rows);
        } else if (accountTab === "locations") {
          const rows = await fetchMyLocations(token);
          if (active) setLocations(rows);
        } else if (accountTab === "reports") {
          const rows = await fetchMyReports(token);
          if (active) setMyReports(rows);
        }
      } catch (err) {
        if (!active) return;
        if (err?.status === 401) {
          setError("Your session expired. Please sign in again.");
        } else if (err?.status === 403) {
          setError("Access denied.");
        } else {
          setError(err.message || "Could not load account data.");
        }
      }
    };
    run();
    return () => {
      active = false;
    };
  }, [accessToken, accountTab, getValidAccessToken]);

  const handleAuthSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      if (mode === "signin") {
        await signIn({ email: email.trim(), password, captchaToken: captchaToken || undefined });
        setNotice("Signed in successfully.");
      } else if (mode === "signup") {
        await signUp({
          email: email.trim(),
          password,
          displayName: displayName.trim(),
          captchaToken: captchaToken || undefined,
        });
        setNotice("Account created! Check your email to verify your address before signing in.");
      } else if (mode === "forgot") {
        await sendPasswordReset(email.trim(), captchaToken || undefined);
        setNotice("Password reset link sent if an account exists for that email.");
      } else if (mode === "update_password") {
        await updatePassword(password);
        setNotice("Password updated successfully.");
        setMode("signin");
      }
      setPassword("");
    } catch (err) {
      setError(err.message || "Authentication failed.");
    } finally {
      setCaptchaToken(null);
      setCaptchaResetKey((k) => k + 1);
      setBusy(false);
    }
  };

  const handleSaveProfile = async () => {
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      await updateMyProfile(accessToken, { display_name: prefName, preferred_mode: prefMode });
      await refreshProfile();
      setNotice("Profile updated.");
    } catch (err) {
      setError(err.message || "Could not update profile.");
    } finally {
      setBusy(false);
    }
  };

  const handleAddContact = async (e) => {
    e.preventDefault();
    setError(null);
    try {
      await addMyContact(accessToken, contactForm);
      setContactForm({ name: "", phone: "", relationship: "" });
      setContacts(await fetchMyContacts(accessToken));
    } catch (err) {
      setError(err.message || "Could not add contact.");
    }
  };

  const handleAddLocation = async (e) => {
    e.preventDefault();
    setError(null);
    try {
      await addMyLocation(accessToken, {
        label: locForm.label,
        lat: Number(locForm.lat),
        lon: Number(locForm.lon),
      });
      setLocForm({ label: "", lat: "19.8762", lon: "75.3282" });
      setLocations(await fetchMyLocations(accessToken));
    } catch (err) {
      setError(err.message || "Could not save location.");
    }
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="auth-title">
      <div className="modal-card">
        <div className="modal-header">
          <h2 id="auth-title" style={{ margin: 0, fontSize: 20, color: "#142B3D", display: "flex", alignItems: "center", gap: 6 }}>
            <User size={20} style={{ color: "#087D79" }} aria-hidden="true" />
            {user ? "Your Account" : "Sign In / Register"}
          </h2>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} aria-label="Close account modal">
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        {!configured && (
          <StatusBanner
            tone="amber"
            title="Supabase Auth not configured locally"
            message="Guest route comparison works normally. Set VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY in frontend/.env to enable login, registration, and synced personal data."
          />
        )}

        {authNotice && !error && (
          <StatusBanner
            tone="amber"
            message={authNotice}
            action={
              clearAuthNotice ? (
                <button type="button" className="btn btn-secondary btn-sm" onClick={clearAuthNotice}>
                  Dismiss
                </button>
              ) : null
            }
          />
        )}

        {error && <StatusBanner tone="danger" message={error} />}
        {notice && <StatusBanner tone="info" message={notice} />}

        {!user && configured && (
          <form className="form-stack" onSubmit={handleAuthSubmit}>
            <div className="nav-tabs" style={{ gridTemplateColumns: "repeat(3, 1fr)" }}>
              <button type="button" className={`nav-tab ${mode === "signin" ? "active" : ""}`} onClick={() => setMode("signin")}>
                Sign In
              </button>
              <button type="button" className={`nav-tab ${mode === "signup" ? "active" : ""}`} onClick={() => setMode("signup")}>
                Register
              </button>
              <button type="button" className={`nav-tab ${mode === "forgot" ? "active" : ""}`} onClick={() => setMode("forgot")}>
                Reset
              </button>
            </div>

            {mode === "signup" && (
              <div>
                <label className="field-label" htmlFor="auth-name">Display name</label>
                <input id="auth-name" className="input-control" value={displayName} onChange={(e) => setDisplayName(e.target.value)} maxLength={80} />
              </div>
            )}

            {mode !== "update_password" && (
              <div>
                <label className="field-label" htmlFor="auth-email">Email</label>
                <input id="auth-email" type="email" required className="input-control" value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
            )}

            {mode !== "forgot" && (
              <div>
                <label className="field-label" htmlFor="auth-password">
                  {mode === "update_password" ? "New password (min 8 chars)" : "Password"}
                </label>
                <input id="auth-password" type="password" required minLength={8} className="input-control" value={password} onChange={(e) => setPassword(e.target.value)} />
              </div>
            )}

            {mode !== "update_password" && (
              <TurnstileWidget
                onVerify={setCaptchaToken}
                onExpire={() => setCaptchaToken(null)}
                resetKey={captchaResetKey}
              />
            )}

            <button
              type="submit"
              className="btn btn-primary"
              disabled={busy || (mode !== "update_password" && isTurnstileConfigured && !captchaToken)}
            >
              {busy
                ? "Please wait…"
                : mode === "signin"
                ? "Sign In"
                : mode === "signup"
                ? "Create Account"
                : mode === "forgot"
                ? "Send Reset Link"
                : "Update Password"}
            </button>
            <div className="meta-text" style={{ textAlign: "center" }}>
              Route comparison works without signing in (Guest mode).
            </div>
          </form>
        )}

        {user && (
          <div className="form-stack">
            <div className="summary-box" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
              <div>
                <div style={{ fontWeight: 700 }}>{profile?.display_name || user.email}</div>
                <div className="meta-text" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <ShieldCheck size={14} aria-hidden="true" />
                  Role: <strong>{role}</strong> · {user.email_confirmed_at ? "Email verified" : "Email unverified"}
                </div>
              </div>
              <button type="button" className="btn btn-secondary btn-sm" onClick={signOut}>
                <LogOut size={14} aria-hidden="true" /> Sign Out
              </button>
            </div>

            <div className="nav-tabs" style={{ gridTemplateColumns: "repeat(4, 1fr)" }}>
              <button type="button" className={`nav-tab ${accountTab === "profile" ? "active" : ""}`} onClick={() => setAccountTab("profile")}>Profile</button>
              <button type="button" className={`nav-tab ${accountTab === "contacts" ? "active" : ""}`} onClick={() => setAccountTab("contacts")}>Contacts</button>
              <button type="button" className={`nav-tab ${accountTab === "locations" ? "active" : ""}`} onClick={() => setAccountTab("locations")}>Places</button>
              <button type="button" className={`nav-tab ${accountTab === "reports" ? "active" : ""}`} onClick={() => setAccountTab("reports")}>Reports</button>
            </div>

            {accountTab === "profile" && (
              <div className="form-stack">
                <div>
                  <label className="field-label" htmlFor="pref-name">Display name</label>
                  <input id="pref-name" className="input-control" value={prefName} onChange={(e) => setPrefName(e.target.value)} maxLength={80} />
                </div>
                <div>
                  <label className="field-label" htmlFor="pref-mode">Default travel mode</label>
                  <select id="pref-mode" className="select-control" value={prefMode} onChange={(e) => setPrefMode(e.target.value)}>
                    <option value="drive">Drive</option>
                    <option value="two_wheeler">Two-wheeler</option>
                    <option value="walk">Walk</option>
                  </select>
                </div>
                <button type="button" className="btn btn-primary" onClick={handleSaveProfile} disabled={busy}>Save preferences</button>
              </div>
            )}

            {accountTab === "contacts" && (
              <div className="form-stack">
                <div className="meta-text">Private owner-only emergency contacts (never shared with guests or admins).</div>
                <form className="form-stack" style={{ gap: 6 }} onSubmit={handleAddContact}>
                  <div className="coord-row">
                    <input className="input-control" placeholder="Name" required value={contactForm.name} onChange={(e) => setContactForm({ ...contactForm, name: e.target.value })} />
                    <input className="input-control" placeholder="Phone" required value={contactForm.phone} onChange={(e) => setContactForm({ ...contactForm, phone: e.target.value })} />
                  </div>
                  <input className="input-control" placeholder="Relationship (optional)" value={contactForm.relationship} onChange={(e) => setContactForm({ ...contactForm, relationship: e.target.value })} />
                  <button type="submit" className="btn btn-primary btn-sm"><Phone size={14} aria-hidden="true" /> Add contact</button>
                </form>
                {contacts.map((c) => (
                  <div key={c.id} className="report-item" style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <div><strong>{c.name}</strong> · {c.phone} {c.relationship ? `(${c.relationship})` : ""}</div>
                    <button type="button" className="btn btn-secondary btn-sm" aria-label={`Delete ${c.name}`} onClick={async () => { await deleteMyContact(accessToken, c.id); setContacts(await fetchMyContacts(accessToken)); }}>
                      <Trash2 size={14} aria-hidden="true" />
                    </button>
                  </div>
                ))}
              </div>
            )}

            {accountTab === "locations" && (
              <div className="form-stack">
                <div className="meta-text">Private saved places for quick route planning.</div>
                <form className="form-stack" style={{ gap: 6 }} onSubmit={handleAddLocation}>
                  <input className="input-control" placeholder="Label (e.g., Hostel, Home)" required value={locForm.label} onChange={(e) => setLocForm({ ...locForm, label: e.target.value })} />
                  <div className="coord-row">
                    <input type="number" step="0.0001" className="input-control" required value={locForm.lat} onChange={(e) => setLocForm({ ...locForm, lat: e.target.value })} />
                    <input type="number" step="0.0001" className="input-control" required value={locForm.lon} onChange={(e) => setLocForm({ ...locForm, lon: e.target.value })} />
                  </div>
                  <button type="submit" className="btn btn-primary btn-sm"><Bookmark size={14} aria-hidden="true" /> Save place</button>
                </form>
                {locations.map((loc) => (
                  <div key={loc.id} className="report-item" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                    <button type="button" className="pin-chip" onClick={() => { if (onSelectSavedLocation) onSelectSavedLocation(loc); onClose(); }}>
                      {loc.label} ({loc.lat.toFixed(4)}, {loc.lon.toFixed(4)})
                    </button>
                    <button type="button" className="btn btn-secondary btn-sm" aria-label={`Delete ${loc.label}`} onClick={async () => { await deleteMyLocation(accessToken, loc.id); setLocations(await fetchMyLocations(accessToken)); }}>
                      <Trash2 size={14} aria-hidden="true" />
                    </button>
                  </div>
                ))}
              </div>
            )}

            {accountTab === "reports" && (
              <div className="form-stack" style={{ gap: 8 }}>
                {myReports.length === 0 ? (
                  <div className="meta-text">You have not submitted any reports while signed in.</div>
                ) : (
                  myReports.map((r) => (
                    <div key={r.id} className="report-item">
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <strong style={{ textTransform: "capitalize" }}>{r.type.replace("_", " ")}</strong>
                        <span className={`status-pill ${r.status === "approved" ? "observed" : "unobserved"}`}>{r.status}</span>
                      </div>
                      <div className="meta-text">{r.edge_id || "Pinned coordinate"} {r.reviewer_note ? `· Reviewer: ${r.reviewer_note}` : ""}</div>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
