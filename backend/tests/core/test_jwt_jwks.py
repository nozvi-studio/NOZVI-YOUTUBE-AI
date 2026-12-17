from datetime import datetime, timedelta, timezone
import logging
from types import SimpleNamespace
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from backend.app.core import config as config_module
from backend.app.core.security import decode_supabase_jwt

SUPABASE_BASE_URL = "https://edfxiwyuowdtlbfjdkij.supabase.co"
ISSUER = f"{SUPABASE_BASE_URL}/auth/v1"


def _make_claims(
    *,
    sub: str = "550e8400-e29b-41d4-a716-446655440000",
    email: str = "member@nozvi.studio",
    aud: str = "authenticated",
    iss: str = ISSUER,
    iat_delta_seconds: int = 0,
    exp_delta_seconds: int = 3600,
) -> dict:
    now = datetime.now(timezone.utc)
    return {
        "sub": sub,
        "email": email,
        "role": "authenticated",
        "aud": aud,
        "iss": iss,
        "iat": int((now + timedelta(seconds=iat_delta_seconds)).timestamp()),
        "exp": int((now + timedelta(seconds=exp_delta_seconds)).timestamp()),
    }


def _patch_jwks_public_key(monkeypatch: pytest.MonkeyPatch, public_key) -> None:
    monkeypatch.setenv("SUPABASE_URL", SUPABASE_BASE_URL)
    monkeypatch.setattr("backend.app.core.config.settings.SUPABASE_URL", SUPABASE_BASE_URL)

    class _FakePyJWKClient:
        def __init__(self, uri: str, *args, **kwargs) -> None:
            self.uri = uri

        def get_signing_key_from_jwt(self, token: str):
            return SimpleNamespace(key=public_key)

    monkeypatch.setattr(jwt, "PyJWKClient", _FakePyJWKClient)


def test_verify_es256_jwt_via_jwks_client_success(monkeypatch: pytest.MonkeyPatch):
    private_key = ec.generate_private_key(ec.SECP256R1())
    _patch_jwks_public_key(monkeypatch, private_key.public_key())

    token = jwt.encode(
        _make_claims(),
        private_key,
        algorithm="ES256",
        headers={"kid": "test-es256-kid"},
    )
    payload = decode_supabase_jwt(token)
    assert payload["sub"] == "550e8400-e29b-41d4-a716-446655440000"
    assert payload["email"] == "member@nozvi.studio"


