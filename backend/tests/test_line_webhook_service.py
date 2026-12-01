import base64
import hashlib
import hmac
from datetime import UTC, datetime
from typing import Any

import pytest

from app.services.line_webhook_service import (
    InboxEventInput,
    LineMessageAction,
    classify_message_event,
    extract_inbox_events,
    verify_signature,
)

CHANNEL_SECRET = "test-channel-secret"
RAW_BODY = b'{"destination":"U_TEST","events":[]}'


def _line_signature(body: bytes = RAW_BODY, secret: str = CHANNEL_SECRET) -> str:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def test_verify_signature_accepts_exact_raw_body() -> None:
    assert verify_signature(RAW_BODY, _line_signature(), CHANNEL_SECRET) is True


def test_verify_signature_rejects_mutated_raw_body() -> None:
    assert (
        verify_signature(
            b'{"destination": "U_TEST", "events": []}',
            _line_signature(),
            CHANNEL_SECRET,
        )
        is False
    )


def test_verify_signature_rejects_malformed_signature() -> None:
    assert verify_signature(RAW_BODY, "not-base64!", CHANNEL_SECRET) is False


def test_verify_signature_rejects_blank_signature_or_secret() -> None:
    assert verify_signature(RAW_BODY, "", CHANNEL_SECRET) is False
    assert verify_signature(RAW_BODY, _line_signature(), "") is False


