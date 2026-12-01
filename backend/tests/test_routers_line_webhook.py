import json
from collections.abc import Generator
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.main import app
from app.models.line import LineWebhookEvent, LineWebhookEventStatus
from app.routers import line_webhook

CHANNEL_SECRET = "test-channel-secret"
WEBHOOK_PATH = "/api/integrations/line/webhook"
EVENT_TIME_MS = 1_760_173_200_000


def _signature(body: bytes, secret: str = CHANNEL_SECRET) -> str:
    import base64
    import hashlib
    import hmac

    digest = hmac.new(secret.encode(), body, hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


@pytest.fixture
def webhook_client(client: TestClient) -> Generator[TestClient, None, None]:
    app.dependency_overrides[get_settings] = lambda: Settings(
        line_channel_secret=CHANNEL_SECRET,
        line_channel_access_token=None,
    )
    yield client
    app.dependency_overrides.pop(get_settings, None)


def _post_signed(
    client: TestClient,
    body: bytes,
    *,
    signature: str | None = None,
) -> httpx.Response:
    headers = {"Content-Type": "application/json"}
    if signature is not None:
        headers["X-Line-Signature"] = signature
    return client.post(WEBHOOK_PATH, content=body, headers=headers)


def _post_payload(client: TestClient, payload: object) -> httpx.Response:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    return _post_signed(client, body, signature=_signature(body))


def _message_event(
    text: str,
    *,
    event_id: str = "event-message",
    source: dict[str, object] | None = None,
    redelivery: bool = False,
) -> dict[str, object]:
    return {
        "type": "message",
        "webhookEventId": event_id,
        "timestamp": EVENT_TIME_MS,
        "deliveryContext": {"isRedelivery": redelivery},
        "source": source
        or {"type": "group", "groupId": "C_GROUP", "userId": "U_MEMBER"},
        "replyToken": "reply-token",
        "message": {"type": "text", "text": text},
    }


def _events(db_session: Session) -> list[LineWebhookEvent]:
    statement = select(LineWebhookEvent).order_by(LineWebhookEvent.id)
    return list(db_session.scalars(statement))


def test_signed_order_event_creates_pending_inbox_without_outbound_client(
    webhook_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        line_webhook,
        "LineMessagingClient",
        lambda *_args, **_kwargs: pytest.fail(
            "webhook must not create outbound client"
        ),
        raising=False,
    )

    response = _post_payload(
        webhook_client,
        {"events": [_message_event("/點餐 一杯紅茶", redelivery=True)]},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    [event] = _events(db_session)
    assert event.webhook_event_id == "event-message"
    assert event.event_type == "message"
    assert event.source_type == "group"
    assert event.line_group_id == "C_GROUP"
    assert event.line_user_id == "U_MEMBER"
    assert event.reply_token == "reply-token"
    assert event.message_text == "/點餐 一杯紅茶"
    assert event.occurred_at == datetime(2025, 10, 11, 9, 0, tzinfo=UTC)
    assert event.is_redelivery is True
    assert event.status is LineWebhookEventStatus.PENDING


def test_duplicate_valid_event_is_successfully_deduplicated(
    webhook_client: TestClient,
    db_session: Session,
) -> None:
    payload = {"events": [_message_event("/點餐 紅茶")]}

    first = _post_payload(webhook_client, payload)
    second = _post_payload(webhook_client, payload)

    assert first.status_code == second.status_code == 200
    assert len(_events(db_session)) == 1


def test_duplicate_inside_batch_does_not_discard_other_events(
    webhook_client: TestClient,
    db_session: Session,
) -> None:
    duplicate = _message_event("/點餐 紅茶", event_id="duplicate")
    other = _message_event("/點餐 綠茶", event_id="other")

    response = _post_payload(
        webhook_client,
        {"events": [duplicate, duplicate, other]},
    )

    assert response.status_code == 200
    assert [event.webhook_event_id for event in _events(db_session)] == [
        "duplicate",
        "other",
    ]


def test_ordinary_group_chat_is_ignored_without_storing_sensitive_fields(
    webhook_client: TestClient,
    db_session: Session,
) -> None:
    response = _post_payload(
        webhook_client,
        {"events": [_message_event("不該保存的一般聊天")]},
    )

    assert response.status_code == 200
    [event] = _events(db_session)
    assert event.status is LineWebhookEventStatus.IGNORED
    assert event.message_text is None
    assert event.reply_token is None


def test_special_events_map_minimal_fields_to_inbox(
    webhook_client: TestClient,
    db_session: Session,
) -> None:
    events: list[dict[str, object]] = [
        {
            "type": "accountLink",
            "webhookEventId": "event-link",
            "timestamp": EVENT_TIME_MS,
            "source": {"type": "user", "userId": "U_MEMBER"},
            "link": {"result": "ok", "nonce": "opaque-nonce"},
        },
        {
            "type": "postback",
            "webhookEventId": "event-postback",
            "timestamp": EVENT_TIME_MS,
            "source": {
                "type": "group",
                "groupId": "C_GROUP",
                "userId": "U_MEMBER",
            },
            "replyToken": "postback-reply",
            "postback": {"data": "candidate=opaque"},
        },
        {
            "type": "leave",
            "webhookEventId": "event-leave",
            "timestamp": EVENT_TIME_MS,
            "source": {"type": "group", "groupId": "C_GROUP"},
        },
    ]

    response = _post_payload(webhook_client, {"events": events})

    assert response.status_code == 200
    link, postback, leave = _events(db_session)
    assert link.postback_data == '{"result":"ok","nonce":"opaque-nonce"}'
    assert link.line_user_id == "U_MEMBER"
    assert postback.postback_data == "candidate=opaque"
    assert postback.reply_token == "postback-reply"
    assert leave.line_group_id == "C_GROUP"
    assert leave.line_user_id is None


@pytest.mark.parametrize(
    "event",
    [
        {"type": "message", "timestamp": EVENT_TIME_MS},
        _message_event("/點餐 紅茶", event_id=""),
        {"type": "follow", "webhookEventId": "event-follow"},
    ],
)
def test_incomplete_or_unsupported_events_are_not_persisted(
    webhook_client: TestClient,
    db_session: Session,
    event: dict[str, object],
) -> None:
    response = _post_payload(webhook_client, {"events": [event]})

    assert response.status_code == 200
    assert _events(db_session) == []


def test_signed_empty_events_remain_successful(webhook_client: TestClient) -> None:
    response = _post_payload(webhook_client, {"events": []})

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_signature_covers_exact_raw_bytes(webhook_client: TestClient) -> None:
    signed_body = b'{"events":[]}'
    changed_body = b'{"events": []}'

    response = _post_signed(
        webhook_client,
        changed_body,
        signature=_signature(signed_body),
    )

    assert response.status_code == 400


def test_webhook_rejects_missing_signature(webhook_client: TestClient) -> None:
    assert _post_signed(webhook_client, b'{"events":[]}').status_code == 400


def test_webhook_rejects_signed_malformed_json(
    webhook_client: TestClient,
) -> None:
    body = b'{"events":'

    response = _post_signed(webhook_client, body, signature=_signature(body))

    assert response.status_code == 400
    assert "events" not in response.text


def test_webhook_returns_503_when_channel_secret_is_missing(
    client: TestClient,
) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(line_channel_secret=None)
    try:
        response = _post_signed(client, b'{"events":[]}', signature="anything")
    finally:
        app.dependency_overrides.pop(get_settings, None)

    assert response.status_code == 503


def test_unexpected_database_failure_is_not_acknowledged(
    webhook_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_commit() -> None:
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(db_session, "commit", fail_commit)

    with pytest.raises(RuntimeError, match="database unavailable"):
        _post_payload(
            webhook_client,
            {"events": [_message_event("/點餐 紅茶")]},
        )