def test_verify_rs256_jwt_via_jwks_client_success(monkeypatch: pytest.MonkeyPatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    _patch_jwks_public_key(monkeypatch, private_key.public_key())

    token = jwt.encode(
        _make_claims(),
        private_key,
        algorithm="RS256",
        headers={"kid": "test-rs256-kid"},
    )
    payload = decode_supabase_jwt(token)
    assert payload["aud"] == "authenticated"


def test_verify_hs256_legacy_fallback_when_secret_configured(
    monkeypatch: pytest.MonkeyPatch,
):
    secret = "super-strong-legacy-hs256-secret-value-at-least-32-chars"
    monkeypatch.setenv("SUPABASE_URL", SUPABASE_BASE_URL)
    monkeypatch.setenv("SUPABASE_JWT_SECRET", secret)
    monkeypatch.setattr("backend.app.core.config.settings.SUPABASE_URL", SUPABASE_BASE_URL)
    monkeypatch.setattr("backend.app.core.config.settings.SUPABASE_JWT_SECRET", secret)

    token = jwt.encode(_make_claims(), secret, algorithm="HS256")
    payload = decode_supabase_jwt(token)
    assert payload["iss"] == ISSUER


def test_reject_mock_jwt_token_backdoor(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SUPABASE_URL", SUPABASE_BASE_URL)
    with pytest.raises(ValueError):
        decode_supabase_jwt("mock-jwt-token-12345")


def test_reject_wrong_issuer_claim(monkeypatch: pytest.MonkeyPatch):
    private_key = ec.generate_private_key(ec.SECP256R1())
    _patch_jwks_public_key(monkeypatch, private_key.public_key())

    token = jwt.encode(
        _make_claims(iss="https://evil.example.com/auth/v1"),
        private_key,
        algorithm="ES256",
        headers={"kid": "test-es256-kid"},
    )
    with pytest.raises(ValueError):
        decode_supabase_jwt(token)


def test_reject_wrong_audience_claim(monkeypatch: pytest.MonkeyPatch):
    private_key = ec.generate_private_key(ec.SECP256R1())
    _patch_jwks_public_key(monkeypatch, private_key.public_key())

    token = jwt.encode(
        _make_claims(aud="anon"),
        private_key,
        algorithm="ES256",
        headers={"kid": "test-es256-kid"},
    )
    with pytest.raises(ValueError):
        decode_supabase_jwt(token)


def test_reject_expired_token(monkeypatch: pytest.MonkeyPatch):
    private_key = ec.generate_private_key(ec.SECP256R1())
    _patch_jwks_public_key(monkeypatch, private_key.public_key())

    token = jwt.encode(
        _make_claims(exp_delta_seconds=-120),
        private_key,
        algorithm="ES256",
        headers={"kid": "test-es256-kid"},
    )
    with pytest.raises(ValueError):
        decode_supabase_jwt(token)


def test_reject_alg_none_and_algorithm_confusion(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SUPABASE_URL", SUPABASE_BASE_URL)
    monkeypatch.setenv("SUPABASE_JWT_SECRET", "")
    monkeypatch.setattr("backend.app.core.config.settings.SUPABASE_URL", SUPABASE_BASE_URL)
    monkeypatch.setattr("backend.app.core.config.settings.SUPABASE_JWT_SECRET", "")

    alg_none_token = jwt.encode(_make_claims(), key=None, algorithm="none")
    with pytest.raises(ValueError):
        decode_supabase_jwt(alg_none_token)

    hs256_token = jwt.encode(_make_claims(), "public-key-pem-confusion", algorithm="HS256")
    with pytest.raises(ValueError):
        decode_supabase_jwt(hs256_token)


def test_jwt_leeway_accepts_minor_clock_skew_for_es256_rs256_hs256(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr("backend.app.core.config.settings.JWT_LEEWAY_SECONDS", 30)

    es_private = ec.generate_private_key(ec.SECP256R1())
    _patch_jwks_public_key(monkeypatch, es_private.public_key())
    es_token = jwt.encode(
        _make_claims(iat_delta_seconds=5),
        es_private,
        algorithm="ES256",
        headers={"kid": "skew-es256-kid"},
    )
    assert decode_supabase_jwt(es_token)["sub"] == "550e8400-e29b-41d4-a716-446655440000"

    rsa_private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    _patch_jwks_public_key(monkeypatch, rsa_private.public_key())
    rsa_token = jwt.encode(
        _make_claims(iat_delta_seconds=5),
        rsa_private,
        algorithm="RS256",
        headers={"kid": "skew-rs256-kid"},
    )
    assert decode_supabase_jwt(rsa_token)["aud"] == "authenticated"

    secret = "super-strong-legacy-hs256-secret-value-at-least-32-chars"
    monkeypatch.setattr("backend.app.core.config.settings.SUPABASE_URL", SUPABASE_BASE_URL)
    monkeypatch.setattr("backend.app.core.config.settings.SUPABASE_JWT_SECRET", secret)
    hs_token = jwt.encode(_make_claims(iat_delta_seconds=5), secret, algorithm="HS256")
    assert decode_supabase_jwt(hs_token)["iss"] == ISSUER


def test_jwt_leeway_rejects_excessive_future_iat_and_expired_beyond_leeway(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr("backend.app.core.config.settings.JWT_LEEWAY_SECONDS", 30)

    private_key = ec.generate_private_key(ec.SECP256R1())
    _patch_jwks_public_key(monkeypatch, private_key.public_key())

    future_iat_token = jwt.encode(
        _make_claims(iat_delta_seconds=45),
        private_key,
        algorithm="ES256",
        headers={"kid": "future-iat-kid"},
    )
    with pytest.raises(ValueError):
        decode_supabase_jwt(future_iat_token)

    expired_beyond_leeway_token = jwt.encode(
        _make_claims(exp_delta_seconds=-45),
        private_key,
        algorithm="ES256",
        headers={"kid": "expired-kid"},
    )
    with pytest.raises(ValueError):
        decode_supabase_jwt(expired_beyond_leeway_token)

    secret = "super-strong-legacy-hs256-secret-value-at-least-32-chars"
    monkeypatch.setattr("backend.app.core.config.settings.SUPABASE_JWT_SECRET", secret)
    future_hs_token = jwt.encode(_make_claims(iat_delta_seconds=45), secret, algorithm="HS256")
    with pytest.raises(ValueError):
        decode_supabase_jwt(future_hs_token)


def test_jwt_verification_failure_logs_structured_warning_without_sensitive_data(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    secret = "super-secret-hs256-never-log-this-value-123456"
    monkeypatch.setattr("backend.app.core.config.settings.SUPABASE_URL", SUPABASE_BASE_URL)
    monkeypatch.setattr("backend.app.core.config.settings.SUPABASE_JWT_SECRET", secret)
    monkeypatch.setattr("backend.app.core.config.settings.JWT_LEEWAY_SECONDS", 30)

    private_key = ec.generate_private_key(ec.SECP256R1())
    _patch_jwks_public_key(monkeypatch, private_key.public_key())

    immature_token = jwt.encode(
        _make_claims(email="pii-user@nozvi.studio", iat_delta_seconds=45),
        private_key,
        algorithm="ES256",
        headers={"kid": "kid-with\r\ninjection"},
    )
    hs_expired_token = jwt.encode(
        _make_claims(email="pii-hs@nozvi.studio", exp_delta_seconds=-120),
        secret,
        algorithm="HS256",
        headers={"kid": "hs-kid-01"},
    )

    with caplog.at_level(logging.WARNING, logger="backend.app.core.security"):
        with pytest.raises(ValueError):
            decode_supabase_jwt(immature_token)
        with pytest.raises(ValueError):
            decode_supabase_jwt(hs_expired_token)

    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) >= 2
    assert any("ImmatureSignatureError" in msg and "alg=ES256" in msg and "leeway_seconds=30" in msg for msg in messages)
    assert any("ExpiredSignatureError" in msg and "alg=HS256" in msg and "kid=hs-kid-01" in msg for msg in messages)

    joined = "\n".join(messages)
    assert immature_token not in joined
    assert hs_expired_token not in joined
    assert secret not in joined
    assert "pii-user@nozvi.studio" not in joined
    assert "pii-hs@nozvi.studio" not in joined
    assert "\r" not in joined
    assert "kid=kid-with injection" in joined


def test_settings_jwt_leeway_seconds_bounds_validation(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("JWT_LEEWAY_SECONDS", raising=False)
    assert config_module.Settings().JWT_LEEWAY_SECONDS == 30

    monkeypatch.setenv("JWT_LEEWAY_SECONDS", "0")
    cfg_zero = config_module.Settings()
    assert cfg_zero.JWT_LEEWAY_SECONDS == 0
    cfg_zero.validate_runtime_settings()

    monkeypatch.setenv("JWT_LEEWAY_SECONDS", "60")
    cfg_max = config_module.Settings()
    assert cfg_max.JWT_LEEWAY_SECONDS == 60
    cfg_max.validate_runtime_settings()

    for bad_value in ("-1", "61", "not-a-number"):
        monkeypatch.setenv("JWT_LEEWAY_SECONDS", bad_value)
        with pytest.raises(ValueError, match="JWT_LEEWAY_SECONDS"):
            config_module.Settings()

    monkeypatch.delenv("JWT_LEEWAY_SECONDS", raising=False)
    mutated = config_module.Settings()
    mutated.JWT_LEEWAY_SECONDS = 90
    with pytest.raises(ValueError, match="JWT_LEEWAY_SECONDS"):
        mutated.validate_runtime_settings()

    mutated.JWT_LEEWAY_SECONDS = True  # type: ignore[assignment]
    with pytest.raises(ValueError, match="JWT_LEEWAY_SECONDS"):
        mutated.validate_runtime_settings()
