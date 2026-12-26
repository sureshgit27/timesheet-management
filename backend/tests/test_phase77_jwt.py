"""JWT regression tests after the Phase 7.7 dependency migration."""
import time

import jwt
import pytest
from jwt.exceptions import InvalidTokenError

from app.core.config import settings
from app.core.security import create_token, decode_token


def signed(claims, key=None):
    return jwt.encode(
        claims,
        key or settings.JWT_SECRET_KEY.get_secret_value(),
        algorithm=settings.JWT_ALGORITHM,
    )


def access_claims():
    token, _ = create_token(1, "access")
    return decode_token(token, "access")


def test_access_and_refresh_roundtrip():
    assert access_claims()["sub"] == "1"
    raw, _ = create_token(1, "refresh", family_id="family", csrf_token="csrf")
    claims = decode_token(raw, "refresh")
    assert claims["family_id"] == "family"
    assert claims["csrf"] == "csrf"
    with pytest.raises(InvalidTokenError):
        decode_token(raw, "access")


@pytest.mark.parametrize("claim", ["exp", "iat", "sub", "jti", "iss", "aud"])
def test_required_claims_cannot_be_omitted(claim):
    claims = access_claims()
    del claims[claim]
    with pytest.raises(InvalidTokenError):
        decode_token(signed(claims), "access")


@pytest.mark.parametrize("claim,value", [
    ("iss", "wrong-issuer"), ("aud", "wrong-audience"),
    ("sub", "0"), ("sub", 123), ("iat", []), ("exp", {}),
    ("exp", "1234567890"), ("ver", True),
])
def test_invalid_claims_rejected(claim, value):
    claims = access_claims()
    claims[claim] = value
    with pytest.raises(InvalidTokenError):
        decode_token(signed(claims), "access")


def test_expired_and_wrong_signature_rejected():
    claims = access_claims()
    with pytest.raises(InvalidTokenError):
        decode_token(signed({**claims, "exp": int(time.time()) - 10}), "access")
    with pytest.raises(InvalidTokenError):
        decode_token(signed(claims, "wrong-test-signing-key-" * 4), "access")


def test_unsigned_tokens_rejected():
    raw = jwt.encode(access_claims(), "", algorithm="none")
    with pytest.raises(InvalidTokenError):
        decode_token(raw, "access")
