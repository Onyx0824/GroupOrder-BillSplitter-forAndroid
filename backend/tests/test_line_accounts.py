"""Application tests for LINE group binding and Account Linking."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.line_accounts import (
    build_account_link_redirect,
    complete_member_link,
    consume_group_binding_code,
    prepare_member_link_push,
    start_group_binding,
    start_member_link,
    unlink_group,
    unlink_member,
)
from app.models.core import Group, GroupMember, User
from app.models.line import LineLinkAttempt, LineMemberLink
from app.services.line_binding_service import (
    LINK_ATTEMPT_TTL,
    LineBindingRuleError,
    LineLinkAttemptKind,
    digest_opaque_token,
)
from tests.factories import make_group, make_group_member

NOW = datetime(2026, 10, 11, 4, 0, tzinfo=UTC)


def _user(db: Session, email: str = "leader@example.com") -> User:
    user = User(email=email, password_hash="not-used")
    db.add(user)
    db.flush()
    return user


def _member_attempt(
    db: Session,
    group: Group,
    member: GroupMember,
    *,
    line_user_id: str = "U-line-1",
    link_token: str = "line-link-token",
) -> tuple[str, str]:
    issued = start_member_link(db, group, member, NOW)
    pushed = prepare_member_link_push(db, issued.code, line_user_id, link_token, NOW)
    redirect = build_account_link_redirect(db, pushed.attempt_token, NOW)
    nonce = parse_qs(urlparse(redirect).query)["nonce"][0]
    return issued.code, nonce


def test_start_group_binding_persists_only_the_code_hash(
    db_session: Session,
) -> None:
    user = _user(db_session)
    group = make_group(db_session)

    issued = start_group_binding(db_session, group, user, NOW)

    attempt = db_session.scalars(select(LineLinkAttempt)).one()
    assert attempt.kind is LineLinkAttemptKind.GROUP_BINDING
    assert attempt.token_hash == digest_opaque_token(issued.code)
    assert issued.code not in repr(attempt.__dict__)
    assert issued.expires_at == NOW + LINK_ATTEMPT_TTL
    assert attempt.group_id == group.id
    assert attempt.created_by_user_id == user.id


def test_group_binding_expires_at_the_exact_boundary(db_session: Session) -> None:
    user = _user(db_session)
    group = make_group(db_session)
    issued = start_group_binding(db_session, group, user, NOW)

    with pytest.raises(LineBindingRuleError, match="expired"):
        consume_group_binding_code(
            db_session, issued.code, "C-line-group", issued.expires_at
        )


def test_group_binding_code_is_one_time(db_session: Session) -> None:
    user = _user(db_session)
    group = make_group(db_session)
    issued = start_group_binding(db_session, group, user, NOW)
    consume_group_binding_code(db_session, issued.code, "C-line-group", NOW)

    with pytest.raises(LineBindingRuleError, match="already_used"):
        consume_group_binding_code(db_session, issued.code, "C-line-group", NOW)


def test_group_binding_rejects_member_link_kind(db_session: Session) -> None:
    group = make_group(db_session)
    member = make_group_member(db_session, group)
    issued = start_member_link(db_session, group, member, NOW)

    with pytest.raises(LineBindingRuleError, match="wrong_kind"):
        consume_group_binding_code(db_session, issued.code, "C-line-group", NOW)


def test_start_and_consume_reject_a_settled_group(db_session: Session) -> None:
    user = _user(db_session)
    group = make_group(db_session)
    issued = start_group_binding(db_session, group, user, NOW)
    group.settled_at = NOW
    db_session.flush()

    with pytest.raises(LineBindingRuleError, match="group_settled"):
        start_group_binding(db_session, group, user, NOW)
    with pytest.raises(LineBindingRuleError, match="group_settled"):
        consume_group_binding_code(db_session, issued.code, "C-line-group", NOW)


def test_active_group_binding_conflicts_are_rejected(db_session: Session) -> None:
    first_user = _user(db_session, "first@example.com")
    second_user = _user(db_session, "second@example.com")
    first_group = make_group(db_session, name="第一團")
    second_group = make_group(db_session, name="第二團")
    first = start_group_binding(db_session, first_group, first_user, NOW)
    consume_group_binding_code(db_session, first.code, "C-first", NOW)

    same_group = start_group_binding(db_session, first_group, first_user, NOW)
    with pytest.raises(LineBindingRuleError, match="group_already_bound"):
        consume_group_binding_code(db_session, same_group.code, "C-second", NOW)

    same_line_group = start_group_binding(db_session, second_group, second_user, NOW)
    with pytest.raises(LineBindingRuleError, match="line_group_already_bound"):
        consume_group_binding_code(db_session, same_line_group.code, "C-first", NOW)


def test_prepare_member_link_rejects_a_different_line_user(
    db_session: Session,
) -> None:
    group = make_group(db_session)
    member = make_group_member(db_session, group)
    issued = start_member_link(db_session, group, member, NOW)
    prepare_member_link_push(db_session, issued.code, "U-first", "token-1", NOW)

    with pytest.raises(LineBindingRuleError, match="line_user_mismatch"):
        prepare_member_link_push(db_session, issued.code, "U-second", "token-2", NOW)


def test_redirect_uses_server_side_link_token_and_stores_only_nonce_hash(
    db_session: Session,
) -> None:
    group = make_group(db_session)
    member = make_group_member(db_session, group)
    issued = start_member_link(db_session, group, member, NOW)
    prepared = prepare_member_link_push(
        db_session, issued.code, "U-line-1", "correct-link-token", NOW
    )

    redirect = build_account_link_redirect(db_session, prepared.attempt_token, NOW)
    query = parse_qs(urlparse(redirect).query)
    nonce = query["nonce"][0]
    attempt = db_session.scalars(select(LineLinkAttempt)).one()
    assert query["linkToken"] == ["correct-link-token"]
    assert attempt.nonce_hash == digest_opaque_token(nonce)
    assert nonce not in repr(attempt.__dict__)


def test_account_link_redirect_rejects_group_binding_kind(
    db_session: Session,
) -> None:
    user = _user(db_session)
    group = make_group(db_session)
    issued = start_group_binding(db_session, group, user, NOW)

    with pytest.raises(LineBindingRuleError, match="wrong_kind"):
        build_account_link_redirect(db_session, issued.code, NOW)


def test_failed_account_link_consumes_attempt_without_creating_link(
    db_session: Session,
) -> None:
    group = make_group(db_session)
    member = make_group_member(db_session, group)
    _, nonce = _member_attempt(db_session, group, member)

    linked = complete_member_link(db_session, nonce, "U-line-1", "failed", NOW)

    attempt = db_session.scalars(select(LineLinkAttempt)).one()
    assert linked is None
    assert (
        db_session.scalar(
            select(LineMemberLink).where(LineMemberLink.group_member_id == member.id)
        )
        is None
    )
    assert attempt.used_at == NOW
    assert attempt.result == "failed"
    assert attempt.line_link_token is None


def test_account_link_nonce_cannot_be_replayed(db_session: Session) -> None:
    group = make_group(db_session)
    member = make_group_member(db_session, group)
    _, nonce = _member_attempt(db_session, group, member)
    complete_member_link(db_session, nonce, "U-line-1", "ok", NOW)

    with pytest.raises(LineBindingRuleError, match="already_used"):
        complete_member_link(db_session, nonce, "U-line-1", "ok", NOW)


def test_member_group_mismatch_is_rejected(db_session: Session) -> None:
    group = make_group(db_session, name="正確團")
    other_group = make_group(db_session, name="其他團")
    member = make_group_member(db_session, other_group)

    with pytest.raises(LineBindingRuleError, match="member_group_mismatch"):
        start_member_link(db_session, group, member, NOW)


def test_member_link_rejects_a_different_expected_line_user(
    db_session: Session,
) -> None:
    group = make_group(db_session)
    member = make_group_member(db_session, group)
    _, nonce = _member_attempt(db_session, group, member, line_user_id="U-first")

    with pytest.raises(LineBindingRuleError, match="line_user_mismatch"):
        complete_member_link(db_session, nonce, "U-second", "ok", NOW)


def test_member_link_rejects_duplicate_member(db_session: Session) -> None:
    group = make_group(db_session)
    member = make_group_member(db_session, group)
    _, first_nonce = _member_attempt(
        db_session, group, member, line_user_id="U-first", link_token="token-1"
    )
    complete_member_link(db_session, first_nonce, "U-first", "ok", NOW)
    second = start_member_link(db_session, group, member, NOW + timedelta(seconds=1))
    prepared = prepare_member_link_push(
        db_session, second.code, "U-second", "token-2", NOW
    )
    redirect = build_account_link_redirect(db_session, prepared.attempt_token, NOW)
    second_nonce = parse_qs(urlparse(redirect).query)["nonce"][0]

    with pytest.raises(LineBindingRuleError, match="member_already_linked"):
        complete_member_link(db_session, second_nonce, "U-second", "ok", NOW)


def test_member_link_rejects_duplicate_group_user(db_session: Session) -> None:
    group = make_group(db_session)
    first_member = make_group_member(db_session, group, display_name="甲")
    second_member = make_group_member(db_session, group, display_name="乙")
    _, first_nonce = _member_attempt(db_session, group, first_member)
    complete_member_link(db_session, first_nonce, "U-line-1", "ok", NOW)
    _, second_nonce = _member_attempt(
        db_session, group, second_member, link_token="token-2"
    )

    with pytest.raises(LineBindingRuleError, match="line_user_already_linked"):
        complete_member_link(db_session, second_nonce, "U-line-1", "ok", NOW)


def test_unlink_then_relink_same_group_and_member_identity(
    db_session: Session,
) -> None:
    user = _user(db_session)
    group = make_group(db_session)
    member = make_group_member(db_session, group)
    group_attempt = start_group_binding(db_session, group, user, NOW)
    first_binding = consume_group_binding_code(
        db_session, group_attempt.code, "C-line-group", NOW
    )
    _, nonce = _member_attempt(db_session, group, member)
    first_link = complete_member_link(db_session, nonce, "U-line-1", "ok", NOW)
    assert first_link is not None

    unlink_group(db_session, group, NOW + timedelta(minutes=1))
    unlink_member(db_session, group, member, NOW + timedelta(minutes=1))
    assert first_binding.active is False
    assert first_link.unlinked_at is not None

    new_group_attempt = start_group_binding(
        db_session, group, user, NOW + timedelta(minutes=2)
    )
    rebound = consume_group_binding_code(
        db_session,
        new_group_attempt.code,
        "C-line-group",
        NOW + timedelta(minutes=2),
    )
    _, new_nonce = _member_attempt(db_session, group, member, link_token="token-new")
    relinked = complete_member_link(
        db_session, new_nonce, "U-line-1", "ok", NOW + timedelta(minutes=2)
    )

    assert rebound.id == first_binding.id
    assert rebound.active is True
    assert rebound.unbound_at is None
    assert relinked is not None
    assert relinked.id == first_link.id
    assert relinked.unlinked_at is None
