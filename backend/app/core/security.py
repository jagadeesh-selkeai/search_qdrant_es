from __future__ import annotations

import hmac
import hashlib
from typing import Optional

from fastapi import Header, HTTPException, Request, status

from app.core.config import Settings


def require_apis_api_key(request_api_key: Optional[str], settings: Settings) -> None:
    """
    Enforce X-API-Key header only when APIS_API_KEY is set.
    """
    if not settings.APIS_API_KEY:
        return
    if not request_api_key or request_api_key != settings.APIS_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized (invalid or missing X-API-Key).",
        )


def slack_signature_valid(
    request: Request,
    signing_secret: str,
) -> bool:
    """
    Validate Slack request signature (for slash command endpoints).
    """
    timestamp = request.headers.get("X-Slack-Request-Timestamp")
    signature = request.headers.get("X-Slack-Signature")
    if not timestamp or not signature:
        return False

    try:
        timestamp_int = int(timestamp)
    except ValueError:
        return False

    # Prevent replay attacks (Slack allows ~5 minutes)
    import time

    if abs(time.time() - timestamp_int) > 60 * 5:
        return False

    body = request._body.decode("utf-8") if hasattr(request, "_body") and request._body else ""
    # If _body isn't set, caller should ensure request body is read first.
    base_string = f"v0:{timestamp}:{body}"

    computed = "v0=" + hmac.new(
        signing_secret.encode("utf-8"),
        base_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(computed, signature)

