"""LINE group binding and Messaging API Account Linking workflows."""

import hmac
from dataclasses import dataclass
from datetime import datetime
from typing import NoReturn
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.core import Group, GroupMember, User
from app.models.line import LineGroupBinding, LineLinkAttempt, LineMemberLink
from app.services.line_binding_service import (
    LineBindingRuleError,
    LineLinkAttemptKind,
    digest_opaque_token,
    issue_link_secret,
    issue_nonce,
    validate_link_secret,
)

LINE_ACCOUNT_LINK_URL = "https://access.line.me/dialog/bot/accountLink"


@dataclass(frozen=True)
class IssuedLinkAttempt:
    code: str
    expires_at: datetime


@dataclass(frozen=True)
class IssuedMemberLinkAttempt:
    code: str
    expires_at: datetime


@dataclass(frozen=True)
class MemberLinkPush:
    attempt_token: str
    line_user_id: str
    expires_at: datetime


def _reject(code: str) -> NoReturn:
    raise LineBindingRuleError(code)


def _require_unsettled(group: Group) -> None:
    if group.settled_at is not None:
        _reject("group_settled")


def _attempt_by_token(db: Session, token: str) -> LineLinkAttempt:
    attempt = db.scalar(
        select(LineLinkAttempt)
        .where(LineLinkAttempt.token_hash == digest_opaque_token(token))
        .with_for_update()
    )
    if attempt is None:
        _reject("invalid_token")
    return attempt


def _attempt_by_nonce(db: Session, nonce: str) -> LineLinkAttempt:
    attempt = db.scalar(
        select(LineLinkAttempt)
        .where(LineLinkAttempt.nonce_hash == digest_opaque_token(nonce))
        .with_for_update()
    )
    if attempt is None or attempt.nonce_hash is None:
        _reject("invalid_nonce")
    return attempt


def _validate_attempt(
    attempt: LineLinkAttempt,
    raw_token: str,
    expected_kind: LineLinkAttemptKind,
    now: datetime,
) -> None:
    if now >= attempt.expires_at:
        attempt.line_link_token = None
    validate_link_secret(
        raw_token=raw_token,
        stored_token_hash=attempt.token_hash,
        actual_kind=attempt.kind,
        expected_kind=expected_kind,
        expires_at=attempt.expires_at,
        used_at=attempt.used_at,
        now=now,
    )


def _validate_nonce(
    attempt: LineLinkAttempt,
    nonce: str,
    now: datetime,
) -> None:
    assert attempt.nonce_hash is not None
    if not hmac.compare_digest(digest_opaque_token(nonce), attempt.nonce_hash):
        _reject("invalid_nonce")
    if attempt.used_at is not None:
        _reject("already_used")
    if now >= attempt.expires_at:
        attempt.line_link_token = None
        _reject("expired")
    if attempt.kind is not LineLinkAttemptKind.MEMBER_LINK:
        _reject("wrong_kind")


def _finish_attempt(attempt: LineLinkAttempt, result: str, now: datetime) -> None:
    attempt.used_at = now
    attempt.result = result
    attempt.line_link_token = None


def start_group_binding(
    db: Session,
    group: Group,
    user: User,
    now: datetime,
) -> IssuedLinkAttempt:
    _require_unsettled(group)
    secret = issue_link_secret(now)
    db.add(
        LineLinkAttempt(
            kind=LineLinkAttemptKind.GROUP_BINDING,
            token_hash=secret.token_hash,
            group_id=group.id,
            created_by_user_id=user.id,
            expires_at=secret.expires_at,
        )
    )
    db.flush()
    return IssuedLinkAttempt(code=secret.raw_token, expires_at=secret.expires_at)


def start_member_link(
    db: Session,
    group: Group,
    member: GroupMember,
    now: datetime,
) -> IssuedMemberLinkAttempt:
    _require_unsettled(group)
    if member.group_id != group.id:
        _reject("member_group_mismatch")
    secret = issue_link_secret(now)
    db.add(
        LineLinkAttempt(
            kind=LineLinkAttemptKind.MEMBER_LINK,
            token_hash=secret.token_hash,
            group_id=group.id,
            group_member_id=member.id,
            expires_at=secret.expires_at,
        )
    )
    db.flush()
    return IssuedMemberLinkAttempt(
        code=secret.raw_token,
        expires_at=secret.expires_at,
    )


def consume_group_binding_code(
    db: Session,
    code: str,
    line_group_id: str,
    now: datetime,
) -> LineGroupBinding:
    attempt = _attempt_by_token(db, code)
    _validate_attempt(attempt, code, LineLinkAttemptKind.GROUP_BINDING, now)
    group = db.get(Group, attempt.group_id)
    if group is None:
        _reject("group_missing")
    _require_unsettled(group)

    active_group_binding = db.scalar(
        select(LineGroupBinding)
        .where(
            LineGroupBinding.group_id == group.id,
            LineGroupBinding.active.is_(True),
        )
        .with_for_update()
    )
    if active_group_binding is not None:
        _reject("group_already_bound")
    active_line_binding = db.scalar(
        select(LineGroupBinding)
        .where(
            LineGroupBinding.line_group_id == line_group_id,
            LineGroupBinding.active.is_(True),
        )
        .with_for_update()
    )
    if active_line_binding is not None:
        _reject("line_group_already_bound")

    binding = db.scalar(
        select(LineGroupBinding)
        .where(
            LineGroupBinding.group_id == group.id,
            LineGroupBinding.line_group_id == line_group_id,
        )
        .order_by(LineGroupBinding.id.desc())
        .limit(1)
        .with_for_update()
    )
    if binding is None:
        if attempt.created_by_user_id is None:
            _reject("binding_actor_missing")
        binding = LineGroupBinding(
            group_id=group.id,
            line_group_id=line_group_id,
            active=True,
            bound_by_user_id=attempt.created_by_user_id,
            bound_at=now,
        )
        db.add(binding)
    else:
        assert attempt.created_by_user_id is not None
        binding.active = True
        binding.bound_by_user_id = attempt.created_by_user_id
        binding.bound_at = now
        binding.unbound_at = None
    _finish_attempt(attempt, "ok", now)
    db.flush()
    return binding


