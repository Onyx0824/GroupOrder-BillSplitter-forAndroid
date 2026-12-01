"""Transactional dispatch for normalized LINE webhook inbox events."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.line_accounts import (
    complete_member_link,
    consume_group_binding_code,
    prepare_member_link_push,
)
from app.application.order_drafts import (
    OrderDraftError,
    add_item_to_member_draft,
    find_active_order,
)
from app.config import Settings
from app.integrations.line_messaging import LineMessagingClient, LineMessagingError
from app.integrations.ollama_order_intent import (
    IntentDraftItem,
    IntentMenuItem,
    OllamaOrderIntentClient,
    OrderIntentInvalidResponse,
    OrderIntentUnavailable,
)
from app.models.core import Group, GroupMember
from app.models.line import (
    LineGroupBinding,
    LineLinkAttempt,
    LineMemberLink,
    LineWebhookEvent,
    LineWebhookEventStatus,
    PendingOrderAction,
)
from app.models.menu import Menu, MenuItem, MenuStatus
from app.models.order import OrderItem
from app.services import group_service
from app.services.line_binding_service import (
    LineBindingRuleError,
    derive_candidate_token,
    digest_opaque_token,
    retry_key_for_event,
)
from app.services.line_order_service import (
    AddItemProposal,
    CandidateRuleError,
    GetMyDraftProposal,
    PendingOrderActionStatus,
    ToolCallRuleError,
    ensure_candidate_transition,
    ensure_unambiguous_menu_selection,
    validate_intent_tool_calls,
)

_CANDIDATE_TTL = timedelta(minutes=5)


@dataclass(frozen=True)
class EventOutcome:
    """A terminal inbox state or a sanitized reason to retry later."""

    terminal_status: LineWebhookEventStatus | None
    retry_code: str | None = None
    terminal_code: str | None = None

    def __post_init__(self) -> None:
        if self.terminal_status is None and self.retry_code is None:
            raise ValueError("outcome must contain exactly one result")
        if self.terminal_status is not None and self.retry_code is not None:
            raise ValueError("terminal outcome cannot also retry")
        if self.terminal_status is None and self.terminal_code is not None:
            raise ValueError("retry outcome cannot contain a terminal code")


def _terminal(status: LineWebhookEventStatus, code: str | None = None) -> EventOutcome:
    return EventOutcome(terminal_status=status, terminal_code=code)


def _retry(code: str) -> EventOutcome:
    return EventOutcome(terminal_status=None, retry_code=code)


async def _reply_or_push(
    event: LineWebhookEvent,
    client: LineMessagingClient,
    text: str,
    purpose: str,
) -> None:
    if event.reply_token:
        await client.reply_text(event.reply_token, text)
    elif event.line_group_id:
        await client.push_messages(
            event.line_group_id,
            [{"type": "text", "text": text}],
            retry_key_for_event(event.webhook_event_id, purpose),
        )


async def _feedback(
    event: LineWebhookEvent,
    client: LineMessagingClient,
    text: str,
    purpose: str,
    code: str,
    *,
    status: LineWebhookEventStatus = LineWebhookEventStatus.IGNORED,
) -> EventOutcome:
    """Send scope-safe guidance and retain only a sanitized outcome code."""
    try:
        await _reply_or_push(event, client, text, purpose)
    except LineMessagingError as exc:
        failure_code = f"line_{exc.operation}_failed"
        return (
            _retry(failure_code)
            if exc.retryable
            else _terminal(LineWebhookEventStatus.FAILED, failure_code)
        )
    return _terminal(status, code)


async def _group_binding(
    db: Session,
    event: LineWebhookEvent,
    client: LineMessagingClient,
    now: datetime,
) -> EventOutcome:
    if not event.line_group_id or not event.message_text:
        return _terminal(LineWebhookEventStatus.IGNORED)
    code = event.message_text.removeprefix("/綁定").strip()
    if not code:
        return _terminal(LineWebhookEventStatus.IGNORED)
    binding = consume_group_binding_code(db, code, event.line_group_id, now)
    group = db.get(Group, binding.group_id)
    assert group is not None
    await _reply_or_push(
        event,
        client,
        f"已綁定「{group.name}」／{group.store_name}，截止時間 {group.cutoff_at.isoformat()}",
        "group-binding",
    )
    return _terminal(LineWebhookEventStatus.SUCCEEDED)


async def _private_binding(
    db: Session,
    event: LineWebhookEvent,
    settings: Settings,
    client: LineMessagingClient,
    now: datetime,
) -> EventOutcome:
    if not event.line_user_id or not event.message_text:
        return _terminal(LineWebhookEventStatus.IGNORED)
    if not settings.line_public_base_url:
        return await _feedback(
            event,
            client,
            "帳號綁定服務尚未設定完成，請回 APP 稍後再試。",
            "member-link-not-configured",
            "member_link_not_configured",
            status=LineWebhookEventStatus.FAILED,
        )
    code = event.message_text.removeprefix("綁定").strip()
    if not code:
        return _terminal(LineWebhookEventStatus.IGNORED)
    attempt = db.scalar(
        select(LineLinkAttempt).where(
            LineLinkAttempt.token_hash == digest_opaque_token(code)
        )
    )
    link_token = attempt.line_link_token if attempt is not None else None
    if link_token is None:
        link_token = await client.issue_link_token(event.line_user_id)
    push = prepare_member_link_push(db, code, event.line_user_id, link_token, now)
    query = urlencode({"attempt_token": push.attempt_token})
    uri = f"{settings.line_public_base_url.rstrip('/')}/api/integrations/line/account-link?{query}"
    messages: list[dict[str, object]] = [
        {
            "type": "template",
            "altText": "連結團購帳號",
            "template": {
                "type": "buttons",
                "text": "請按下按鈕完成團購帳號連結。",
                "actions": [{"type": "uri", "label": "完成帳號連結", "uri": uri}],
            },
        }
    ]
    await client.push_messages(
        push.line_user_id,
        messages,
        retry_key_for_event(event.webhook_event_id, "member-link"),
    )
    return _terminal(LineWebhookEventStatus.SUCCEEDED)


def _account_link(
    db: Session,
    event: LineWebhookEvent,
    now: datetime,
) -> EventOutcome:
    if not event.line_user_id or not event.postback_data:
        return _terminal(LineWebhookEventStatus.IGNORED, "account_link_missing_data")
    try:
        payload = json.loads(event.postback_data)
    except (TypeError, ValueError):
        return _terminal(LineWebhookEventStatus.FAILED, "account_link_invalid_json")
    if not isinstance(payload, dict):
        return _terminal(LineWebhookEventStatus.FAILED, "account_link_invalid_payload")
    nonce = payload.get("nonce")
    result = payload.get("result")
    if not isinstance(nonce, str) or not isinstance(result, str):
        return _terminal(LineWebhookEventStatus.FAILED, "account_link_invalid_fields")
    complete_member_link(db, nonce, event.line_user_id, result, now)
    return _terminal(LineWebhookEventStatus.SUCCEEDED)


def _leave(db: Session, event: LineWebhookEvent, now: datetime) -> EventOutcome:
    if not event.line_group_id:
        return _terminal(LineWebhookEventStatus.IGNORED)
    binding = db.scalar(
        select(LineGroupBinding)
        .where(
            LineGroupBinding.line_group_id == event.line_group_id,
            LineGroupBinding.active.is_(True),
        )
        .with_for_update()
    )
    if binding is None:
        return _terminal(LineWebhookEventStatus.IGNORED)
    binding.active = False
    binding.unbound_at = now
    db.flush()
    return _terminal(LineWebhookEventStatus.SUCCEEDED)


class _OrderingContextError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(code)


def _ordering_context(
    db: Session,
    event: LineWebhookEvent,
    now: datetime,
) -> tuple[Group, GroupMember, list[MenuItem]]:
    if not event.line_group_id or not event.line_user_id:
        raise _OrderingContextError(
            "missing_source_identity", "無法確認你的 LINE 身分，請回 APP 點餐。"
        )
    binding = db.scalar(
        select(LineGroupBinding).where(
            LineGroupBinding.line_group_id == event.line_group_id,
            LineGroupBinding.active.is_(True),
        )
    )
    if binding is None:
        raise _OrderingContextError(
            "group_not_bound", "此 LINE 群組尚未綁定團購，請由團長先在 APP 完成綁定。"
        )
    group = db.get(Group, binding.group_id)
    if group is None:
        raise _OrderingContextError("group_missing", "找不到對應團購，請回 APP 查看。")
    if group.settled_at is not None:
        raise _OrderingContextError("group_settled", "此團已結案，請回 APP 查看訂單。")
    if group_service.is_past_cutoff(group.cutoff_at, now, group.closed_at):
        raise _OrderingContextError(
            "group_closed", "此團已截止點餐，請回 APP 查看訂單。"
        )
    member_link = db.scalar(
        select(LineMemberLink).where(
            LineMemberLink.group_id == group.id,
            LineMemberLink.line_user_id == event.line_user_id,
            LineMemberLink.unlinked_at.is_(None),
        )
    )
    if member_link is None:
        raise _OrderingContextError(
            "member_not_linked", "請先回 APP 綁定你的 LINE 帳號，再使用點餐功能。"
        )
    member = db.get(GroupMember, member_link.group_member_id)
    if member is None or member.group_id != group.id:
        raise _OrderingContextError(
            "member_missing", "找不到團員資料，請回 APP 重新加入或聯絡團長。"
        )
    menu_items = list(
        db.scalars(
            select(MenuItem)
            .join(Menu, Menu.id == MenuItem.menu_id)
            .where(
                Menu.group_id == group.id,
                Menu.status == MenuStatus.CONFIRMED,
            )
            .order_by(MenuItem.id)
        ).all()
    )
    if not menu_items:
        raise _OrderingContextError(
            "menu_not_confirmed", "此團尚無已確認菜單，請回 APP 查看。"
        )
    return group, member, menu_items


def _draft_context(
    db: Session,
    member: GroupMember,
    menu_items: list[MenuItem],
) -> list[IntentDraftItem]:
    order = find_active_order(db, member.id)
    if order is None:
        return []
    items_by_id = {item.id: item for item in menu_items}
    lines = db.scalars(
        select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.id)
    ).all()
    return [
        IntentDraftItem(
            menu_item_id=line.menu_item_id,
            name=items_by_id[line.menu_item_id].name,
            quantity=line.qty,
            options_note=line.options_note,
            status=order.status.value,
            subtotal_int=line.subtotal_int,
        )
        for line in lines
        if line.menu_item_id in items_by_id
    ]


async def _show_my_draft(
    event: LineWebhookEvent,
    client: LineMessagingClient,
    draft: list[IntentDraftItem],
) -> EventOutcome:
    if draft:
        lines = [
            f"{item.name} × {item.quantity}"
            + (f"（{item.options_note}）" if item.options_note else "")
            + f"：{item.subtotal_int} 元"
            for item in draft
        ]
        text = "你的目前訂單：\n" + "\n".join(lines)
        text += f"\n合計：{sum(item.subtotal_int for item in draft)} 元"
    else:
        text = "你目前沒有訂單品項。"
    await _reply_or_push(event, client, text, "my-draft")
    return _terminal(LineWebhookEventStatus.SUCCEEDED)


def _candidate_message(
    member: GroupMember,
    menu_item: MenuItem,
    candidate: PendingOrderAction,
    raw_token: str,
) -> dict[str, object]:
    def truncate_utf16(value: str, limit: int) -> str:
        used = 0
        result: list[str] = []
        for character in value:
            width = len(character.encode("utf-16-le")) // 2
            if used + width > limit - 1:
                return "".join(result) + "…"
            result.append(character)
            used += width
        return "".join(result)

    member_name = truncate_utf16(member.display_name, 16)
    item_name = truncate_utf16(menu_item.name, 40)
    note = truncate_utf16(candidate.options_note or "無", 36)
    text = (
        f"{member_name}：{item_name} × {candidate.quantity}\n"
        f"備註：{note}\n"
        f"單價：{candidate.unit_price_snapshot} 元／"
        f"合計：{candidate.unit_price_snapshot * candidate.quantity} 元"
    )
    text = truncate_utf16(text, 160)
    return {
        "type": "template",
        "altText": text,
        "template": {
            "type": "buttons",
            "text": text,
            "actions": [
                {
                    "type": "postback",
                    "label": "確認加入",
                    "data": f"candidate_confirm={raw_token}",
                },
                {
                    "type": "postback",
                    "label": "取消",
                    "data": f"candidate_cancel={raw_token}",
                },
            ],
        },
    }


async def _push_candidate(
    event: LineWebhookEvent,
    settings: Settings,
    client: LineMessagingClient,
    member: GroupMember,
    menu_item: MenuItem,
    candidate: PendingOrderAction,
) -> EventOutcome:
    if not settings.line_channel_secret or not event.line_group_id:
        return _terminal(LineWebhookEventStatus.FAILED, "candidate_push_not_configured")
    raw_token = derive_candidate_token(
        settings.line_channel_secret, event.webhook_event_id
    )
    message = _candidate_message(member, menu_item, candidate, raw_token)
    await client.push_messages(
        event.line_group_id,
        [message],
        retry_key_for_event(event.webhook_event_id, "candidate"),
    )
    return _terminal(LineWebhookEventStatus.SUCCEEDED)


async def _propose_candidate(
    db: Session,
    event: LineWebhookEvent,
    settings: Settings,
    client: LineMessagingClient,
    group: Group,
    member: GroupMember,
    menu_items: list[MenuItem],
    proposal: AddItemProposal,
    now: datetime,
) -> EventOutcome:
    if not settings.line_channel_secret or not event.line_group_id:
        return _terminal(LineWebhookEventStatus.FAILED, "candidate_not_configured")
    raw_token = derive_candidate_token(
        settings.line_channel_secret, event.webhook_event_id
    )
    candidate = db.scalar(
        select(PendingOrderAction).where(
            PendingOrderAction.webhook_event_id == event.id
        )
    )
    item_by_id = {item.id: item for item in menu_items}
    menu_item = item_by_id[proposal.menu_item_id]
    if candidate is None:
        candidate = PendingOrderAction(
            public_token_hash=digest_opaque_token(raw_token),
            webhook_event_id=event.id,
            group_id=group.id,
            group_member_id=member.id,
            menu_item_id=menu_item.id,
            quantity=proposal.quantity,
            options_note=proposal.options_note,
            unit_price_snapshot=menu_item.price_int,
            status=PendingOrderActionStatus.PENDING,
            expires_at=now + _CANDIDATE_TTL,
        )
        db.add(candidate)
        db.flush()
    return await _push_candidate(
        event,
        settings,
        client,
        member,
        menu_item,
        candidate,
    )


async def _ordering(
    db: Session,
    event: LineWebhookEvent,
    settings: Settings,
    client: LineMessagingClient,
    intent_client: OllamaOrderIntentClient,
    now: datetime,
    clock: Callable[[], datetime],
) -> EventOutcome:
    if not event.message_text:
        return _terminal(LineWebhookEventStatus.IGNORED, "missing_message_text")
    try:
        context = _ordering_context(db, event, now)
    except _OrderingContextError as exc:
        return await _feedback(
            event,
            client,
            exc.message,
            f"ordering-{exc.code}",
            exc.code,
        )
    group, member, menu_items = context
    existing = db.scalar(
        select(PendingOrderAction).where(
            PendingOrderAction.webhook_event_id == event.id
        )
    )
    if existing is not None:
        menu_item = next(
            (item for item in menu_items if item.id == existing.menu_item_id),
            None,
        )
        if (
            menu_item is None
            or existing.group_id != group.id
            or existing.group_member_id != member.id
            or existing.status is not PendingOrderActionStatus.PENDING
            or now >= existing.expires_at
        ):
            if (
                existing.status is PendingOrderActionStatus.PENDING
                and now >= existing.expires_at
            ):
                existing.status = PendingOrderActionStatus.EXPIRED
                db.flush()
            return await _feedback(
                event,
                client,
                "這次點餐候選已失效，請重新輸入 /點餐 加上完整菜名。",
                "candidate-invalid",
                "candidate_invalid_or_expired",
            )
        return await _push_candidate(
            event,
            settings,
            client,
            member,
            menu_item,
            existing,
        )
    draft = _draft_context(db, member, menu_items)
    call = await intent_client.infer(
        event.message_text.removeprefix("/點餐").strip(),
        [
            IntentMenuItem(id=item.id, name=item.name, price_int=item.price_int)
            for item in menu_items
        ],
        draft,
    )
    proposal = validate_intent_tool_calls(
        [call], allowed_menu_item_ids={item.id for item in menu_items}
    )
    if isinstance(proposal, GetMyDraftProposal):
        return await _show_my_draft(event, client, draft)
    assert isinstance(proposal, AddItemProposal)
    ensure_unambiguous_menu_selection(
        event.message_text.removeprefix("/點餐").strip(),
        selected_menu_item_id=proposal.menu_item_id,
        menu_item_names={item.id: item.name for item in menu_items},
    )
    return await _propose_candidate(
        db,
        event,
        settings,
        client,
        group,
        member,
        menu_items,
        proposal,
        clock(),
    )


def _parse_candidate_action(data: str | None) -> tuple[str, str] | None:
    if not data:
        return None
    for action, prefix in (
        ("confirm", "candidate_confirm="),
        ("cancel", "candidate_cancel="),
    ):
        if data.startswith(prefix) and len(data) > len(prefix):
            return action, data[len(prefix) :]
    return None


async def _candidate_action(
    db: Session,
    event: LineWebhookEvent,
    client: LineMessagingClient,
    now: datetime,
) -> EventOutcome:
    parsed = _parse_candidate_action(event.postback_data)
    if parsed is None or not event.line_group_id or not event.line_user_id:
        return await _feedback(
            event,
            client,
            "這個點餐按鈕無效，請重新輸入 /點餐。",
            "candidate-malformed",
            "candidate_action_malformed",
        )
    action, raw_token = parsed
    candidate = db.scalar(
        select(PendingOrderAction)
        .where(PendingOrderAction.public_token_hash == digest_opaque_token(raw_token))
        .with_for_update()
    )
    if candidate is None or candidate.status is not PendingOrderActionStatus.PENDING:
        return await _feedback(
            event,
            client,
            "這個點餐候選已處理或過期，請重新輸入 /點餐。",
            "candidate-terminal",
            "candidate_already_terminal",
        )
    binding = db.scalar(
        select(LineGroupBinding).where(
            LineGroupBinding.group_id == candidate.group_id,
            LineGroupBinding.line_group_id == event.line_group_id,
            LineGroupBinding.active.is_(True),
        )
    )
    link = db.scalar(
        select(LineMemberLink).where(
            LineMemberLink.group_id == candidate.group_id,
            LineMemberLink.group_member_id == candidate.group_member_id,
            LineMemberLink.line_user_id == event.line_user_id,
            LineMemberLink.unlinked_at.is_(None),
        )
    )
    if binding is None or link is None:
        return await _feedback(
            event,
            client,
            "無法確認此候選的身分，請回 APP 重新綁定後再試。",
            "candidate-scope",
            "candidate_scope_mismatch",
        )
    if now >= candidate.expires_at:
        ensure_candidate_transition(
            current=candidate.status,
            target=PendingOrderActionStatus.EXPIRED,
            expires_at=candidate.expires_at,
            now=now,
        )
        candidate.status = PendingOrderActionStatus.EXPIRED
        db.flush()
        return await _feedback(
            event,
            client,
            "這個點餐候選已過期，請重新輸入 /點餐。",
            "candidate-expired",
            "candidate_expired",
        )
    target = (
        PendingOrderActionStatus.CONFIRMED
        if action == "confirm"
        else PendingOrderActionStatus.CANCELLED
    )
    ensure_candidate_transition(
        current=candidate.status,
        target=target,
        expires_at=candidate.expires_at,
        now=now,
    )
    if target is PendingOrderActionStatus.CONFIRMED:
        try:
            with db.begin_nested():
                member = db.scalar(
                    select(GroupMember)
                    .where(GroupMember.id == candidate.group_member_id)
                    .with_for_update()
                )
                group = db.get(Group, candidate.group_id)
                if member is None or group is None:
                    return _terminal(
                        LineWebhookEventStatus.FAILED,
                        "candidate_owner_missing",
                    )
                add_item_to_member_draft(
                    db,
                    group,
                    member,
                    candidate.menu_item_id,
                    candidate.quantity,
                    candidate.options_note,
                    now,
                )
                candidate.confirmed_at = now
                candidate.status = target
                db.flush()
        except OrderDraftError as exc:
            return await _feedback(
                event,
                client,
                "目前無法加入草稿，請回 APP 查看團購狀態。",
                "candidate-order-rejected",
                f"order_{exc.code}",
            )
    else:
        candidate.status = target
        db.flush()
    await _reply_or_push(
        event,
        client,
        "已加入你的草稿。" if action == "confirm" else "已取消此候選。",
        f"candidate-{action}",
    )
    return _terminal(LineWebhookEventStatus.SUCCEEDED)


async def process_line_event(
    db: Session,
    event: LineWebhookEvent,
    settings: Settings,
    line_client: LineMessagingClient,
    intent_client: OllamaOrderIntentClient,
    now: datetime,
    *,
    clock: Callable[[], datetime] | None = None,
) -> EventOutcome:
    """Process one claimed event without committing the caller's transaction."""

    try:
        if event.event_type == "leave":
            return _leave(db, event, now)
        if event.event_type == "accountLink":
            return _account_link(db, event, now)
        if event.event_type == "postback":
            return await _candidate_action(db, event, line_client, now)
        if event.event_type != "message" or not event.message_text:
            return _terminal(LineWebhookEventStatus.IGNORED)
        if event.source_type == "group" and event.message_text.startswith("/綁定"):
            return await _group_binding(db, event, line_client, now)
        if event.source_type == "user" and event.message_text.startswith("綁定"):
            return await _private_binding(db, event, settings, line_client, now)
        if event.source_type == "group":
            return await _ordering(
                db,
                event,
                settings,
                line_client,
                intent_client,
                now,
                clock or (lambda: now),
            )
        return _terminal(LineWebhookEventStatus.IGNORED)
    except LineMessagingError as exc:
        code = f"line_{exc.operation}_failed"
        return (
            _retry(code)
            if exc.retryable
            else _terminal(LineWebhookEventStatus.FAILED, code)
        )
    except OrderIntentUnavailable as exc:
        if exc.retryable:
            return _retry("order_intent_unavailable")
        return await _feedback(
            event,
            line_client,
            "點餐辨識服務目前無法使用，請回 APP 點餐。",
            "order-intent-unavailable",
            "order_intent_unavailable_permanent",
            status=LineWebhookEventStatus.FAILED,
        )
    except (OrderIntentInvalidResponse, ToolCallRuleError) as exc:
        code = (
            f"tool_{exc.code}"
            if isinstance(exc, ToolCallRuleError)
            else "order_intent_invalid"
        )
        return await _feedback(
            event,
            line_client,
            "無法辨識點餐內容，請用 /點餐 加上完整菜名，或回 APP 點餐。",
            "order-intent-invalid",
            code,
        )
    except LineBindingRuleError as exc:
        return await _feedback(
            event,
            line_client,
            "綁定資料已失效，請回 APP 重新產生綁定指示。",
            "binding-rejected",
            f"binding_{exc.code}",
        )
    except CandidateRuleError as exc:
        return await _feedback(
            event,
            line_client,
            "這個點餐候選已失效，請重新輸入 /點餐。",
            "candidate-rejected",
            f"candidate_{exc.code}",
        )
    except OrderDraftError as exc:
        return await _feedback(
            event,
            line_client,
            "目前無法更新草稿，請回 APP 查看團購狀態。",
            "order-rejected",
            f"order_{exc.code}",
        )


__all__ = ["EventOutcome", "process_line_event"]
