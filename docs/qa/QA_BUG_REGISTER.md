# SafeRoute AI v2.0 — QA Bug Register

| Bug ID | Severity | Area | Status | Reference |
| --- | --- | --- | --- | --- |
| `BUG-JWKS-001` | High (CI Blocker) | Backend Auth / JWKS Key Rotation | **Fixed locally (awaiting push & CI re-run)** | PR #1, Actions Run `52354598849` |

---

## `BUG-JWKS-001` — First Forced JWKS Refresh Blocked Under Low Monotonic Uptime

- **Environment:** GitHub Actions, Linux, Python `3.12.16` (base commit `93add50`)
- **Failing Test:** `backend/tests/test_jwks_auth.py::test_jwks_key_rotation_refresh_and_rbac_status_codes` (line `279`: expected HTTP `200`, got HTTP `401`)
- **CI Count Before Fix:** `96 collected, 95 passed, 1 failed, 1 warning`

### Root Cause
In `backend/app/auth.py`:
```python
now_mono = time.monotonic()
last_ref = _JWKS_LAST_FORCED_REFRESH.get(jwks_url, 0.0)
if jwks_url and hasattr(jwks, "get_jwk_set") and (now_mono - last_ref) >= _JWKS_REFRESH_COOLDOWN_SEC:
```
Because `_JWKS_REFRESH_COOLDOWN_SEC = 60.0`, on a freshly booted Linux container (or fast CI runner) where `time.monotonic() < 60.0`, `now_mono - 0.0 < 60.0` evaluated to `True`, silently blocking the **very first** forced JWKS refresh on an unrecognized `kid` and returning HTTP `401 UNKNOWN_KEY_ID`.

### Local Reproduction
Patching `time.monotonic` to `12.5` reproduced the exact failure locally:
- `FAILED tests/test_jwks_auth.py::test_jwks_key_rotation_refresh_and_rbac_status_codes` at line `279` (`assert 401 == 200`, exit code `1`).

### Fix Applied
Changed `_JWKS_LAST_FORCED_REFRESH.get(jwks_url, 0.0)` to `_JWKS_LAST_FORCED_REFRESH.get(jwks_url)` with:
```python
cooldown_elapsed = last_ref is None or (now_mono - last_ref) >= _JWKS_REFRESH_COOLDOWN_SEC
```
- A never-refreshed JWKS URL refreshes once immediately regardless of process/OS monotonic uptime.
- All subsequent forced refreshes keep the full `60.0 s` cooldown (DoS amplification protection preserved).
- All JWT signature, issuer, audience, expiration, `kid`, and algorithm (`ES256`/`RS256` pinning; `HS256` kill-switch) checks remain strictly enforced.

### Regression Coverage Added
Added `test_jwks_refresh_low_monotonic_clock_cooldown_and_algs` in `backend/tests/test_jwks_auth.py` covering:
1. Valid `ES256` token under low monotonic clock (`12.5 s`).
2. First rotation refresh succeeds immediately at `t = 12.5 s` (`200 OK`, `refreshed == 1`).
3. Unknown key inside cooldown window (`t = 42.5 s`) is blocked without refreshing (`401 UNKNOWN_KEY_ID`, `refreshed == 1`).
4. Valid `RS256` rotation after cooldown (`t = 72.5 s`) refreshes once and succeeds (`200 OK`, `refreshed == 2`).
5. Permanently unknown signing key even after cooldown (`t = 200.0 s`) remains rejected (`401 UNKNOWN_KEY_ID`).

### Verification Results (`backend/.venv312`, Python `3.12.10`)
- `pytest tests/test_jwks_auth.py -v --tb=short`: **`7 passed, 1 warning in 5.34s`**
- `pytest -v --tb=short`: **`97 passed, 1 warning in 35.49s`** (only upstream `StarletteDeprecationWarning` for `httpx`)
- `python -m tests.benchmark_od`: **`36` pairs (`valid=36, errors=0`), `15` lower-risk recommended (`41.7%`), `21` no eligible alt, `-28.2%` median exposure change (synthetic demo), `2.05 ms / 3.59 ms` p50/p95**
- Frontend `npm run build`: **`✓ built in 3.51s`** (`1673 modules transformed`)

### Remaining Action
- Push the local commit on `feature/v2-evidence-aware-routing` (pending user approval) and confirm GitHub Actions PR #1 passes on Linux Python `3.12.16`.
