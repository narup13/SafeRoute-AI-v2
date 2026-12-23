# SafeRoute AI v2.0 — Authentication & Authorization Debug Report

**Date:** 2026-12-23  
**Branch:** `feature/v2-evidence-aware-routing`  
**Scope:** Intermittent `HTTP 401 Unauthorized` responses on `GET /api/v1/me` and `GET /api/v1/admin/reports`.

---

## 1. Root Cause Analysis

### Expected 401 Responses (Correct Security Behavior)
- Direct unauthenticated requests to `GET /api/v1/me` and `GET /api/v1/admin/reports` **must** return `401 UNAUTHORIZED`.
- Forged legacy `HS256` tokens or unsigned `alg: none` tokens **must** return `401 INVALID_TOKEN_ALG` because `ALLOW_LEGACY_HS256_JWT=false` (protecting against the previously exposed legacy secret).
- Authenticated `user`-role requests to `GET /api/v1/admin/reports` **must** return `403 FORBIDDEN` (not `401`).

### Actual Bugs Found Causing Intermittent 401 Spam
1. **Duplicate `GET /api/v1/me` on Page Load (`AuthContext.jsx`):**
   - `supabase.auth.getSession()` and `onAuthStateChange("INITIAL_SESSION")` both fired `loadProfile(access_token)` simultaneously — producing duplicate `/api/v1/me (x2)` calls on startup.
2. **Stale / Expired / Retired-Key Token Stuck in Browser Storage (`AuthContext.jsx`):**
   - Previously, `loadProfile()` caught `401` errors silently (`catch { setProfile(null); }`) **without** refreshing the session, clearing the dead session, or stopping repeated requests using the same failing token.
   - Any browser holding a pre-rotation `HS256` token or expired `ES256` token generated repeated `401` responses with no visible session-expired message.
3. **No Proactive Token Refresh Before Protected Calls (`AuthModal.jsx`, `ModeratorModal.jsx`):**
   - Protected account tabs (`contacts`, `locations`, `reports`) and moderator queue calls reused `accessToken` directly without checking `expires_at` or calling `supabase.auth.refreshSession()`.
   - `AuthModal.jsx` silently swallowed errors via `.catch(() => {})`; `ModeratorModal.jsx` silently swallowed `fetchAdminHazardsV2()` errors via `.catch(() => ({ hazards: [] }))`.
4. **Missing Auth-Init Guard & 401 vs. 403 Messaging (`ModeratorModal.jsx`):**
   - `ModeratorModal` auto-load did not wait for `!authLoading` and did not separate `401` (*session expired / key changed*) from `403` (*access denied*).
5. **No Automatic JWKS Refresh on Rotated `kid` (`backend/app/auth.py`):**
   - When Supabase rotates an asymmetric signing key, a cached `PyJWKClient` could return `401 UNKNOWN_KEY_ID` until TTL expiry.

---

## 2. Implemented Fixes

| File | Change |
|---|---|
| `backend/app/auth.py` | Added rate-limited single JWKS cache refresh (`_JWKS_REFRESH_COOLDOWN_SEC = 60.0`) on unknown `kid` before returning `401 UNKNOWN_KEY_ID`. Kept `ALLOW_LEGACY_HS256_JWT=false`, `ENABLE_BREAK_GLASS_KEY=false`, signature/`alg`/`iss`/`aud`/`exp` checks, and DB-authoritative RBAC unchanged. |
| `frontend/src/context/AuthContext.jsx` | Waits for session initialization (`loading`), deduplicates `INITIAL_SESSION` vs. `getSession()` via `lastLoadedTokenRef` / `failedTokenRef` / `inFlightRef`, attempts **one** `refreshSession()` on `401`, clears stale sessions locally with clear `authNotice` (`"Your previous session used a retired signing key..."` or `"Your session expired..."`), exposes `getValidAccessToken()`, and gates `isModeratorOrAdmin` on `!loading && profile`. |
| `frontend/src/components/ModeratorModal.jsx` | Waits for `!authLoading`, calls `getValidAccessToken()`, removes silent `.catch()` on `fetchAdminHazardsV2()`, and shows distinct `401` (session expired) vs. `403` (access denied) messages. Never auto-calls admin endpoints for guests or normal users. |
| `frontend/src/components/AuthModal.jsx` | Displays `authNotice` banner with Dismiss button, calls `getValidAccessToken()` before `/me/*` requests, and surfaces clear `401` / `403` errors instead of swallowing them. |
| `backend/tests/test_jwks_auth.py` | Added `test_jwks_key_rotation_refresh_and_rbac_status_codes` covering key rotation refresh, guest `401`, expired `401 TOKEN_EXPIRED`, user `403`, and admin `200`. |

---

## 3. Security Confirmations
- **Zero credentials printed or hardcoded.**
- **Authentication was never bypassed or weakened** to hide `401` responses.
- **Compromised legacy `HS256` secret is NOT trusted** (`ALLOW_LEGACY_HS256_JWT=false`).
- **Break-glass key remains disabled** (`ENABLE_BREAK_GLASS_KEY=false`).
- **Working Supabase PostgreSQL configuration was NOT modified** and SQLite was NOT used at runtime.
- **RBAC and RLS policies remain intact.**

---

## 4. Remaining Limitations & User Actions
1. **Browser `localStorage` cleanup (one-time if testing an old session):** Sign out once or reload `http://localhost:5173` — the updated `AuthContext` will now auto-detect and clear any retired `HS256` session cleanly.
2. **Interactive live login/logout with a real registered account:** Backend JWT/JWKS/RBAC matrix is verified cryptographically via real EC P-256 / RSA 2048 keys in `pytest`; please perform one manual sign-in → view account → sign-out smoke test in your browser.
3. **Local env hygiene (unchanged from prior audit):** Remove deprecated `SUPABASE_JWT_SECRET` from root `.env`, migrate `frontend/.env` from `VITE_SUPABASE_ANON_KEY` to `VITE_SUPABASE_PUBLISHABLE_KEY`, and delete untracked `.env.txt` from the repo root.
