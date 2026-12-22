# SafeRoute AI v2.0 — Test & Verification Plan (`V2_TEST_PLAN.md`)

**Objective:** Define objective, verifiable automated and manual tests required before promoting SafeRoute AI v2.0 to production. **Never claim a test passed until executed with captured output.**

---

## 1. Current Test Baseline (Already Verified on Branch `feature/v2-evidence-aware-routing` @ `41a364c`)
- **Backend (`pytest -v`):** **35 / 35 passing** (unit, CARRE scoring, routing edge cases, API contracts, Phase 1–4, hardening TTL/Turnstile, RBAC/isolation, real `ES256`/`RS256` JWKS verification).
- **Frontend build (`npm run build`):** Passes (`dist/` built cleanly).
- **Benchmarks executed:**
  - Demo graph (36 OD pairs): `p50 = 1.24 ms / p95 = 2.17 ms`.
  - Real OSM `drive` graph (`25,185` edges): `693.9 ms` warm comparison.
  - Real OSM `walk` graph (`19,470` edges): `444.9 ms` comparison.
  - Combined `drive` + `walk` `tracemalloc` memory: `109.8 MB` current / `127.4 MB` peak.
- **Not yet automated:** Frontend unit tests (Vitest), E2E tests (Playwright), live Postgres+PostGIS RLS tests, live Upstash Redis tests, `pytest-cov` coverage gate, offline PWA reload test.

---

## 2. Backend Unit & Algorithm Tests (`pytest`)
| Area | Test Cases | Pass Criteria |
| --- | --- | --- |
| **Evidence Decay (`evidence_v2.py`)** | Zero age, 1 half-life, 5 half-lives, expired ceiling, corroboration cap (`<= 0.90`). | Monotonically decreasing $q(t)$; bounded `[0, 1]`; never exceeds cap. |
| **Structural Priors** | `highway`, `junction_degree`, `tunnel` underpass proxy, missing OSM tags. | Priors tagged `structural_prior`, $q \le 0.25$, never trigger `>= 60` recommendation alone. |
| **Exact Pareto / CSP Router** | Non-convex Pareto triangle graph where scalarized $\lambda$ misses feasible route; one-way; parallel edges; closures; disconnected nodes. | Finds exact feasible optimum within detour cap; respects closures and direction; deduplicates paths. |
| **Mode Profiles** | `drive`, `two_wheeler`, `walk` on dedicated vs. shared graphs. | Weights sum to `1.00`; unit time multiplier on dedicated `walk` graph; higher pothole penalty for `two_wheeler`. |
| **Predictive Model Gate** | Synthetic CSV, `< 100` real rows, demographic proxy column, worse-than-baseline Brier. | Refuses promotion; triggers ethics guardrail error on forbidden columns; falls back cleanly to CARRE baseline. |
| **Config & `.env` Loading** | `.env` file present vs. explicit OS env var override. | Reads `.env` when OS var absent; never overwrites container OS env vars (`override=False`). |

---

## 3. Security, Auth & Database Integration Tests
- **Live Supabase PostgreSQL + PostGIS (CI service container + staging):**
  - Run `001_postgis_hazard_reports.sql` and `002_users_and_roles.sql` idempotently **twice** (second run must succeed cleanly).
  - Verify `ST_DWithin` 120 m duplicate check across spatial points.
  - **RLS tests (real Postgres roles `anon` / `authenticated`):**
    - `anon` cannot `SELECT` `user_profiles`, `emergency_contacts`, `saved_locations`, or `moderation_events`.
    - User A cannot `SELECT`/`UPDATE`/`DELETE` User B's `emergency_contacts`, `saved_locations`, or `hazard_reports`.
    - Even an `admin` cannot `SELECT` another user's `emergency_contacts` or `saved_locations`.
    - User A `UPDATE user_profiles SET role = 'admin'` raises exception (`prevent_role_self_escalation`).
  - Test `002_users_and_roles_rollback.sql` on a disposable staging DB copy and confirm clean recovery.
