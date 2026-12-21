# Privacy Policy — SafeRoute AI (Plain Language)

*Last updated: 21 December 2026*

SafeRoute AI is a **guest-first decision-support tool**. You do not need an account to compare routes.

## 1. What we do NOT collect
- **No accounts, names, phone numbers, or emails** are required to plan or compare routes.
- **No journey history logging:** Origin and destination coordinates sent to `/api/v1/routes/compare` are processed transiently in memory to compute your route and are **not logged or saved** on our servers by default.
- **No demographic profiling:** Risk estimates never use income, religion, caste, gender, age, or neighborhood demographic proxies.

## 2. Optional location permission (GPS)
- GPS is **never requested automatically**.
- Only if you tap **Use GPS** or **Capture GPS** does your browser ask for permission to fill your pin coordinate. You can decline and type places or place map pins manually.

## 3. Hazard reports & Campus Field Audits [P1]
- If you voluntarily submit a hazard report or field audit, we store the hazard type, road segment/coordinate, optional note, and timestamps (`created_at`, `expires_at`, default 14 days).
- Please **do not include personal names, phone numbers, license plates, or private details** in the optional note field.
- Reports enter moderation review before affecting any published snapshot.

## 4. Offline browser cache
- To support offline fallback, your browser stores only your **most recent route comparison** locally inside IndexedDB along with the saved date/time so cached results are always clearly dated. Clear your browser site data anytime to remove it.

## 5. Third-party services used
- **OpenStreetMap tiles** (`tile.openstreetmap.org`) for map display.
- **Open-Meteo** (`api.open-meteo.com`) for city-scale live weather (only the pilot city center coordinates are sent, never your trip coordinates).
- **Photon / Nominatim** (via our backend proxy) when you type in the place-search box.
- **Google Maps / OpenStreetMap Directions** only when you explicitly click a handoff button.

## 6. Safety disclaimer
SafeRoute AI provides **relative modeled risk estimates only** — never a promise of a safe journey or accident reduction. Always obey traffic laws, do not interact with the app while moving, and call **112** in an emergency.
