"""Pure security and lifecycle rules for LINE binding secrets."""

import base64
import enum
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

LINK_ATTEMPT_TTL = timedelta(minutes=10)
_RETRY_KEY_NAMESPACE = uuid.UUID("271c17b9-84f1-4a7e-8b51-2c9bd0ea8ed4")


class LineLinkAttemptKind(str, enum.Enum):
    GROUP_BINDING = "GROUP_BINDING"
    MEMBER_LINK = "MEMBER_LINK"


class LineBindingRuleError(ValueError):
    """A stable, non-secret binding-rule failure."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class IssuedOpaqueSecret:
    raw_token: str
    token_hash: str
    expires_at: datetime


def digest_opaque_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_link_secret(now: datetime) -> IssuedOpaqueSecret:
    raw_token = secrets.token_urlsafe(24)
    return IssuedOpaqueSecret(
        raw_token=raw_token,
        token_hash=digest_opaque_token(raw_token),
        expires_at=now + LINK_ATTEMPT_TTL,
    )


def issue_nonce(now: datetime) -> IssuedOpaqueSecret:
    return issue_link_secret(now)


def validate_link_secret(
    *,
    raw_token: str,
    stored_token_hash: str,
    actual_kind: LineLinkAttemptKind,
    expected_kind: LineLinkAttemptKind,
    expires_at: datetime,
    used_at: datetime | None,
    now: datetime,
) -> None:
    if not hmac.compare_digest(digest_opaque_token(raw_token), stored_token_hash):
        raise LineBindingRuleError("invalid_token")
    if used_at is not None:
        raise LineBindingRuleError("already_used")
    if now >= expires_at:
        raise LineBindingRuleError("expired")
    if actual_kind is not expected_kind:
        raise LineBindingRuleError("wrong_kind")


def derive_candidate_token(channel_secret: str, webhook_event_id: str) -> str:
    digest = hmac.new(
        channel_secret.encode("utf-8"),
        f"candidate:{webhook_event_id}".encode(),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def retry_key_for_event(webhook_event_id: str, purpose: str) -> uuid.UUID:
    return uuid.uuid5(_RETRY_KEY_NAMESPACE, f"{purpose}:{webhook_event_id}")
