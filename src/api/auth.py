import hmac

from fastapi import Header, HTTPException


def configured_api_token() -> str | None:
    from src.core.config import get_settings

    token = get_settings().api_access_token
    value = token.get_secret_value().strip() if token else ""
    return value if len(value) >= 32 else None


def token_matches(supplied: str, expected: str) -> bool:
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def require_api_token(authorization: str | None = Header(default=None)) -> None:
    expected = configured_api_token()
    if expected is None:
        raise HTTPException(status_code=503, detail="API access token is not configured")
    scheme, separator, supplied = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not separator or not token_matches(supplied, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing API access token")
