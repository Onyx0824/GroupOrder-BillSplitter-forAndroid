from datetime import UTC, datetime, timedelta

import pytest

from app.services.line_binding_service import (
    LineBindingRuleError,
    LineLinkAttemptKind,
    derive_candidate_token,
    digest_opaque_token,
    issue_link_secret,
    retry_key_for_event,
    validate_link_secret,
)

NOW = datetime(2026, 10, 11, 10, 0, tzinfo=UTC)


def test_issue_link_secret_has_at_least_128_bits_and_only_returns_digest_for_storage() -> (
    None
):
    issued = issue_link_secret(NOW)

    assert len(issued.raw_token.encode("utf-8")) >= 22
    assert len(issued.token_hash) == 64
    assert issued.raw_token not in issued.token_hash
    assert issued.expires_at == NOW + timedelta(minutes=10)


def test_validate_link_secret_accepts_matching_unexpired_unused_kind() -> None:
    issued = issue_link_secret(NOW)

    validate_link_secret(
        raw_token=issued.raw_token,
        stored_token_hash=issued.token_hash,
        actual_kind=LineLinkAttemptKind.MEMBER_LINK,
        expected_kind=LineLinkAttemptKind.MEMBER_LINK,
        expires_at=issued.expires_at,
        used_at=None,
        now=issued.expires_at - timedelta(microseconds=1),
    )


@pytest.mark.parametrize(
    ("overrides", "error_code"),
    [
        ({"raw_token": "wrong"}, "invalid_token"),
        ({"used_at": NOW}, "already_used"),
        ({"now": NOW + timedelta(minutes=10)}, "expired"),
        ({"actual_kind": LineLinkAttemptKind.GROUP_BINDING}, "wrong_kind"),
    ],
)
def test_validate_link_secret_rejects_invalid_attempts(
    overrides: dict[str, object], error_code: str
) -> None:
    issued = issue_link_secret(NOW)
    arguments: dict[str, object] = {
        "raw_token": issued.raw_token,
        "stored_token_hash": issued.token_hash,
        "actual_kind": LineLinkAttemptKind.MEMBER_LINK,
        "expected_kind": LineLinkAttemptKind.MEMBER_LINK,
        "expires_at": issued.expires_at,
        "used_at": None,
        "now": NOW,
    }
    arguments.update(overrides)

    with pytest.raises(LineBindingRuleError) as captured:
        validate_link_secret(**arguments)  # type: ignore[arg-type]

    assert captured.value.code == error_code


def test_digest_opaque_token_is_deterministic_without_storing_raw_value() -> None:
    assert digest_opaque_token("secret") == digest_opaque_token("secret")
    assert digest_opaque_token("secret") != digest_opaque_token("other")
    assert "secret" not in digest_opaque_token("secret")


def test_candidate_token_and_retry_key_are_stable_and_purpose_scoped() -> None:
    token = derive_candidate_token("channel-secret", "event-1")

    assert token == derive_candidate_token("channel-secret", "event-1")
    assert token != derive_candidate_token("channel-secret", "event-2")
    assert token != derive_candidate_token("other-secret", "event-1")
    assert retry_key_for_event("event-1", "candidate") == retry_key_for_event(
        "event-1", "candidate"
    )
    assert retry_key_for_event("event-1", "candidate") != retry_key_for_event(
        "event-1", "result"
    )
