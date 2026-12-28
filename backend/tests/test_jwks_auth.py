"""Cryptographic tests for modern Supabase asymmetric JWKS verification (ES256 & RS256).

Generates real EC (P-256) and RSA (2048) keypairs locally — never uses fake signatures or
downgrades Supabase signing algorithms.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi.testclient import TestClient
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError

import app.auth as auth_mod
import app.config as cfg
from app.main import app

SUPA_URL = "https://modern-project.supabase.co"
EXPECTED_ISS = f"{SUPA_URL}/auth/v1"
EXPECTED_AUD = "authenticated"


def _make_ec_keypair():
    priv = ec.generate_private_key(ec.SECP256R1())
    return priv, priv.public_key()


def _make_rsa_keypair():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return priv, priv.public_key()


def _sign_asym(priv_key, alg: str, kid: str | None, *, sub="user-ec-1", iss=EXPECTED_ISS, aud=EXPECTED_AUD, exp_offset=3600):
    headers = {"kid": kid} if kid else {}
    payload = {
        "sub": sub,
        "email": f"{sub}@example.com",
        "iss": iss,
        "aud": aud,
        "iat": int(time.time()),
        "exp": int(time.time()) + exp_offset,
        "role": "authenticated",
    }
    return jwt.encode(payload, priv_key, algorithm=alg, headers=headers)


def _configure_jwks_only(monkeypatch, tmp_path, *, environment="development", jwks_url=""):
    auth_mod.clear_jwks_cache()
    s = cfg.Settings(
        sqlite_path=tmp_path / "jwks_test.sqlite",
        database_url="",
        enable_live_weather=False,
        environment=environment,
        supabase_url=SUPA_URL,
        supabase_jwks_url=jwks_url,
        supabase_jwt_issuer="",  # Verify auto-derivation from SUPABASE_URL
        supabase_jwt_audience=EXPECTED_AUD,
        supabase_jwt_secret="",  # JWKS ONLY — legacy HS256 secret intentionally blank!
        moderator_api_key="",
    )
    monkeypatch.setattr(cfg, "settings", s)
    monkeypatch.setattr("app.main.settings", s)


class _FakeJWKSClient:
    def __init__(self, key_map: dict[str, object], error: Exception | None = None):
        self.key_map = key_map
        self.error = error

    def get_signing_key_from_jwt(self, token: str):
        if self.error is not None:
            raise self.error
        hdr = jwt.get_unverified_header(token)
        kid = hdr.get("kid")
        if kid not in self.key_map:
            raise PyJWKClientError(f"Unable to find signing key for kid={kid}")
        return SimpleNamespace(key=self.key_map[kid])


def test_es256_and_rs256_jwks_verification(monkeypatch, tmp_path):
    _configure_jwks_only(monkeypatch, tmp_path)
    ec_priv, ec_pub = _make_ec_keypair()
    ec_wrong_priv, _ = _make_ec_keypair()
    rsa_priv, rsa_pub = _make_rsa_keypair()

    fake_client = _FakeJWKSClient({"ec-key-1": ec_pub, "rsa-key-1": rsa_pub})
    monkeypatch.setattr(auth_mod, "_get_jwks_client", lambda _s: fake_client)

    with TestClient(app) as client:
        # 1. Valid ES256 token (modern Supabase default) -> 200 OK
        tok_es = _sign_asym(ec_priv, "ES256", "ec-key-1", sub="supa-ec-user")
        r_es = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_es}"})
        assert r_es.status_code == 200
        assert r_es.json()["id"] == "supa-ec-user"
        assert r_es.json()["role"] == "user"

        # 2. Valid RS256 token -> 200 OK
        tok_rs = _sign_asym(rsa_priv, "RS256", "rsa-key-1", sub="supa-rsa-user")
        r_rs = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_rs}"})
        assert r_rs.status_code == 200
        assert r_rs.json()["id"] == "supa-rsa-user"

        # 3. Tampered ES256 signature (wrong private key) -> 401 INVALID_TOKEN
        tok_bad_sig = _sign_asym(ec_wrong_priv, "ES256", "ec-key-1")
        r_bad = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_bad_sig}"})
        assert r_bad.status_code == 401
        assert r_bad.json()["error"]["code"] == "INVALID_TOKEN"

        # 4. Expired ES256 token -> 401 TOKEN_EXPIRED
        tok_exp = _sign_asym(ec_priv, "ES256", "ec-key-1", exp_offset=-120)
        r_exp = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_exp}"})
        assert r_exp.status_code == 401
        assert r_exp.json()["error"]["code"] == "TOKEN_EXPIRED"

        # 5. Wrong issuer -> 401 INVALID_ISSUER
        tok_iss = _sign_asym(ec_priv, "ES256", "ec-key-1", iss="https://evil.supabase.co/auth/v1")
        r_iss = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_iss}"})
        assert r_iss.status_code == 401
        assert r_iss.json()["error"]["code"] == "INVALID_ISSUER"

        # 6. Wrong audience -> 401 INVALID_AUDIENCE
        tok_aud = _sign_asym(ec_priv, "ES256", "ec-key-1", aud="wrong-aud")
        r_aud = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_aud}"})
        assert r_aud.status_code == 401
        assert r_aud.json()["error"]["code"] == "INVALID_AUDIENCE"

        # 7. Missing kid header -> 401 MISSING_KEY_ID
        tok_nokid = _sign_asym(ec_priv, "ES256", None)
        r_nokid = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_nokid}"})
        assert r_nokid.status_code == 401
        assert r_nokid.json()["error"]["code"] == "MISSING_KEY_ID"

        # 8. Unknown kid (unrecognized key) -> 401 UNKNOWN_KEY_ID
        tok_unk = _sign_asym(ec_priv, "ES256", "rotated-unknown-kid")
        r_unk = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_unk}"})
        assert r_unk.status_code == 401
        assert r_unk.json()["error"]["code"] == "UNKNOWN_KEY_ID"

        # 9. Algorithm downgrade attack: HS256 sent to asymmetric-only JWKS server -> 401 INVALID_TOKEN_ALG
        tok_hs = jwt.encode(
            {"sub": "attacker", "iss": EXPECTED_ISS, "aud": EXPECTED_AUD, "exp": int(time.time()) + 3600},
            "guessed-secret-value-at-least-32-bytes",
            algorithm="HS256",
        )
        r_hs = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_hs}"})
        assert r_hs.status_code == 401
        assert r_hs.json()["error"]["code"] == "INVALID_TOKEN_ALG"

        # 10. Unsigned alg='none' -> 401 INVALID_TOKEN_ALG
        tok_none = jwt.encode(
            {"sub": "attacker", "iss": EXPECTED_ISS, "aud": EXPECTED_AUD, "exp": int(time.time()) + 3600},
            key="",
            algorithm="none",
        )
        r_none = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_none}"})
        assert r_none.status_code == 401
        assert r_none.json()["error"]["code"] == "INVALID_TOKEN_ALG"


def test_jwks_outage_fails_closed_503(monkeypatch, tmp_path):
    _configure_jwks_only(monkeypatch, tmp_path)
    ec_priv, _ = _make_ec_keypair()
    outage_client = _FakeJWKSClient({}, error=PyJWKClientConnectionError("network down"))
    monkeypatch.setattr(auth_mod, "_get_jwks_client", lambda _s: outage_client)

    with TestClient(app) as client:
        tok = _sign_asym(ec_priv, "ES256", "ec-key-1")
        r = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 503
        assert r.json()["error"]["code"] == "JWKS_UNAVAILABLE"


def test_jwks_blocks_non_https_in_production(monkeypatch, tmp_path):
    _configure_jwks_only(
        monkeypatch,
        tmp_path,
        environment="production",
        jwks_url="http://insecure.supabase.co/auth/v1/.well-known/jwks.json",
    )
    assert auth_mod._get_jwks_client(cfg.settings) is None


def test_leftover_compromised_legacy_secret_rejected_by_default(monkeypatch, tmp_path):
    """Even if SUPABASE_JWT_SECRET is still set, HS256 MUST be rejected unless explicitly enabled."""
    auth_mod.clear_jwks_cache()
    leaked_secret = "compromised-legacy-hs256-secret-value-32bytes"
    s = cfg.Settings(
        sqlite_path=tmp_path / "legacy_kill_test.sqlite",
        database_url="",
        enable_live_weather=False,
        supabase_url=SUPA_URL,
        supabase_jwt_issuer=EXPECTED_ISS,
        supabase_jwt_audience=EXPECTED_AUD,
        supabase_jwt_secret=leaked_secret,
        allow_legacy_hs256_jwt=False,  # secure default
        moderator_api_key="",
    )
    monkeypatch.setattr(cfg, "settings", s)
    monkeypatch.setattr("app.main.settings", s)

    with TestClient(app) as client:
        forged_hs = jwt.encode(
            {
                "sub": "attacker-using-leaked-secret",
                "iss": EXPECTED_ISS,
                "aud": EXPECTED_AUD,
                "iat": int(time.time()),
                "exp": int(time.time()) + 3600,
                "role": "authenticated",
            },
            leaked_secret,
            algorithm="HS256",
        )
        r = client.get("/api/v1/me", headers={"Authorization": f"Bearer {forged_hs}"})
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "INVALID_TOKEN_ALG"


def test_jwk_algorithm_confusion_rejected(monkeypatch, tmp_path):
    """Token header alg must match JWK advertised algorithm_name when present."""
    _configure_jwks_only(monkeypatch, tmp_path)
    ec_priv, ec_pub = _make_ec_keypair()

    class _MismatchedAlgClient:
        def get_signing_key_from_jwt(self, _token: str):
            return SimpleNamespace(key=ec_pub, algorithm_name="RS256")

    monkeypatch.setattr(auth_mod, "_get_jwks_client", lambda _s: _MismatchedAlgClient())
    with TestClient(app) as client:
        tok = _sign_asym(ec_priv, "ES256", "ec-key-1")
        r = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "INVALID_TOKEN_ALG"


def test_jwks_key_rotation_refresh_and_rbac_status_codes(monkeypatch, tmp_path):
    """Covers key rotation refresh (unknown kid), guest 401, user 403, admin 200, expired 401, refresh 200."""
    _configure_jwks_only(monkeypatch, tmp_path)
    old_priv, old_pub = _make_ec_keypair()
    new_priv, new_pub = _make_ec_keypair()

    class _RotatingJWKSClient:
        def __init__(self):
            self.keys = {"old-kid": old_pub}
            self.refreshed = 0

        def get_jwk_set(self, refresh=False):
            if refresh:
                self.refreshed += 1
                self.keys["new-kid"] = new_pub

        def get_signing_key_from_jwt(self, token: str):
            kid = jwt.get_unverified_header(token).get("kid")
            if kid not in self.keys:
                raise PyJWKClientError(f"Unknown kid={kid}")
            return SimpleNamespace(key=self.keys[kid], algorithm_name="ES256")

    rot_client = _RotatingJWKSClient()
    monkeypatch.setattr(auth_mod, "_get_jwks_client", lambda _s: rot_client)

    with TestClient(app) as client:
        # Guest accessing protected endpoints -> 401
        assert client.get("/api/v1/me").status_code == 401
        assert client.get("/api/v1/admin/reports").status_code == 401

        # Expired token -> 401 TOKEN_EXPIRED
        exp_tok = _sign_asym(old_priv, "ES256", "old-kid", sub="usr-rot", exp_offset=-60)
        r_exp = client.get("/api/v1/me", headers={"Authorization": f"Bearer {exp_tok}"})
        assert r_exp.status_code == 401
        assert r_exp.json()["error"]["code"] == "TOKEN_EXPIRED"

        # Rotated key (unknown kid triggers single refresh) -> 200 OK
        fresh_tok = _sign_asym(new_priv, "ES256", "new-kid", sub="usr-rot")
        r_ok = client.get("/api/v1/me", headers={"Authorization": f"Bearer {fresh_tok}"})
        assert r_ok.status_code == 200
        assert rot_client.refreshed == 1

        # Normal user attempting admin access -> 403 FORBIDDEN (NOT 401!)
        r_forb = client.get("/api/v1/admin/reports", headers={"Authorization": f"Bearer {fresh_tok}"})
        assert r_forb.status_code == 403

        # Promote to admin in DB -> 200 OK
        with app.state.db._connect() as conn:
            conn.execute("UPDATE user_profiles SET role='admin' WHERE id=?", ("usr-rot",))
            conn.commit()
        r_adm = client.get("/api/v1/admin/reports", headers={"Authorization": f"Bearer {fresh_tok}"})
        assert r_adm.status_code == 200


def test_jwks_refresh_low_monotonic_clock_cooldown_and_algs(monkeypatch, tmp_path):
    """Regression for CI failure (Linux uptime < cooldown): never-refreshed URL refreshes once immediately."""
    _configure_jwks_only(monkeypatch, tmp_path)
    ec_old_priv, ec_old_pub = _make_ec_keypair()
    ec_new_priv, ec_new_pub = _make_ec_keypair()
    rsa_new_priv, rsa_new_pub = _make_rsa_keypair()

    clock = {"now": 12.5}  # Lower than _JWKS_REFRESH_COOLDOWN_SEC (60.0s), like a fresh Linux CI runner
    monkeypatch.setattr(auth_mod.time, "monotonic", lambda: clock["now"])

    class _ControlledRotatingClient:
        def __init__(self):
            self.keys: dict[str, tuple[object, str]] = {"old-ec": (ec_old_pub, "ES256")}
            self.refreshed = 0

        def get_jwk_set(self, refresh=False):
            if refresh:
                self.refreshed += 1
                if self.refreshed == 1:
                    self.keys["new-ec"] = (ec_new_pub, "ES256")
                elif self.refreshed == 2:
                    self.keys["new-rsa"] = (rsa_new_pub, "RS256")

        def get_signing_key_from_jwt(self, token: str):
            kid = jwt.get_unverified_header(token).get("kid")
            if kid not in self.keys:
                raise PyJWKClientError(f"Unknown kid={kid}")
            key, alg_name = self.keys[kid]
            return SimpleNamespace(key=key, algorithm_name=alg_name)

    rot = _ControlledRotatingClient()
    monkeypatch.setattr(auth_mod, "_get_jwks_client", lambda _s: rot)

    with TestClient(app) as client:
        # 1. Existing ES256 key works under low uptime
        tok_old = _sign_asym(ec_old_priv, "ES256", "old-ec", sub="usr-clock")
        assert client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_old}"}).status_code == 200
        assert rot.refreshed == 0

        # 2. First rotation at t=12.5s (< 60s cooldown) MUST refresh immediately -> 200 OK (ES256)
        tok_new_ec = _sign_asym(ec_new_priv, "ES256", "new-ec", sub="usr-clock")
        r_first = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_new_ec}"})
        assert r_first.status_code == 200
        assert rot.refreshed == 1

        # 3. Unknown key inside cooldown window (t=42.5s, delta=30s < 60s) -> NO refresh, 401 UNKNOWN_KEY_ID
        clock["now"] = 42.5
        tok_new_rsa = _sign_asym(rsa_new_priv, "RS256", "new-rsa", sub="usr-clock")
        r_cool = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_new_rsa}"})
        assert r_cool.status_code == 401
        assert r_cool.json()["error"]["code"] == "UNKNOWN_KEY_ID"
        assert rot.refreshed == 1

        # 4. After cooldown elapses (t=72.5s, delta=60s >= 60s) -> refreshes once more -> 200 OK (RS256)
        clock["now"] = 72.5
        r_after = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_new_rsa}"})
        assert r_after.status_code == 200
        assert rot.refreshed == 2

        # 5. Permanently unknown signing key even after cooldown -> still rejected with 401 UNKNOWN_KEY_ID
        clock["now"] = 200.0
        tok_bogus = _sign_asym(ec_new_priv, "ES256", "never-published-kid", sub="usr-clock")
        r_bogus = client.get("/api/v1/me", headers={"Authorization": f"Bearer {tok_bogus}"})
        assert r_bogus.status_code == 401
        assert r_bogus.json()["error"]["code"] == "UNKNOWN_KEY_ID"
        assert rot.refreshed == 3
