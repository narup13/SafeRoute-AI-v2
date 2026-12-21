# SafeRoute AI — API Reference (`/api/v1`)

Base URL (local): `http://127.0.0.1:8000/api/v1`  
Interactive Swagger UI: `http://127.0.0.1:8000/docs`

All errors return: `{ "error": { "code": "ERROR_CODE", "message": "Human readable message" } }`.

## Public / Guest Endpoints (no login required)
| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` | Service status, graph readiness, node/edge counts, snapshot metadata, `data_mode`. |
| `POST` | `/routes/compare` | Compare fastest vs. lower-estimated-risk routes (`mode`: `drive` \| `two_wheeler` \| `walk`, `detour_cap`: `0.0–0.50`, optional `departure_time`, `scenario`: `default` \| `limited_evidence`). Returns GeoJSON `[lon, lat]`, ETA, exposure, score proxy, confidence, reasons, hotspot, warnings. |
| `GET` | `/data/status` | Snapshot provenance, active factor weights, coverage %, expired counts, limitations. *(Reflects stored snapshot evidence only; live weather is overlaid at compare time.)* |
| `GET` | `/landmarks` | Pilot area landmark presets. |
| `GET` | `/weather/current` | Live Open-Meteo city-scale weather (`90 min` TTL, graceful `stale`/`unavailable` fallback). |
| `GET` | `/geocode?q=...` | Bounded place-search autocomplete (local landmarks → Photon → Nominatim, cached & rate-limited). |
| `GET` | `/facilities` | Mapped hospitals & police stations with timestamps & unverified warning. |
| `POST` | `/reports` | Submit hazard report / Campus Field Audit (`202 pending_review`). Optional `Authorization: Bearer <jwt>` attaches `submitted_by`. Hazard-specific TTLs (`flooding` 12h, `obstruction` 24h, `pothole`/`road_surface`/`poor_lighting` 30d). Optional `cf_turnstile_token`. |
| `GET` | `/reports` | Public summary of pending reports (**free-text notes redacted** for privacy). |

## Authenticated User Endpoints (`Authorization: Bearer <supabase_jwt>`)
| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/me` | Returns authenticated user profile & DB-authoritative `role`. |
| `PATCH` | `/me` | Update `display_name`, `preferred_mode`, or `preferred_lang`. Unknown fields including `role` return `422`. |
| `GET` | `/me/reports` | Returns reports submitted by the signed-in user (including reviewer status & note). |
| `GET` / `POST` / `DELETE` | `/me/contacts` (`/{id}`) | Manage **private, owner-only** emergency contacts. |
| `GET` / `POST` / `DELETE` | `/me/locations` (`/{id}`) | Manage **private, owner-only** saved locations. |

## Moderator / Admin Endpoints (RBAC: `moderator` or `admin`)
| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/admin/reports?status=...` | List full hazard reports (including notes & `duplicate_of`). |
| `POST` | `/admin/reports/{id}/review` | `{ action: "approve" \| "reject" \| "mark_duplicate", reviewer_note?, expires_days? }`. Logs `reviewer_id` in `moderation_events`. |
| `POST` | `/admin/snapshots/publish` | Merges approved unexpired reports into a new versioned snapshot JSON and hot-reloads routing atomically. |

Auth failures return `401` (missing/invalid/expired/wrong-iss/wrong-aud token), `403` (insufficient role), or `503` (auth not configured).
