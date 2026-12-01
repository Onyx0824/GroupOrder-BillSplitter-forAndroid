"""LINE binding, inbox and pending-action persistence constraints."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.core import User
from app.models.line import (
    LineGroupBinding,
    LineLinkAttempt,
    LineMemberLink,
    LineWebhookEvent,
    LineWebhookEventStatus,
    PendingOrderAction,
)
from app.models.menu import Menu, MenuItem, MenuSource
from app.services.line_binding_service import LineLinkAttemptKind
from app.services.line_order_service import PendingOrderActionStatus
from tests.factories import make_group, make_group_member

NOW = datetime(2026, 10, 11, 10, 0, tzinfo=UTC)


def _make_leader(db_session: Session, email: str = "leader@example.com") -> User:
    user = User(email=email, password_hash="hashed")
    db_session.add(user)
    db_session.flush()
    return user


def _make_event(db_session: Session, event_id: str = "event-1") -> LineWebhookEvent:
    event = LineWebhookEvent(
        webhook_event_id=event_id,
        event_type="message",
        source_type="group",
        line_group_id="C_GROUP",
        line_user_id="U_MEMBER",
        reply_token="reply-token",
        message_text="/點餐 紅茶",
        occurred_at=NOW,
    )
    db_session.add(event)
    db_session.flush()
    return event


def _make_member_and_menu_item(db_session: Session):
    group = make_group(db_session)
    member = make_group_member(db_session, group)
    menu = Menu(group_id=group.id, source=MenuSource.MANUAL)
    db_session.add(menu)
    db_session.flush()
    item = MenuItem(menu_id=menu.id, name="紅茶", price_int=30)
    db_session.add(item)
    db_session.flush()
    return group, member, item


def test_line_group_binding_defaults_to_active(db_session: Session) -> None:
    group = make_group(db_session)
    user = _make_leader(db_session)
    binding = LineGroupBinding(
        group_id=group.id,
        line_group_id="C_GROUP",
        bound_by_user_id=user.id,
    )
    db_session.add(binding)
    db_session.flush()
    db_session.refresh(binding)

    assert binding.active is True
    assert binding.bound_at is not None
    assert binding.unbound_at is None


def test_only_one_active_line_group_can_bind_to_an_app_group(
    db_session: Session,
) -> None:
    group = make_group(db_session)
    user = _make_leader(db_session)
    db_session.add_all(
        [
            LineGroupBinding(
                group_id=group.id,
                line_group_id="C_GROUP_A",
                bound_by_user_id=user.id,
            ),
            LineGroupBinding(
                group_id=group.id,
                line_group_id="C_GROUP_B",
                bound_by_user_id=user.id,
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_inactive_group_binding_does_not_block_rebinding(
    db_session: Session,
) -> None:
    group = make_group(db_session)
    user = _make_leader(db_session)
    db_session.add(
        LineGroupBinding(
            group_id=group.id,
            line_group_id="C_OLD",
            active=False,
            bound_by_user_id=user.id,
            unbound_at=NOW,
        )
    )
    db_session.flush()
    db_session.add(
        LineGroupBinding(
            group_id=group.id,
            line_group_id="C_NEW",
            bound_by_user_id=user.id,
        )
    )

    db_session.flush()


def test_active_line_group_cannot_bind_to_two_app_groups(
    db_session: Session,
) -> None:
    first_group = make_group(db_session, name="第一團")
    second_group = make_group(db_session, name="第二團")
    user = _make_leader(db_session)
    db_session.add_all(
        [
            LineGroupBinding(
                group_id=first_group.id,
                line_group_id="C_SHARED",
                bound_by_user_id=user.id,
            ),
            LineGroupBinding(
                group_id=second_group.id,
                line_group_id="C_SHARED",
                bound_by_user_id=user.id,
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_member_link_is_unique_by_member_and_group_user(
    db_session: Session,
) -> None:
    group = make_group(db_session)
    member_a = make_group_member(db_session, group, display_name="小明")
    member_b = make_group_member(db_session, group, display_name="小華")
    db_session.add_all(
        [
            LineMemberLink(
                group_id=group.id,
                group_member_id=member_a.id,
                line_user_id="U_SHARED",
            ),
            LineMemberLink(
                group_id=group.id,
                group_member_id=member_b.id,
                line_user_id="U_SHARED",
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_member_link_defaults_to_linked_with_no_unlink_time(
    db_session: Session,
) -> None:
    group = make_group(db_session)
    member = make_group_member(db_session, group)
    link = LineMemberLink(
        group_id=group.id,
        group_member_id=member.id,
        line_user_id="U_MEMBER",
    )
    db_session.add(link)
    db_session.flush()
    db_session.refresh(link)

    assert link.linked_at is not None
    assert link.unlinked_at is None


def test_link_attempt_keeps_retry_token_nullable_and_has_a_kind(
    db_session: Session,
) -> None:
    group = make_group(db_session)
    member = make_group_member(db_session, group)
    attempt = LineLinkAttempt(
        kind=LineLinkAttemptKind.MEMBER_LINK,
        token_hash="a" * 64,
        group_id=group.id,
        group_member_id=member.id,
        expires_at=NOW + timedelta(minutes=10),
    )
    db_session.add(attempt)
    db_session.flush()
    db_session.refresh(attempt)

    assert attempt.kind is LineLinkAttemptKind.MEMBER_LINK
    assert attempt.line_link_token is None
    assert attempt.nonce_hash is None
    assert attempt.used_at is None


def test_webhook_event_id_is_unique_and_defaults_to_pending(
    db_session: Session,
) -> None:
    event = _make_event(db_session)
    db_session.refresh(event)

    assert event.status is LineWebhookEventStatus.PENDING
    assert event.attempt_count == 0
    assert event.is_redelivery is False
    assert event.created_at is not None

    db_session.add(
        LineWebhookEvent(
            webhook_event_id=event.webhook_event_id,
            event_type="postback",
            source_type="group",
            occurred_at=NOW,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_pending_action_defaults_and_foreign_keys_round_trip(
    db_session: Session,
) -> None:
    group, member, item = _make_member_and_menu_item(db_session)
    event = _make_event(db_session)
    action = PendingOrderAction(
        public_token_hash="b" * 64,
        webhook_event_id=event.id,
        group_id=group.id,
        group_member_id=member.id,
        menu_item_id=item.id,
        quantity=2,
        options_note="微糖、少冰",
        unit_price_snapshot=30,
        expires_at=NOW + timedelta(minutes=5),
    )
    db_session.add(action)
    db_session.flush()
    db_session.refresh(action)

    assert action.status is PendingOrderActionStatus.PENDING
    assert action.confirmed_at is None
    assert action.created_at is not None


@pytest.mark.parametrize(
    ("quantity", "price"),
    [(0, 30), (100, 30), (1, -1)],
)
def test_pending_action_rejects_invalid_quantity_or_price(
    db_session: Session, quantity: int, price: int
) -> None:
    group, member, item = _make_member_and_menu_item(db_session)
    event = _make_event(db_session)
    db_session.add(
        PendingOrderAction(
            public_token_hash="c" * 64,
            webhook_event_id=event.id,
            group_id=group.id,
            group_member_id=member.id,
            menu_item_id=item.id,
            quantity=quantity,
            unit_price_snapshot=price,
            expires_at=NOW + timedelta(minutes=5),
        )
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_pending_action_event_and_public_token_are_unique(
    db_session: Session,
) -> None:
    group, member, item = _make_member_and_menu_item(db_session)
    event = _make_event(db_session)
    db_session.add_all(
        [
            PendingOrderAction(
                public_token_hash="d" * 64,
                webhook_event_id=event.id,
                group_id=group.id,
                group_member_id=member.id,
                menu_item_id=item.id,
                quantity=1,
                unit_price_snapshot=30,
                expires_at=NOW + timedelta(minutes=5),
            ),
            PendingOrderAction(
                public_token_hash="e" * 64,
                webhook_event_id=event.id,
                group_id=group.id,
                group_member_id=member.id,
                menu_item_id=item.id,
                quantity=1,
                unit_price_snapshot=30,
                expires_at=NOW + timedelta(minutes=5),
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_line_rows_reject_missing_foreign_keys(db_session: Session) -> None:
    db_session.add(
        LineMemberLink(
            group_id=999_001,
            group_member_id=999_002,
            line_user_id="U_ORPHAN",
        )
    )

    with pytest.raises(IntegrityError):
        db_session.flush()