def _text_event(
    text: str,
    *,
    source_type: str = "user",
    reply_token: str | None = "reply-token",
    event_id: str | None = "event-id",
    mention: object | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {"type": "text", "text": text}
    if mention is not None:
        message["mention"] = mention

    source: dict[str, Any] = {"type": source_type}
    if source_type == "group":
        source.update({"groupId": "C_GROUP", "userId": "U_MEMBER"})
    elif source_type == "user":
        source["userId"] = "U_MEMBER"

    event: dict[str, Any] = {
        "type": "message",
        "source": source,
        "message": message,
    }
    if reply_token is not None:
        event["replyToken"] = reply_token
    if event_id is not None:
        event["webhookEventId"] = event_id
    return event


def test_classify_message_event_accepts_group_order_command() -> None:
    trigger = classify_message_event(
        _text_event("/點餐  我要一杯紅茶", source_type="group")
    )

    assert trigger is not None
    assert trigger.action is LineMessageAction.ORDER
    assert trigger.text == "我要一杯紅茶"
    assert trigger.line_group_id == "C_GROUP"
    assert trigger.line_user_id == "U_MEMBER"


def test_classify_message_event_removes_self_mention_from_order_text() -> None:
    trigger = classify_message_event(
        _text_event(
            "@Bot 我要紅茶",
            source_type="group",
            mention={
                "mentionees": [
                    {"type": "user", "isSelf": True, "index": 0, "length": 4}
                ]
            },
        )
    )

    assert trigger is not None
    assert trigger.action is LineMessageAction.ORDER
    assert trigger.text == "我要紅茶"


def test_classify_message_event_uses_utf16_offsets_after_emoji() -> None:
    trigger = classify_message_event(
        _text_event(
            "🍱 @Bot 我要紅茶",
            source_type="group",
            mention={
                "mentionees": [
                    {"type": "user", "isSelf": True, "index": 3, "length": 4}
                ]
            },
        )
    )

    assert trigger is not None
    assert trigger.text == "🍱  我要紅茶"


def test_classify_message_event_accepts_group_binding_without_user_id() -> None:
    event = _text_event("/綁定 ABC123", source_type="group")
    source = event["source"]
    assert isinstance(source, dict)
    source.pop("userId")

    trigger = classify_message_event(event)

    assert trigger is not None
    assert trigger.action is LineMessageAction.GROUP_BINDING
    assert trigger.text == "ABC123"


def test_classify_message_event_accepts_private_member_binding() -> None:
    trigger = classify_message_event(_text_event("綁定 XYZ789"))

    assert trigger is not None
    assert trigger.action is LineMessageAction.MEMBER_BINDING
    assert trigger.text == "XYZ789"
    assert trigger.line_user_id == "U_MEMBER"
    assert trigger.line_group_id is None


@pytest.mark.parametrize(
    "event",
    [
        _text_event("群組一般聊天", source_type="group"),
        _text_event("/點餐 私訊不開放"),
        _text_event("一般私訊"),
        _text_event("/點餐 room 不支援", source_type="room"),
        {"type": "message", "source": {"type": "group"}, "message": {"type": "image"}},
        _text_event(
            "壞掉的 mention",
            source_type="group",
            mention={"mentionees": "not-a-list"},
        ),
    ],
)
def test_classify_message_event_ignores_non_triggering_messages(
    event: dict[str, Any],
) -> None:
    assert classify_message_event(event) is None


def test_classify_message_event_requires_user_id_for_group_order() -> None:
    event = _text_event("/點餐 紅茶", source_type="group")
    source = event["source"]
    assert isinstance(source, dict)
    source.pop("userId")

    assert classify_message_event(event) is None


def test_extract_inbox_events_normalizes_triggered_message() -> None:
    event = _text_event("/點餐 紅茶", source_type="group")
    event["timestamp"] = 1_760_173_200_000
    event["deliveryContext"] = {"isRedelivery": True}

    assert extract_inbox_events({"events": [event]}) == [
        InboxEventInput(
            webhook_event_id="event-id",
            event_type="message",
            source_type="group",
            line_group_id="C_GROUP",
            line_user_id="U_MEMBER",
            reply_token="reply-token",
            message_text="/點餐 紅茶",
            postback_data=None,
            occurred_at=datetime(2025, 10, 11, 9, 0, tzinfo=UTC),
            is_redelivery=True,
            ignored=False,
        )
    ]


def test_extract_inbox_events_removes_self_mention_before_persisting() -> None:
    event = _text_event(
        "@Bot 我要紅茶",
        source_type="group",
        mention={
            "mentionees": [{"type": "user", "isSelf": True, "index": 0, "length": 4}]
        },
    )
    event["timestamp"] = 1_760_173_200_000

    [result] = extract_inbox_events({"events": [event]})

    assert result.message_text == "我要紅茶"


def test_extract_inbox_events_strips_ordinary_group_chat() -> None:
    event = _text_event("不應保存的群聊", source_type="group")
    event["timestamp"] = 1_760_173_200_000

    [result] = extract_inbox_events({"events": [event]})

    assert result.ignored is True
    assert result.message_text is None
    assert result.reply_token is None


def test_extract_inbox_events_keeps_trigger_with_missing_source_ids() -> None:
    event = _text_event("/點餐 紅茶", source_type="group")
    event["timestamp"] = 1_760_173_200_000
    source = event["source"]
    assert isinstance(source, dict)
    source.pop("groupId")
    source.pop("userId")

    [result] = extract_inbox_events({"events": [event]})

    assert result.ignored is False
    assert result.line_group_id is None
    assert result.line_user_id is None
    assert result.message_text == "/點餐 紅茶"


def test_extract_inbox_events_keeps_minimal_postback_account_link_and_leave() -> None:
    payload = {
        "events": [
            {
                "type": "postback",
                "webhookEventId": "postback-id",
                "timestamp": 1_760_173_200_000,
                "source": {
                    "type": "group",
                    "groupId": "C_GROUP",
                    "userId": "U_MEMBER",
                },
                "replyToken": "postback-reply",
                "postback": {"data": "candidate=opaque"},
            },
            {
                "type": "accountLink",
                "webhookEventId": "link-id",
                "timestamp": 1_760_173_200_000,
                "source": {"type": "user", "userId": "U_MEMBER"},
                "link": {"result": "ok", "nonce": "opaque-nonce"},
            },
            {
                "type": "leave",
                "webhookEventId": "leave-id",
                "timestamp": 1_760_173_200_000,
                "deliveryContext": {"isRedelivery": True},
                "source": {"type": "group", "groupId": "C_GROUP"},
            },
        ]
    }

    postback, account_link, leave = extract_inbox_events(payload)

    assert postback.postback_data == "candidate=opaque"
    assert postback.reply_token == "postback-reply"
    assert account_link.postback_data == ('{"result":"ok","nonce":"opaque-nonce"}')
    assert leave.line_group_id == "C_GROUP"
    assert leave.line_user_id is None
    assert leave.is_redelivery is True


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"events": "not-a-list"},
        {"events": [{"type": "message"}]},
        {
            "events": [
                {
                    "type": "message",
                    "webhookEventId": "",
                    "timestamp": 1_760_173_200_000,
                    "source": {"type": "group", "groupId": "C_GROUP"},
                    "message": {"type": "text", "text": "/點餐 紅茶"},
                }
            ]
        },
        {
            "events": [
                {
                    "type": "message",
                    "webhookEventId": "overflow-time",
                    "timestamp": 10**30,
                    "source": {"type": "group", "groupId": "C_GROUP"},
                    "message": {"type": "text", "text": "/點餐 紅茶"},
                }
            ]
        },
        {
            "events": [
                {
                    "type": "follow",
                    "webhookEventId": "follow-id",
                    "timestamp": 1_760_173_200_000,
                    "source": {"type": "user", "userId": "U_MEMBER"},
                }
            ]
        },
    ],
)
def test_extract_inbox_events_ignores_malformed_or_unsupported_payloads(
    payload: object,
) -> None:
    assert extract_inbox_events(payload) == []