def prepare_member_link_push(
    db: Session,
    code: str,
    line_user_id: str,
    link_token: str,
    now: datetime,
) -> MemberLinkPush:
    attempt = _attempt_by_token(db, code)
    _validate_attempt(attempt, code, LineLinkAttemptKind.MEMBER_LINK, now)
    group = db.get(Group, attempt.group_id)
    if group is None:
        _reject("group_missing")
    _require_unsettled(group)
    member = db.get(GroupMember, attempt.group_member_id)
    if member is None or member.group_id != group.id:
        _reject("member_group_mismatch")
    if (
        attempt.expected_line_user_id is not None
        and attempt.expected_line_user_id != line_user_id
    ):
        _reject("line_user_mismatch")
    if attempt.nonce_hash is not None:
        _reject("already_redirected")
    attempt.expected_line_user_id = line_user_id
    attempt.line_link_token = link_token
    db.flush()
    return MemberLinkPush(
        attempt_token=code,
        line_user_id=line_user_id,
        expires_at=attempt.expires_at,
    )


def build_account_link_redirect(
    db: Session,
    attempt_token: str,
    now: datetime,
) -> str:
    attempt = _attempt_by_token(db, attempt_token)
    _validate_attempt(
        attempt,
        attempt_token,
        LineLinkAttemptKind.MEMBER_LINK,
        now,
    )
    group = db.get(Group, attempt.group_id)
    if group is None:
        _reject("group_missing")
    _require_unsettled(group)
    if attempt.expected_line_user_id is None or attempt.line_link_token is None:
        _reject("link_not_prepared")
    if attempt.nonce_hash is not None:
        _reject("already_redirected")

    nonce = issue_nonce(now)
    attempt.nonce_hash = nonce.token_hash
    db.flush()
    return f"{LINE_ACCOUNT_LINK_URL}?{urlencode({'linkToken': attempt.line_link_token, 'nonce': nonce.raw_token})}"


def complete_member_link(
    db: Session,
    nonce: str,
    line_user_id: str,
    result: str,
    now: datetime,
) -> LineMemberLink | None:
    attempt = _attempt_by_nonce(db, nonce)
    _validate_nonce(attempt, nonce, now)

    if result != "ok":
        _finish_attempt(attempt, "failed", now)
        db.flush()
        return None
    if attempt.expected_line_user_id != line_user_id:
        _finish_attempt(attempt, "line_user_mismatch", now)
        db.flush()
        _reject("line_user_mismatch")

    group = db.get(Group, attempt.group_id)
    if group is None:
        _reject("group_missing")
    _require_unsettled(group)
    member = db.get(GroupMember, attempt.group_member_id)
    if member is None or member.group_id != group.id:
        _finish_attempt(attempt, "member_group_mismatch", now)
        db.flush()
        _reject("member_group_mismatch")

    member_link = db.scalar(
        select(LineMemberLink)
        .where(LineMemberLink.group_member_id == member.id)
        .with_for_update()
    )
    user_link = db.scalar(
        select(LineMemberLink)
        .where(
            LineMemberLink.group_id == group.id,
            LineMemberLink.line_user_id == line_user_id,
        )
        .with_for_update()
    )
    if member_link is not None and member_link.line_user_id != line_user_id:
        _finish_attempt(attempt, "member_already_linked", now)
        db.flush()
        _reject("member_already_linked")
    if user_link is not None and user_link.group_member_id != member.id:
        _finish_attempt(attempt, "line_user_already_linked", now)
        db.flush()
        _reject("line_user_already_linked")

    link = member_link or user_link
    if link is None:
        link = LineMemberLink(
            group_id=group.id,
            group_member_id=member.id,
            line_user_id=line_user_id,
            linked_at=now,
        )
        db.add(link)
    else:
        link.linked_at = now
        link.unlinked_at = None
    _finish_attempt(attempt, "ok", now)
    db.flush()
    return link


def unlink_group(db: Session, group: Group, now: datetime) -> None:
    binding = db.scalar(
        select(LineGroupBinding)
        .where(
            LineGroupBinding.group_id == group.id,
            LineGroupBinding.active.is_(True),
        )
        .with_for_update()
    )
    if binding is not None:
        binding.active = False
        binding.unbound_at = now
        db.flush()


def unlink_member(
    db: Session,
    group: Group,
    member: GroupMember,
    now: datetime,
) -> None:
    if member.group_id != group.id:
        _reject("member_group_mismatch")
    link = db.scalar(
        select(LineMemberLink)
        .where(LineMemberLink.group_member_id == member.id)
        .with_for_update()
    )
    if link is not None and link.unlinked_at is None:
        link.unlinked_at = now
        db.flush()
