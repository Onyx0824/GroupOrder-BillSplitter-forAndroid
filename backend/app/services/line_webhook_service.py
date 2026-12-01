"""Pure validation and event-filtering rules for LINE webhooks."""

import base64
import enum
import hashlib
import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class InboxEventInput:
    """Minimal, storage-ready fields extracted from one supported event."""

    webhook_event_id: str
    event_type: str
    source_type: str
    line_group_id: str | None
    line_user_id: str | None
    reply_token: str | None
    message_text: str | None
    postback_data: str | None
    occurred_at: datetime
    is_redelivery: bool
    ignored: bool


def extract_inbox_events(payload: object) -> list[InboxEventInput]:
    """Return normalized supported webhook events."""
    if not isinstance(payload, Mapping):
        return []
    events = payload.get("events")
    if not isinstance(events, list):
        return []

    results: list[InboxEventInput] = []
    for event in events:
        normalized = _extract_inbox_event(event)
        if normalized is not None:
            results.append(normalized)
    return results


def _extract_inbox_event(event: object) -> InboxEventInput | None:
    if not isinstance(event, Mapping):
        return None
    webhook_event_id = _non_empty_string(event.get("webhookEventId"))
    event_type = _non_empty_string(event.get("type"))
    timestamp = event.get("timestamp")
    source = event.get("source")
    if (
        webhook_event_id is None
        or event_type is None
        or not isinstance(timestamp, int)
        or isinstance(timestamp, bool)
        or timestamp < 0
        or not isinstance(source, Mapping)
    ):
        return None

    source_type = _non_empty_string(source.get("type"))
    if source_type not in {"group", "user"}:
        return None
    line_group_id = (
        _non_empty_string(source.get("groupId")) if source_type == "group" else None
    )
    line_user_id = _non_empty_string(source.get("userId"))
    reply_token = _non_empty_string(event.get("replyToken"))
    try:
        occurred_at = datetime.fromtimestamp(timestamp / 1000, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None
    delivery_context = event.get("deliveryContext")
    is_redelivery = (
        isinstance(delivery_context, Mapping)
        and delivery_context.get("isRedelivery") is True
    )

    message_text: str | None = None
    postback_data: str | None = None
    ignored = False
    if event_type == "message":
        message = event.get("message")
        if not isinstance(message, Mapping) or message.get("type") != "text":
            return None
        raw_text = message.get("text")
        if not isinstance(raw_text, str):
            return None
        if not _is_explicit_message_trigger(event, message, source_type):
            if source_type != "group":
                return None
            ignored = True
            reply_token = None
        else:
            message_text = (
                _without_self_mentions(raw_text, message)
                if source_type == "group" and _has_self_mention(message)
                else raw_text.strip()
            )
    elif event_type == "postback":
        postback = event.get("postback")
        if not isinstance(postback, Mapping):
            return None
        postback_data = _non_empty_string(postback.get("data"))
        if postback_data is None:
            return None
    elif event_type == "accountLink":
        link = event.get("link")
        if source_type != "user" or not isinstance(link, Mapping):
            return None
        result = _non_empty_string(link.get("result"))
        nonce = _non_empty_string(link.get("nonce"))
        if result is None or nonce is None:
            return None
        postback_data = json.dumps(
            {"result": result, "nonce": nonce},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    elif event_type == "leave":
        if source_type != "group" or line_group_id is None:
            return None
    else:
        return None

    return InboxEventInput(
        webhook_event_id=webhook_event_id,
        event_type=event_type,
        source_type=source_type,
        line_group_id=line_group_id,
        line_user_id=line_user_id,
        reply_token=reply_token,
        message_text=message_text,
        postback_data=postback_data,
        occurred_at=occurred_at,
        is_redelivery=is_redelivery,
        ignored=ignored,
    )


def _is_explicit_message_trigger(
    event: Mapping[str, Any],
    message: Mapping[str, Any],
    source_type: str,
) -> bool:
    text = message.get("text")
    if not isinstance(text, str):
        return False
    stripped = text.strip()
    if source_type == "user":
        return stripped.startswith("綁定 ")
    return stripped.startswith(("/點餐", "/綁定 ")) or _has_self_mention(message)


class LineMessageAction(str, enum.Enum):
    """Supported text-message intents before any LLM call."""

    ORDER = "ORDER"
    GROUP_BINDING = "GROUP_BINDING"
    MEMBER_BINDING = "MEMBER_BINDING"


@dataclass(frozen=True)
class LineMessageTrigger:
    """Minimal server-controlled context for one eligible LINE message."""

    action: LineMessageAction
    text: str
    line_user_id: str | None
    line_group_id: str | None


def verify_signature(body: bytes, signature: str, channel_secret: str) -> bool:
    """Return whether ``signature`` authenticates the exact raw ``body``."""
    if not signature or not channel_secret:
        return False

    digest = hmac.new(channel_secret.encode("utf-8"), body, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(expected, signature)


def _has_self_mention(message: Mapping[str, Any]) -> bool:
    mention = message.get("mention")
    if not isinstance(mention, Mapping):
        return False

    mentionees = mention.get("mentionees")
    if not isinstance(mentionees, list):
        return False

    return any(
        isinstance(mentionee, Mapping) and mentionee.get("isSelf") is True
        for mentionee in mentionees
    )


def _non_empty_string(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _without_self_mentions(text: str, message: Mapping[str, Any]) -> str:
    mention = message.get("mention")
    if not isinstance(mention, Mapping):
        return text.strip()
    mentionees = mention.get("mentionees")
    if not isinstance(mentionees, list):
        return text.strip()

    def python_index(utf16_offset: int) -> int | None:
        encoded = text.encode("utf-16-le")
        byte_offset = utf16_offset * 2
        if byte_offset > len(encoded):
            return None
        try:
            return len(encoded[:byte_offset].decode("utf-16-le"))
        except UnicodeDecodeError:
            return None

    ranges: list[tuple[int, int]] = []
    for mentionee in mentionees:
        if not isinstance(mentionee, Mapping) or mentionee.get("isSelf") is not True:
            continue
        index = mentionee.get("index")
        length = mentionee.get("length")
        if (
            isinstance(index, int)
            and not isinstance(index, bool)
            and isinstance(length, int)
            and not isinstance(length, bool)
            and index >= 0
            and length > 0
        ):
            start = python_index(index)
            end = python_index(index + length)
            if start is not None and end is not None and end > start:
                ranges.append((start, end - start))

    result = text
    for index, length in sorted(ranges, reverse=True):
        result = result[:index] + result[index + length :]
    return result.strip()


def classify_message_event(event: Mapping[str, Any]) -> LineMessageTrigger | None:
    """Classify only explicit binding/order triggers; ordinary chat is ignored."""
    if event.get("type") != "message":
        return None
    message = event.get("message")
    source = event.get("source")
    if not isinstance(message, Mapping) or message.get("type") != "text":
        return None
    if not isinstance(source, Mapping):
        return None

    text_value = message.get("text")
    if not isinstance(text_value, str):
        return None
    text = text_value.strip()
    source_type = source.get("type")
    line_user_id = _non_empty_string(source.get("userId"))

    if source_type == "user":
        if line_user_id is None or not text.startswith("綁定 "):
            return None
        code = text.removeprefix("綁定 ").strip()
        if not code:
            return None
        return LineMessageTrigger(
            action=LineMessageAction.MEMBER_BINDING,
            text=code,
            line_user_id=line_user_id,
            line_group_id=None,
        )

    if source_type != "group":
        return None
    line_group_id = _non_empty_string(source.get("groupId"))
    if line_group_id is None:
        return None

    if text.startswith("/綁定 "):
        code = text.removeprefix("/綁定 ").strip()
        if not code:
            return None
        return LineMessageTrigger(
            action=LineMessageAction.GROUP_BINDING,
            text=code,
            line_user_id=line_user_id,
            line_group_id=line_group_id,
        )

    if line_user_id is None:
        return None
    if text.startswith("/點餐"):
        order_text = text.removeprefix("/點餐").strip()
    elif _has_self_mention(message):
        order_text = _without_self_mentions(text_value, message)
    else:
        return None
    return LineMessageTrigger(
        action=LineMessageAction.ORDER,
        text=order_text,
        line_user_id=line_user_id,
        line_group_id=line_group_id,
    )
