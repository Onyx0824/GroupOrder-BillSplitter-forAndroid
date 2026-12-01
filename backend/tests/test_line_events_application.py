"""End-to-end application tests for normalized LINE inbox events."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.application.line_accounts import (
    build_account_link_redirect,
    start_group_binding,
    start_member_link,
)
from app.application.line_events import EventOutcome, process_line_event
from app.config import Settings
from app.database import engine
from app.integrations.line_messaging import LineMessagingError
from app.integrations.ollama_order_intent import (
    IntentToolCall,
    OrderIntentInvalidResponse,
    OrderIntentUnavailable,
)
from app.models.core import Group, GroupMember, User
from app.models.line import (
    LineGroupBinding,
    LineLinkAttempt,
    LineMemberLink,
    LineWebhookEvent,
    LineWebhookEventStatus,
    PendingOrderAction,
)
from app.models.menu import Menu, MenuItem, MenuSource, MenuStatus
from app.models.order import Order, OrderItem, OrderStatus
from app.services.line_binding_service import digest_opaque_token
from app.services.line_order_service import PendingOrderActionStatus
from tests.factories import make_group, make_group_member

NOW = datetime(2026, 10, 11, 4, 0, tzinfo=UTC)
SETTINGS = Settings(
    _env_file=None,
    line_channel_secret="test-channel-secret",
    line_public_base_url="https://food.example",
)


class FakeLineClient:
    def __init__(self) -> None:
        self.link_tokens: list[str] = ["line-link-token"]
        self.issued_for: list[str] = []
        self.replies: list[tuple[str, str]] = []
        self.pushes: list[tuple[str, list[dict[str, object]], object]] = []

    async def issue_link_token(self, line_user_id: str) -> str:
        self.issued_for.append(line_user_id)
        return self.link_tokens.pop(0)

    async def reply_text(self, reply_token: str, text: str) -> None:
        self.replies.append((reply_token, text))

    async def push_messages(
        self,
        to: str,
        messages: list[dict[str, object]],
        retry_key: object,
    ) -> None:
        self.pushes.append((to, messages, retry_key))


class FakeIntentClient:
    def __init__(self, result: IntentToolCall | Exception) -> None:
        self.result = result
        self.inputs: list[tuple[str, object, object]] = []

    async def infer(self, text: str, menu_items, current_draft) -> IntentToolCall:
        self.inputs.append((text, menu_items, current_draft))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class TimeoutOnceLineClient(FakeLineClient):
    def __init__(self) -> None:
        super().__init__()
        self._timed_out = False

    async def push_messages(
        self,
        to: str,
        messages: list[dict[str, object]],
        retry_key: object,
    ) -> None:
        self.pushes.append((to, messages, retry_key))
        if not self._timed_out:
            self._timed_out = True
            raise LineMessagingError("push_messages", None, retryable=True)


def _event(
    db: Session,
    event_id: str,
    *,
    event_type: str = "message",
    source_type: str = "group",
    group_id: str | None = "C_GROUP",
    user_id: str | None = "U_MEMBER",
    reply_token: str | None = "reply-token",
    message_text: str | None = None,
    postback_data: str | None = None,
) -> LineWebhookEvent:
    event = LineWebhookEvent(
        webhook_event_id=event_id,
        event_type=event_type,
        source_type=source_type,
        line_group_id=group_id,
        line_user_id=user_id,
        reply_token=reply_token,
        message_text=message_text,
        postback_data=postback_data,
        occurred_at=NOW,
        is_redelivery=False,
        status=LineWebhookEventStatus.PROCESSING,
        next_attempt_at=NOW,
    )
    db.add(event)
    db.flush()
    return event


def _user(db: Session) -> User:
    user = User(
        email=f"leader-{db.scalar(select(func.count(User.id)))}@example.com",
        password_hash="not-used",
    )
    db.add(user)
    db.flush()
    return user


def _menu(db: Session, group: Group, status=MenuStatus.CONFIRMED):
    menu = Menu(group_id=group.id, source=MenuSource.MANUAL, status=status)
    db.add(menu)
    db.flush()
    tea = MenuItem(menu_id=menu.id, name="紅茶", price_int=30)
    meal = MenuItem(menu_id=menu.id, name="雞腿便當", price_int=120)
    db.add_all([tea, meal])
    db.flush()
    return tea, meal


def _bound_member(
    db: Session,
    *,
    group_name: str = "午餐團",
    line_group_id: str = "C_GROUP",
    line_user_id: str = "U_MEMBER",
) -> tuple[Group, GroupMember, MenuItem, MenuItem]:
    group = make_group(
        db,
        name=group_name,
        store_name="好吃便當",
        cutoff_at=NOW + timedelta(hours=2),
    )
    member = make_group_member(db, group, display_name="小明")
    db.add_all(
        [
            LineGroupBinding(
                group_id=group.id,
                line_group_id=line_group_id,
                active=True,
                bound_by_user_id=_user(db).id,
                bound_at=NOW,
            ),
            LineMemberLink(
                group_id=group.id,
                group_member_id=member.id,
                line_user_id=line_user_id,
                linked_at=NOW,
            ),
        ]
    )
    tea, meal = _menu(db, group)
    db.flush()
    return group, member, tea, meal


def _assert_terminal(outcome: EventOutcome, status: LineWebhookEventStatus) -> None:
    assert outcome.terminal_status is status
    assert outcome.retry_code is None


def _candidate_count(db: Session, group_id: int) -> int:
    return (
        db.scalar(
            select(func.count(PendingOrderAction.id)).where(
                PendingOrderAction.group_id == group_id
            )
        )
        or 0
    )


def _order_count(db: Session, group_id: int) -> int:
    return (
        db.scalar(
            select(func.count(Order.id))
            .join(GroupMember, GroupMember.id == Order.group_member_id)
            .where(GroupMember.group_id == group_id)
        )
        or 0
    )


@pytest.mark.anyio
async def test_group_binding_replies_with_group_store_cutoff_and_leave_deactivates(
    db_session: Session,
) -> None:
    group = make_group(
        db_session,
        name="週日午餐",
        store_name="巷口便當",
        cutoff_at=NOW + timedelta(hours=2),
    )
    issued = start_group_binding(db_session, group, _user(db_session), NOW)
    line = FakeLineClient()
    binding_event = _event(
        db_session,
        "bind-group",
        message_text=f"/綁定 {issued.code}",
    )

    outcome = await process_line_event(
        db_session,
        binding_event,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW,
    )

    _assert_terminal(outcome, LineWebhookEventStatus.SUCCEEDED)
    assert line.replies[0][0] == "reply-token"
    assert "週日午餐" in line.replies[0][1]
    assert "巷口便當" in line.replies[0][1]
    assert (NOW + timedelta(hours=2)).isoformat() in line.replies[0][1]
    binding = db_session.scalar(
        select(LineGroupBinding).where(LineGroupBinding.group_id == group.id)
    )
    assert binding is not None and binding.active is True

    leave = _event(
        db_session,
        "leave-group",
        event_type="leave",
        user_id=None,
        reply_token=None,
    )
    outcome = await process_line_event(
        db_session,
        leave,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW + timedelta(minutes=1),
    )

    _assert_terminal(outcome, LineWebhookEventStatus.SUCCEEDED)
    assert binding.active is False
    assert binding.unbound_at == NOW + timedelta(minutes=1)


@pytest.mark.anyio
async def test_private_member_binding_reuses_token_and_account_link_clears_it(
    db_session: Session,
) -> None:
    group = make_group(db_session, cutoff_at=NOW + timedelta(hours=2))
    member = make_group_member(db_session, group, display_name="小明")
    issued = start_member_link(db_session, group, member, NOW)
    event = _event(
        db_session,
        "private-bind",
        source_type="user",
        group_id=None,
        user_id="U_MEMBER",
        reply_token=None,
        message_text=f"綁定 {issued.code}",
    )
    line = FakeLineClient()

    first = await process_line_event(
        db_session,
        event,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW,
    )
    second = await process_line_event(
        db_session,
        event,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW,
    )

    _assert_terminal(first, LineWebhookEventStatus.SUCCEEDED)
    _assert_terminal(second, LineWebhookEventStatus.SUCCEEDED)
    assert line.issued_for == ["U_MEMBER"]
    assert line.pushes[0] == line.pushes[1]
    uri = line.pushes[0][1][0]["template"]["actions"][0]["uri"]
    query = parse_qs(urlparse(str(uri)).query)
    assert query == {"attempt_token": [issued.code]}
    assert "line-link-token" not in str(uri)

    redirect = build_account_link_redirect(db_session, issued.code, NOW)
    nonce = parse_qs(urlparse(redirect).query)["nonce"][0]
    account_link = _event(
        db_session,
        "account-link",
        event_type="accountLink",
        source_type="user",
        group_id=None,
        user_id="U_MEMBER",
        reply_token=None,
        postback_data=json.dumps({"result": "ok", "nonce": nonce}),
    )

    outcome = await process_line_event(
        db_session,
        account_link,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW,
    )

    _assert_terminal(outcome, LineWebhookEventStatus.SUCCEEDED)
    linked = db_session.scalar(
        select(LineMemberLink).where(LineMemberLink.group_member_id == member.id)
    )
    attempt = db_session.scalar(
        select(LineLinkAttempt).where(LineLinkAttempt.group_id == group.id)
    )
    assert linked is not None and linked.group_member_id == member.id
    assert attempt is not None and attempt.line_link_token is None

    replay = await process_line_event(
        db_session,
        account_link,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW,
    )
    _assert_terminal(replay, LineWebhookEventStatus.IGNORED)


@pytest.mark.anyio
@pytest.mark.parametrize("result", ["failed", "cancelled"])
async def test_account_link_failure_is_terminal_and_clears_transient_token(
    db_session: Session,
    result: str,
) -> None:
    group = make_group(db_session, cutoff_at=NOW + timedelta(hours=2))
    member = make_group_member(db_session, group)
    issued = start_member_link(db_session, group, member, NOW)
    line = FakeLineClient()
    private = _event(
        db_session,
        f"private-{result}",
        source_type="user",
        group_id=None,
        user_id="U_MEMBER",
        reply_token=None,
        message_text=f"綁定 {issued.code}",
    )
    await process_line_event(
        db_session,
        private,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW,
    )
    redirect = build_account_link_redirect(db_session, issued.code, NOW)
    nonce = parse_qs(urlparse(redirect).query)["nonce"][0]
    event = _event(
        db_session,
        f"link-{result}",
        event_type="accountLink",
        source_type="user",
        group_id=None,
        user_id="U_MEMBER",
        reply_token=None,
        postback_data=json.dumps({"result": result, "nonce": nonce}),
    )

    outcome = await process_line_event(
        db_session,
        event,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW,
    )

    _assert_terminal(outcome, LineWebhookEventStatus.SUCCEEDED)
    attempt = db_session.scalar(
        select(LineLinkAttempt).where(LineLinkAttempt.group_id == group.id)
    )
    assert attempt is not None and attempt.line_link_token is None
    assert (
        db_session.scalar(
            select(func.count(LineMemberLink.id)).where(
                LineMemberLink.group_id == group.id
            )
        )
        == 0
    )


@pytest.mark.anyio
async def test_account_link_user_mismatch_consumes_attempt_without_linking(
    db_session: Session,
) -> None:
    group = make_group(db_session, cutoff_at=NOW + timedelta(hours=2))
    member = make_group_member(db_session, group)
    issued = start_member_link(db_session, group, member, NOW)
    line = FakeLineClient()
    private = _event(
        db_session,
        "private-mismatch",
        source_type="user",
        group_id=None,
        user_id="U_MEMBER",
        reply_token=None,
        message_text=f"綁定 {issued.code}",
    )
    await process_line_event(
        db_session,
        private,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW,
    )
    redirect = build_account_link_redirect(db_session, issued.code, NOW)
    nonce = parse_qs(urlparse(redirect).query)["nonce"][0]
    event = _event(
        db_session,
        "account-link-mismatch",
        event_type="accountLink",
        source_type="user",
        group_id=None,
        user_id="U_OTHER",
        reply_token=None,
        postback_data=json.dumps({"result": "ok", "nonce": nonce}),
    )

    outcome = await process_line_event(
        db_session,
        event,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW,
    )

    _assert_terminal(outcome, LineWebhookEventStatus.IGNORED)
    attempt = db_session.scalar(
        select(LineLinkAttempt).where(LineLinkAttempt.group_id == group.id)
    )
    assert attempt is not None
    assert attempt.result == "line_user_mismatch"
    assert attempt.line_link_token is None
    assert (
        db_session.scalar(
            select(func.count(LineMemberLink.id)).where(
                LineMemberLink.group_id == group.id
            )
        )
        == 0
    )


@pytest.mark.anyio
async def test_valid_proposal_creates_stable_five_minute_candidate_without_order(
    db_session: Session,
) -> None:
    group, member, tea, _meal = _bound_member(db_session)
    event = _event(db_session, "propose-tea", message_text="/點餐 紅茶兩杯 少冰")
    line = FakeLineClient()
    intent = FakeIntentClient(
        IntentToolCall(
            "propose_add_item",
            {"menu_item_id": tea.id, "quantity": 2, "options_note": "  少冰  "},
        )
    )

    first = await process_line_event(db_session, event, SETTINGS, line, intent, NOW)
    intent.result = OrderIntentInvalidResponse()
    second = await process_line_event(
        db_session, event, SETTINGS, line, intent, NOW + timedelta(seconds=30)
    )

    _assert_terminal(first, LineWebhookEventStatus.SUCCEEDED)
    _assert_terminal(second, LineWebhookEventStatus.SUCCEEDED)
    candidate = db_session.scalar(
        select(PendingOrderAction).where(
            PendingOrderAction.webhook_event_id == event.id
        )
    )
    assert candidate is not None
    assert candidate.group_member_id == member.id
    assert candidate.menu_item_id == tea.id
    assert candidate.quantity == 2
    assert candidate.options_note == "少冰"
    assert candidate.unit_price_snapshot == 30
    assert candidate.expires_at == NOW + timedelta(minutes=5)
    assert _candidate_count(db_session, group.id) == 1
    assert _order_count(db_session, group.id) == 0
    assert line.pushes[0] == line.pushes[1]
    message = line.pushes[0][1][0]
    serialized = json.dumps(message, ensure_ascii=False)
    for expected in ["小明", "紅茶", "2", "少冰", "30", "確認加入", "取消"]:
        assert expected in serialized


@pytest.mark.anyio
async def test_candidate_message_fits_line_utf16_limit_at_max_field_lengths(
    db_session: Session,
) -> None:
    _group, member, tea, _meal = _bound_member(db_session)
    tea.price_int = 2_147_483_647
    member.display_name = "😀" * 20
    tea.name = "🍱" * 50
    request = f"/點餐 {tea.name}"
    event = _event(db_session, "candidate-max-length", message_text=request)
    line = FakeLineClient()

    outcome = await process_line_event(
        db_session,
        event,
        SETTINGS,
        line,
        FakeIntentClient(
            IntentToolCall(
                "propose_add_item",
                {"menu_item_id": tea.id, "quantity": 99, "options_note": "🔥" * 100},
            )
        ),
        NOW,
    )

    _assert_terminal(outcome, LineWebhookEventStatus.SUCCEEDED)
    text = str(line.pushes[0][1][0]["template"]["text"])
    assert len(text.encode("utf-16-le")) // 2 <= 160
    assert "212600881053" in text
    assert "× 99" in text
    assert "合計" in text


@pytest.mark.anyio
async def test_delayed_event_gets_a_fresh_candidate_window(
    db_session: Session,
) -> None:
    group, _member, tea, _meal = _bound_member(db_session)
    event = _event(db_session, "delayed-candidate", message_text="/點餐 紅茶")
    event.occurred_at = NOW - timedelta(hours=1)

    outcome = await process_line_event(
        db_session,
        event,
        SETTINGS,
        FakeLineClient(),
        FakeIntentClient(
            IntentToolCall(
                "propose_add_item",
                {"menu_item_id": tea.id, "quantity": 1, "options_note": None},
            )
        ),
        NOW,
    )

    _assert_terminal(outcome, LineWebhookEventStatus.SUCCEEDED)
    candidate = db_session.scalar(
        select(PendingOrderAction).where(PendingOrderAction.group_id == group.id)
    )
    assert candidate is not None
    assert candidate.expires_at == NOW + timedelta(minutes=5)


@pytest.mark.anyio
async def test_candidate_window_starts_after_slow_intent_inference(
    db_session: Session,
) -> None:
    _group, _member, tea, _meal = _bound_member(db_session)
    event = _event(db_session, "slow-candidate", message_text=f"/點餐 {tea.name}")
    clock_now = [NOW]

    class SlowIntentClient(FakeIntentClient):
        async def infer(self, text: str, menu_items, current_draft) -> IntentToolCall:
            result = await super().infer(text, menu_items, current_draft)
            clock_now[0] += timedelta(minutes=2)
            return result

    outcome = await process_line_event(
        db_session,
        event,
        SETTINGS,
        FakeLineClient(),
        SlowIntentClient(
            IntentToolCall(
                "propose_add_item",
                {"menu_item_id": tea.id, "quantity": 1, "options_note": None},
            )
        ),
        NOW,
        clock=lambda: clock_now[0],
    )

    _assert_terminal(outcome, LineWebhookEventStatus.SUCCEEDED)
    candidate = db_session.scalar(
        select(PendingOrderAction).where(
            PendingOrderAction.webhook_event_id == event.id
        )
    )
    assert candidate is not None
    assert candidate.expires_at == NOW + timedelta(minutes=7)


@pytest.mark.anyio
async def test_candidate_push_timeout_reuses_identical_token_body_and_retry_key(
    db_session: Session,
) -> None:
    group, _member, tea, _meal = _bound_member(db_session)
    event = _event(db_session, "candidate-timeout", message_text="/點餐 紅茶")
    line = TimeoutOnceLineClient()
    intent = FakeIntentClient(
        IntentToolCall(
            "propose_add_item",
            {"menu_item_id": tea.id, "quantity": 1, "options_note": None},
        )
    )

    first = await process_line_event(db_session, event, SETTINGS, line, intent, NOW)
    intent.result = OrderIntentInvalidResponse()
    second = await process_line_event(
        db_session, event, SETTINGS, line, intent, NOW + timedelta(seconds=30)
    )

    assert first.terminal_status is None
    assert first.retry_code == "line_push_messages_failed"
    _assert_terminal(second, LineWebhookEventStatus.SUCCEEDED)
    assert len(intent.inputs) == 1
    assert line.pushes[0] == line.pushes[1]
    assert _candidate_count(db_session, group.id) == 1


@pytest.mark.anyio
async def test_get_my_draft_exposes_only_requester_items_and_total(
    db_session: Session,
) -> None:
    group, member, tea, meal = _bound_member(db_session)
    own_order = Order(group_member_id=member.id, status=OrderStatus.DRAFT)
    other = make_group_member(db_session, group, display_name="不能洩漏的阿華")
    other_order = Order(group_member_id=other.id, status=OrderStatus.DRAFT)
    db_session.add_all([own_order, other_order])
    db_session.flush()
    db_session.add_all(
        [
            OrderItem(
                order_id=own_order.id,
                menu_item_id=tea.id,
                qty=2,
                subtotal_int=60,
                options_note="少冰",
            ),
            OrderItem(
                order_id=other_order.id,
                menu_item_id=meal.id,
                qty=9,
                subtotal_int=1080,
            ),
        ]
    )
    db_session.flush()
    line = FakeLineClient()
    event = _event(db_session, "my-draft", message_text="/點餐 我的訂單")

    outcome = await process_line_event(
        db_session,
        event,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW,
    )

    _assert_terminal(outcome, LineWebhookEventStatus.SUCCEEDED)
    text = line.replies[0][1]
    assert "紅茶" in text and "2" in text and "60" in text
    assert "雞腿便當" not in text
    assert "不能洩漏的阿華" not in text


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("setup", "expected_status", "expected_guidance"),
    [
        ("unbound", LineWebhookEventStatus.IGNORED, "團長"),
        ("unlinked", LineWebhookEventStatus.IGNORED, "綁定"),
        ("missing_user", LineWebhookEventStatus.IGNORED, "APP"),
        ("draft_menu", LineWebhookEventStatus.IGNORED, "菜單"),
        ("cutoff", LineWebhookEventStatus.IGNORED, "截止"),
        ("settled", LineWebhookEventStatus.IGNORED, "結案"),
        ("unsupported", LineWebhookEventStatus.IGNORED, "完整菜名"),
        ("invalid_intent", LineWebhookEventStatus.IGNORED, "完整菜名"),
    ],
)
async def test_rejected_order_events_do_not_create_candidate_or_mutate_orders(
    db_session: Session,
    setup: str,
    expected_status: LineWebhookEventStatus,
    expected_guidance: str,
) -> None:
    group, _member, tea, _ = _bound_member(db_session)
    if setup == "unbound":
        db_session.scalar(
            select(LineGroupBinding).where(LineGroupBinding.group_id == group.id)
        ).active = False
    elif setup == "unlinked":
        db_session.scalar(
            select(LineMemberLink).where(LineMemberLink.group_id == group.id)
        ).unlinked_at = NOW
    elif setup == "draft_menu":
        db_session.scalar(
            select(Menu).where(Menu.group_id == group.id)
        ).status = MenuStatus.DRAFT
    elif setup == "cutoff":
        group.cutoff_at = NOW
    elif setup == "settled":
        group.settled_at = NOW
    user_id = None if setup == "missing_user" else "U_MEMBER"
    result: IntentToolCall | Exception = IntentToolCall(
        "propose_add_item",
        {"menu_item_id": tea.id, "quantity": 1, "options_note": None},
    )
    if setup == "unsupported":
        result = IntentToolCall("delete_everything", {})
    elif setup == "invalid_intent":
        result = OrderIntentInvalidResponse()
    event = _event(
        db_session,
        f"rejected-{setup}",
        user_id=user_id,
        message_text="/點餐 紅茶",
    )

    line = FakeLineClient()
    outcome = await process_line_event(
        db_session, event, SETTINGS, line, FakeIntentClient(result), NOW
    )

    _assert_terminal(outcome, expected_status)
    assert outcome.terminal_code is not None
    assert expected_guidance in line.replies[0][1]
    assert _candidate_count(db_session, group.id) == 0
    assert _order_count(db_session, group.id) == 0


@pytest.mark.anyio
async def test_retryable_ollama_failure_returns_only_sanitized_retry_code(
    db_session: Session,
) -> None:
    group, *_ = _bound_member(db_session)
    event = _event(db_session, "ollama-down", message_text="/點餐 紅茶")

    line = FakeLineClient()
    outcome = await process_line_event(
        db_session,
        event,
        SETTINGS,
        line,
        FakeIntentClient(OrderIntentUnavailable(retryable=True)),
        NOW,
    )

    assert outcome.terminal_status is None
    assert outcome.retry_code == "order_intent_unavailable"
    assert "紅茶" not in repr(outcome)
    assert "U_MEMBER" not in repr(outcome)
    assert _candidate_count(db_session, group.id) == 0


@pytest.mark.anyio
async def test_permanent_ollama_unavailability_is_sanitized_terminal_failure(
    db_session: Session,
) -> None:
    group, *_ = _bound_member(db_session)
    event = _event(db_session, "ollama-model-missing", message_text="/點餐 紅茶")

    line = FakeLineClient()
    outcome = await process_line_event(
        db_session,
        event,
        SETTINGS,
        line,
        FakeIntentClient(OrderIntentUnavailable(retryable=False)),
        NOW,
    )

    _assert_terminal(outcome, LineWebhookEventStatus.FAILED)
    assert outcome.terminal_code == "order_intent_unavailable_permanent"
    assert "APP" in line.replies[0][1]
    assert "紅茶" not in repr(outcome)
    assert "U_MEMBER" not in repr(outcome)
    assert _candidate_count(db_session, group.id) == 0


async def _create_candidate(
    db: Session,
    *,
    event_id: str = "candidate-source",
) -> tuple[Group, GroupMember, MenuItem, str]:
    group, member, tea, _ = _bound_member(db)
    source = _event(db, event_id, message_text="/點餐 紅茶兩杯")
    line = FakeLineClient()
    await process_line_event(
        db,
        source,
        SETTINGS,
        line,
        FakeIntentClient(
            IntentToolCall(
                "propose_add_item",
                {"menu_item_id": tea.id, "quantity": 2, "options_note": None},
            )
        ),
        NOW,
    )
    payload = line.pushes[0][1][0]["template"]["actions"][0]["data"]
    return group, member, tea, str(payload)


@pytest.mark.anyio
async def test_confirm_adds_original_members_draft_and_replay_is_ignored(
    db_session: Session,
) -> None:
    group, member, tea, confirm_data = await _create_candidate(db_session)
    event = _event(
        db_session,
        "confirm-candidate",
        event_type="postback",
        message_text=None,
        postback_data=confirm_data,
    )
    line = FakeLineClient()

    first = await process_line_event(
        db_session,
        event,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW + timedelta(minutes=1),
    )
    replay = await process_line_event(
        db_session,
        event,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW + timedelta(minutes=1),
    )

    _assert_terminal(first, LineWebhookEventStatus.SUCCEEDED)
    _assert_terminal(replay, LineWebhookEventStatus.IGNORED)
    candidate = db_session.scalar(
        select(PendingOrderAction).where(PendingOrderAction.group_id == group.id)
    )
    order = db_session.scalar(select(Order).where(Order.group_member_id == member.id))
    assert order is not None and order.group_member_id == member.id
    item = db_session.scalar(select(OrderItem).where(OrderItem.order_id == order.id))
    assert candidate is not None
    assert candidate.status is PendingOrderActionStatus.CONFIRMED
    assert candidate.confirmed_at == NOW + timedelta(minutes=1)
    assert item is not None and item.menu_item_id == tea.id and item.qty == 2


@pytest.mark.anyio
@pytest.mark.parametrize("blocked_by", ["cutoff", "settled", "draft_menu"])
async def test_confirm_rechecks_current_group_and_menu_state_without_mutation(
    db_session: Session,
    blocked_by: str,
) -> None:
    group, _member, _tea, confirm_data = await _create_candidate(db_session)
    if blocked_by == "cutoff":
        group.cutoff_at = NOW + timedelta(seconds=30)
    elif blocked_by == "settled":
        group.settled_at = NOW + timedelta(seconds=30)
    else:
        db_session.scalar(
            select(Menu).where(Menu.group_id == group.id)
        ).status = MenuStatus.DRAFT
    event = _event(
        db_session,
        f"confirm-{blocked_by}",
        event_type="postback",
        message_text=None,
        postback_data=confirm_data,
    )

    outcome = await process_line_event(
        db_session,
        event,
        SETTINGS,
        FakeLineClient(),
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW + timedelta(minutes=1),
    )

    _assert_terminal(outcome, LineWebhookEventStatus.IGNORED)
    candidate = db_session.scalar(
        select(PendingOrderAction).where(PendingOrderAction.group_id == group.id)
    )
    assert candidate is not None
    assert candidate.status is PendingOrderActionStatus.PENDING
    assert _order_count(db_session, group.id) == 0


@pytest.mark.anyio
async def test_failed_confirm_rolls_back_partial_order_changes(
    db_session: Session,
) -> None:
    group, member, tea, _meal = _bound_member(db_session)
    order = Order(group_member_id=member.id, status=OrderStatus.CONFIRMED)
    db_session.add(order)
    db_session.flush()
    existing = OrderItem(
        order_id=order.id,
        menu_item_id=tea.id,
        qty=1,
        subtotal_int=30,
        options_note="少冰",
    )
    source = _event(db_session, "conflicting-source", message_text="/點餐 紅茶")
    db_session.add_all(
        [
            existing,
            PendingOrderAction(
                public_token_hash=digest_opaque_token("conflicting-token"),
                webhook_event_id=source.id,
                group_id=group.id,
                group_member_id=member.id,
                menu_item_id=tea.id,
                quantity=2,
                options_note="熱飲",
                unit_price_snapshot=tea.price_int,
                status=PendingOrderActionStatus.PENDING,
                expires_at=NOW + timedelta(minutes=5),
            ),
        ]
    )
    db_session.flush()
    confirm = _event(
        db_session,
        "conflicting-confirm",
        event_type="postback",
        message_text=None,
        postback_data="candidate_confirm=conflicting-token",
    )

    outcome = await process_line_event(
        db_session,
        confirm,
        SETTINGS,
        FakeLineClient(),
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        NOW + timedelta(minutes=1),
    )

    _assert_terminal(outcome, LineWebhookEventStatus.IGNORED)
    db_session.expire_all()
    assert db_session.get(Order, order.id).status is OrderStatus.CONFIRMED
    assert db_session.get(OrderItem, existing.id).qty == 1
    candidate = db_session.scalar(
        select(PendingOrderAction).where(
            PendingOrderAction.webhook_event_id == source.id
        )
    )
    assert candidate is not None
    assert candidate.status is PendingOrderActionStatus.PENDING


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["cancel", "expired", "wrong_user", "wrong_group"])
async def test_candidate_cancel_expiry_and_scope_checks(
    db_session: Session,
    case: str,
) -> None:
    group, _member, _tea, confirm_data = await _create_candidate(db_session)
    _action, token = confirm_data.split("=", 1)
    postback_data = f"candidate_cancel={token}" if case == "cancel" else confirm_data
    user_id = "U_OTHER" if case == "wrong_user" else "U_MEMBER"
    group_id = "C_OTHER" if case == "wrong_group" else "C_GROUP"
    now = (
        NOW + timedelta(minutes=5) if case == "expired" else NOW + timedelta(minutes=1)
    )
    event = _event(
        db_session,
        f"candidate-{case}",
        event_type="postback",
        group_id=group_id,
        user_id=user_id,
        message_text=None,
        postback_data=postback_data,
    )

    line = FakeLineClient()
    outcome = await process_line_event(
        db_session,
        event,
        SETTINGS,
        line,
        FakeIntentClient(IntentToolCall("get_my_draft", {})),
        now,
    )

    _assert_terminal(
        outcome,
        LineWebhookEventStatus.SUCCEEDED
        if case == "cancel"
        else LineWebhookEventStatus.IGNORED,
    )
    candidate = db_session.scalar(
        select(PendingOrderAction).where(PendingOrderAction.group_id == group.id)
    )
    assert candidate is not None
    expected = {
        "cancel": PendingOrderActionStatus.CANCELLED,
        "expired": PendingOrderActionStatus.EXPIRED,
        "wrong_user": PendingOrderActionStatus.PENDING,
        "wrong_group": PendingOrderActionStatus.PENDING,
    }[case]
    assert candidate.status is expected
    assert _order_count(db_session, group.id) == 0
    if case == "expired":
        assert "過期" in line.replies[0][1]
        assert outcome.terminal_code == "candidate_expired"


@pytest.mark.anyio
async def test_two_sessions_confirm_into_one_order_without_lost_quantity() -> None:
    event_ids = ["concurrent-source-a", "concurrent-source-b"]
    raw_tokens = ["concurrent-token-a", "concurrent-token-b"]
    with Session(engine) as setup:
        group, member, tea, _meal = _bound_member(
            setup,
            group_name="併發測試團",
            line_group_id="C_CONCURRENT",
            line_user_id="U_CONCURRENT",
        )
        group_id = group.id
        member_id = member.id
        menu_id = tea.menu_id
        user_id = setup.scalar(
            select(LineGroupBinding.bound_by_user_id).where(
                LineGroupBinding.group_id == group_id
            )
        )
        postback_ids: list[int] = []
        for index, (event_id, raw_token) in enumerate(
            zip(event_ids, raw_tokens, strict=True), start=1
        ):
            source = _event(
                setup,
                event_id,
                group_id="C_CONCURRENT",
                user_id="U_CONCURRENT",
                message_text="/點餐 紅茶",
            )
            setup.add(
                PendingOrderAction(
                    public_token_hash=digest_opaque_token(raw_token),
                    webhook_event_id=source.id,
                    group_id=group_id,
                    group_member_id=member_id,
                    menu_item_id=tea.id,
                    quantity=index + 1,
                    options_note=None,
                    unit_price_snapshot=tea.price_int,
                    status=PendingOrderActionStatus.PENDING,
                    expires_at=NOW + timedelta(minutes=5),
                )
            )
            postback = _event(
                setup,
                f"concurrent-confirm-{index}",
                event_type="postback",
                group_id="C_CONCURRENT",
                user_id="U_CONCURRENT",
                message_text=None,
                postback_data=f"candidate_confirm={raw_token}",
            )
            postback_ids.append(postback.id)
        setup.commit()

    barrier = Barrier(2)

    def confirm(postback_id: int) -> EventOutcome:
        with Session(engine) as session:
            event = session.get(LineWebhookEvent, postback_id)
            assert event is not None
            barrier.wait(timeout=10)
            outcome = asyncio.run(
                process_line_event(
                    session,
                    event,
                    SETTINGS,
                    FakeLineClient(),
                    FakeIntentClient(IntentToolCall("get_my_draft", {})),
                    NOW + timedelta(minutes=1),
                )
            )
            session.commit()
            return outcome

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(confirm, postback_ids))

        assert all(
            outcome.terminal_status is LineWebhookEventStatus.SUCCEEDED
            for outcome in outcomes
        )
        with Session(engine) as verify:
            orders = verify.scalars(
                select(Order).where(Order.group_member_id == member_id)
            ).all()
            assert len(orders) == 1
            items = verify.scalars(
                select(OrderItem).where(OrderItem.order_id == orders[0].id)
            ).all()
            assert len(items) == 1
            assert items[0].qty == 5
    finally:
        with Session(engine) as cleanup:
            order_ids = cleanup.scalars(
                select(Order.id).where(Order.group_member_id == member_id)
            ).all()
            if order_ids:
                cleanup.execute(
                    delete(OrderItem).where(OrderItem.order_id.in_(order_ids))
                )
                cleanup.execute(delete(Order).where(Order.id.in_(order_ids)))
            cleanup.execute(
                delete(PendingOrderAction).where(
                    PendingOrderAction.group_id == group_id
                )
            )
            cleanup.execute(
                delete(LineWebhookEvent).where(
                    LineWebhookEvent.webhook_event_id.in_(
                        event_ids
                        + [
                            "concurrent-confirm-1",
                            "concurrent-confirm-2",
                        ]
                    )
                )
            )
            cleanup.execute(
                delete(LineMemberLink).where(LineMemberLink.group_id == group_id)
            )
            cleanup.execute(
                delete(LineGroupBinding).where(LineGroupBinding.group_id == group_id)
            )
            cleanup.execute(delete(MenuItem).where(MenuItem.menu_id == menu_id))
            cleanup.execute(delete(Menu).where(Menu.id == menu_id))
            cleanup.execute(delete(GroupMember).where(GroupMember.group_id == group_id))
            cleanup.execute(delete(Group).where(Group.id == group_id))
            if user_id is not None:
                cleanup.execute(delete(User).where(User.id == user_id))
            cleanup.commit()
