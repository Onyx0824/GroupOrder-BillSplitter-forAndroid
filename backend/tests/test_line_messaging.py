"""Outbound LINE Messaging API contracts and sanitized failures."""

import json
from uuid import UUID

import httpx
import pytest

from app.integrations.line_messaging import LineMessagingClient, LineMessagingError

ACCESS_TOKEN = "sensitive-channel-access-token"
LINE_USER_ID = "U1234567890"
LINK_TOKEN = "sensitive-link-token"
RECIPIENT = "Csensitive-group-id"
RETRY_KEY = UUID("12345678-1234-5678-1234-567812345678")
MESSAGES: list[dict[str, object]] = [
    {
        "type": "text",
        "text": "敏感候選文字",
    }
]


def _assert_sanitized(error: LineMessagingError, *secrets: str) -> None:
    rendered = str(error)
    for secret in secrets:
        assert secret not in rendered
    assert error.__cause__ is None


@pytest.mark.anyio
async def test_issue_link_token_posts_to_user_endpoint_and_returns_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url == ("https://api.line.me/v2/bot/user/U1234567890/linkToken")
        assert request.headers["authorization"] == f"Bearer {ACCESS_TOKEN}"
        assert request.content == b""
        assert set(request.extensions["timeout"].values()) == {5.0}
        return httpx.Response(200, json={"linkToken": LINK_TOKEN}, request=request)

    client = LineMessagingClient(ACCESS_TOKEN, transport=httpx.MockTransport(handler))

    assert await client.issue_link_token(LINE_USER_ID) == LINK_TOKEN


@pytest.mark.anyio
@pytest.mark.parametrize("payload", [{}, {"linkToken": 123}, []])
async def test_issue_link_token_rejects_malformed_success_json(
    payload: object,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload, request=request)

    client = LineMessagingClient(ACCESS_TOKEN, transport=httpx.MockTransport(handler))

    with pytest.raises(LineMessagingError) as captured:
        await client.issue_link_token(LINE_USER_ID)

    assert captured.value.operation == "issue_link_token"
    assert captured.value.status_code == 200
    assert captured.value.retryable is True
    _assert_sanitized(captured.value, ACCESS_TOKEN, LINE_USER_ID, LINK_TOKEN)


@pytest.mark.anyio
async def test_push_messages_posts_recipient_messages_and_retry_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url == "https://api.line.me/v2/bot/message/push"
        assert request.headers["authorization"] == f"Bearer {ACCESS_TOKEN}"
        assert request.headers["x-line-retry-key"] == str(RETRY_KEY)
        assert json.loads(request.content) == {
            "to": RECIPIENT,
            "messages": MESSAGES,
        }
        return httpx.Response(202, request=request)

    client = LineMessagingClient(ACCESS_TOKEN, transport=httpx.MockTransport(handler))

    await client.push_messages(RECIPIENT, MESSAGES, RETRY_KEY)


@pytest.mark.anyio
async def test_push_messages_treats_retry_key_conflict_as_accepted() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-line-retry-key"] == str(RETRY_KEY)
        return httpx.Response(
            409,
            text="sensitive upstream conflict body",
            request=request,
        )

    client = LineMessagingClient(ACCESS_TOKEN, transport=httpx.MockTransport(handler))

    await client.push_messages(RECIPIENT, MESSAGES, RETRY_KEY)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status_code", "retryable"),
    [(400, False), (408, True), (429, True), (500, True), (503, True)],
)
async def test_push_messages_classifies_http_failures(
    status_code: int,
    retryable: bool,
) -> None:
    upstream_body = "sensitive upstream body"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, text=upstream_body, request=request)

    client = LineMessagingClient(ACCESS_TOKEN, transport=httpx.MockTransport(handler))

    with pytest.raises(LineMessagingError) as captured:
        await client.push_messages(RECIPIENT, MESSAGES, RETRY_KEY)

    assert captured.value.operation == "push_messages"
    assert captured.value.status_code == status_code
    assert captured.value.retryable is retryable
    _assert_sanitized(
        captured.value,
        ACCESS_TOKEN,
        RECIPIENT,
        str(RETRY_KEY),
        "敏感候選文字",
        upstream_body,
    )


@pytest.mark.anyio
async def test_push_messages_classifies_network_failure_as_retryable() -> None:
    network_detail = "sensitive network detail"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(network_detail, request=request)

    client = LineMessagingClient(ACCESS_TOKEN, transport=httpx.MockTransport(handler))

    with pytest.raises(LineMessagingError) as captured:
        await client.push_messages(RECIPIENT, MESSAGES, RETRY_KEY)

    assert captured.value.operation == "push_messages"
    assert captured.value.status_code is None
    assert captured.value.retryable is True
    _assert_sanitized(
        captured.value,
        ACCESS_TOKEN,
        RECIPIENT,
        str(RETRY_KEY),
        "敏感候選文字",
        network_detail,
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status_code", "retryable"),
    [(400, False), (429, True), (503, True)],
)
async def test_issue_link_token_classifies_and_sanitizes_http_failures(
    status_code: int,
    retryable: bool,
) -> None:
    upstream_body = "sensitive upstream body"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, text=upstream_body, request=request)

    client = LineMessagingClient(ACCESS_TOKEN, transport=httpx.MockTransport(handler))

    with pytest.raises(LineMessagingError) as captured:
        await client.issue_link_token(LINE_USER_ID)

    assert captured.value.operation == "issue_link_token"
    assert captured.value.status_code == status_code
    assert captured.value.retryable is retryable
    _assert_sanitized(
        captured.value,
        ACCESS_TOKEN,
        LINE_USER_ID,
        upstream_body,
    )