- **JWKS & Break-Glass:**
  - Verify real Supabase project `ES256` token from live login hits `/api/v1/me` (`200`) and `/api/v1/admin/reports` (`403` for `user`, `200` for `admin`).
  - Verify `ENABLE_BREAK_GLASS_KEY=false` disables static `MODERATOR_API_KEY` completely in `production`.
- **Rate Limiter & Turnstile:**
  - Mock + staging test for `UpstashRedisRateLimiter` returning `429` over threshold and graceful memory fallback on Redis outage.
  - Turnstile positive & negative siteverify mock tests + live staging test widget.
- **Secret Hygiene:** Scan Git history and built `frontend/dist/` bundle ensuring zero `service_role`, `DATABASE_URL`, or secret strings appear.

---

## 4. Performance, Memory & Reliability Tests
- **Real OSM `drive` (25k edges) & `walk` (19k edges) 30+ OD benchmark:**
  - Record cold load time, p50 / p95 / p99 latency, and RSS memory (Linux container + Windows).
  - Target: **p95 `<= 3,000 ms`**, RSS **`< 400 MB`** (headroom under Render Free `512 MB`).
- **Pareto fallback guard:** Simulate slow/complex long OD pair triggering timeout fallback cleanly to v1.0 Bidirectional A\*.
- **Weather / Geocoding / JWKS outage tests:** Verify `stale`/`unavailable` graceful degradation without faking clear weather or unsafe defaults.

---

## 5. Frontend Unit Tests (Vitest + React Testing Library)
- `TripForm`: coordinates validation, detour cap range `0–50%`, mode switcher, `limited_evidence` toggle, Turnstile widget state.
- `RouteCard` & Pareto selector: displays `"Risk proxy (not safety %)"`, dashed vs. solid indicator, suppression banner when `< 60`.
- `SourceModal`: amber `unobserved` pill on `0%`, `partial` on `< 80%`, `observed` on `>= 80%`, `Escape` closes.
- `ReportForm`: Quick Hazard vs. Campus Field Audit payloads, `submitted_by` header when signed in, guest submission when signed out.
- `AuthModal` & `ModeratorModal`: role-gated queue display, `reviewer_note` submission, token never stored in `localStorage`.
- `i18n`: verify 100% key parity across `en.json`, `mr.json`, `hi.json` and zero raw key fallbacks.

---

## 6. End-to-End Tests (Playwright — Desktop `1280×800` & Mobile `360×800`)
1. Guest flow: open app → verify OSM tiles & legend → search place → compare routes → inspect reasons & source details → open Google Maps / OSM handoff links.
2. Degraded state: enable `limited_evidence` (or real sparse OSM) → verify amber `< 60` suppression banner and single route card.
3. Offline PWA flow: run against `vite preview` → load route → toggle offline mode → reload → verify service worker shell + dated IndexedDB banner.
4. Auth & RBAC flow (staging): register → login → save emergency contact & location → submit report → verify logout clears session → admin login → review & publish snapshot → verify version ID updates in footer.
5. Accessibility & responsive checks: zero horizontal overflow at `360×800`, `>= 44 px` tap targets, full keyboard focus traversal, `Escape` closes all modals, zero console errors.

---

## 7. Human Launch Gate (Manual — Non-Automatable)
- **Usability Study:** `>= 8` consenting Chhatrapati Sambhajinagar commuters; target **`>= 7/8`** correctly identify fastest route, explain the `+X min vs. −Y% modeled exposure` trade-off, interpret confidence `< 60`, and understand score is **not** a safety guarantee.
- **Screen Reader Pass:** NVDA (Windows) / TalkBack (Android) pass over Plan, Compare, Evidence, Report, Support, and Auth modals.
- **Legal & Privacy Review:** Confirm ODbL, CC BY 4.0, OGDL-India / MOU terms, commercial tile migration plan, and plain-language `PRIVACY_POLICY.md`.
