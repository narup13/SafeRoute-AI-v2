# Production Launch Gate Checklist — SafeRoute AI (PRD §7)

Do not promote SafeRoute AI from **Decision-Support Demo** to **Public Pilot** until every item below is signed off.

## 1. Technical & Security Hardening
- [x] Precomputed spatial index + bidirectional A* routing (benchmarked on 25,185-edge real OSM graph)
- [x] Distributed rate limiting adapter (`UpstashRedisRateLimiter` with memory fallback)
- [x] Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, HSTS in production)
- [x] Fail-closed moderator authentication (`MODERATOR_API_KEY`, constant-time verification)
- [x] Optional Sentry hook (`send_default_pii=False`)
- [x] Plain-language Privacy Policy ([PRIVACY_POLICY.md](PRIVACY_POLICY.md))
- [ ] Configure strict `CORS_ORIGINS` (exact Cloudflare Pages / custom domain, no `*`)
- [ ] Configure uptime monitoring (e.g., UptimeRobot / BetterStack pinging `GET /api/v1/health` every 5 min)
- [ ] Set `ENVIRONMENT=production`, `DATABASE_URL` (Supabase/Neon PostGIS), `UPSTASH_REDIS_*`, `SENTRY_DSN`, and `MODERATOR_API_KEY`
- [ ] Enable HTTPS-only custom domain & bot protection on `POST /api/v1/reports` (if public abuse observed)

## 2. Dataset License & Legal Review Matrix
| Dataset / Service | Source | License | Attribution Required? | Status |
| --- | --- | --- | --- | --- |
| Road Graph | OpenStreetMap (OSMnx) | ODbL 1.0 | Yes (`© OpenStreetMap contributors`) | Verified in UI |
| Basemap Tiles | `tile.openstreetmap.org` | OSM Tile Usage Policy | Yes | Demo/low-traffic only — procure commercial tile host for high traffic |
| Live Weather | Open-Meteo | CC BY 4.0 (non-commercial free tier) | Yes | Active |
| Place Search | Photon / Nominatim | ODbL / Fair-use | Yes | Cached backend proxy |
| Incident Records | MoRTH / `data.gov.in` / local police | OGDL-India / dataset-specific | Yes | Pending lawful acquisition |
| Community Audits | Volunteer submissions | Contributor terms (no PII) | N/A | Moderation queue ready |

## 3. Usability Test Script (≥ 8 Consenting Users, Target ≥ 7/8 Success)
For each consenting participant in Chhatrapati Sambhajinagar:
1. Plan a trip from **Campus Gate** to **CIDCO Bus Stand** (measure time & errors).
2. Identify **which route is faster** and **which has lower estimated risk**.
3. Explain the **+X min vs. −Y% modeled exposure** trade-off in their own words.
4. Interpret the **confidence score** (ensure they do *not* read score `75/100` as "75% safe").
5. Turn on **Simulate limited evidence** (or real sparse OSM route) and explain what happens when confidence `< 60`.
6. Submit a hazard report / field audit while stationary and verify it shows **pending review**.
7. Record completion (Y/N), misinterpretations, and improvement notes.

## 4. Accessibility Audit (360 px Mobile + Desktop)
- [ ] Test layout at `360×800` (no horizontal overflow, tap targets `>= 44 px`)
- [ ] Full keyboard tabbing (`Plan`, `Compare`, `Report`, `Support`, `Moderator`, `Privacy`, modal Escape/close)
- [ ] Screen reader labels (`aria-label`, `role="status"`, `role="alert"`, `role="dialog"`)
- [ ] Never convey safety by color alone (verified: dashed slate vs. solid teal + text labels + amber warning icons)
- [ ] Contrast ratio ≥ 4.5:1 for body text and labels

## 5. Calibrated ML Promotion Gate (PRD FR-09)
- [ ] ≥ 100 **real (non-synthetic)** labeled observations across pilot corridors
- [ ] Spatial holdout AND temporal holdout Brier scores beat baseline `0.35 / 0.25 / 0.20 / 0.20`
- [ ] Geographic quadrant missingness/bias audit reviewed (no demographic proxies)
- [ ] Transparent CARRE baseline remains active fallback
