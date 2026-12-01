"""Minimal outbound client for the LINE Messaging API."""

from collections.abc import Collection
from urllib.parse import quote
from uuid import UUID

import httpx

LINE_REPLY_URL = "https://api.line.me/v2/bot/message/reply"
LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"
LINE_USER_URL = "https://api.line.me/v2/bot/user"
LINE_REQUEST_TIMEOUT_SECONDS = 5.0


class LineMessagingError(RuntimeError):
    """A sanitized LINE Messaging API failure."""

    def __init__(
        self,
        operation: str = "reply_text",
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        self.operation = operation
        self.status_code = status_code
        self.retryable = retryable
        super().__init__(f"LINE Messaging API {operation} request failed")


class LineMessagingClient:
    """Call LINE messaging endpoints without exposing sensitive values."""

    def __init__(
        self,
        channel_access_token: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._channel_access_token = channel_access_token
        self._transport = transport

    async def _post(
        self,
        operation: str,
        url: str,
        *,
        payload: object | None = None,
        extra_headers: dict[str, str] | None = None,
        accepted_statuses: Collection[int] = (),
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._channel_access_token}"}
        if extra_headers:
            headers.update(extra_headers)

        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=LINE_REQUEST_TIMEOUT_SECONDS,
            ) as client:
                if payload is None:
                    response = await client.post(url, headers=headers)
                else:
                    response = await client.post(url, headers=headers, json=payload)
        except httpx.RequestError:
            raise LineMessagingError(
                operation=operation,
                status_code=None,
                retryable=True,
            ) from None

        if response.is_success or response.status_code in accepted_statuses:
            return response

        status_code = response.status_code
        raise LineMessagingError(
            operation=operation,
            status_code=status_code,
            retryable=(status_code in {408, 429} or status_code >= 500),
        ) from None

    async def reply_text(self, reply_token: str, text: str) -> None:
        await self._post(
            "reply_text",
            LINE_REPLY_URL,
            payload={
                "replyToken": reply_token,
                "messages": [{"type": "text", "text": text}],
            },
        )

    async def issue_link_token(self, line_user_id: str) -> str:
        encoded_user_id = quote(line_user_id, safe="")
        response = await self._post(
            "issue_link_token",
            f"{LINE_USER_URL}/{encoded_user_id}/linkToken",
        )
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            raise LineMessagingError("issue_link_token", 200, retryable=True)
        link_token = payload.get("linkToken")
        if not isinstance(link_token, str) or not link_token:
            raise LineMessagingError("issue_link_token", 200, retryable=True)
        return link_token

    async def push_messages(
        self,
        to: str,
        messages: list[dict[str, object]],
        retry_key: UUID,
    ) -> None:
        await self._post(
            "push_messages",
            LINE_PUSH_URL,
            payload={"to": to, "messages": messages},
            extra_headers={"X-Line-Retry-Key": str(retry_key)},
            accepted_statuses={409},
        )
