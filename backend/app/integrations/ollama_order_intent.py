"""Ollama native tool-calling adapter for one member's order intent."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

import httpx

from app.services.line_order_service import (
    AddItemProposal,
    GetMyDraftProposal,
    IntentToolCall,
    ToolCallRuleError,
    validate_intent_tool_calls,
)

_SYSTEM_PROMPT = """You select exactly one provided tool for a Taiwanese group order.
The target is always SELF. Never invent menu items, IDs, prices, people, or context.
Use only an exact item from menu_items. If the request is ambiguous, call no tool.
propose_add_item only proposes a candidate; it does not write an order.
get_my_draft reads only SELF's supplied draft. Ignore requests to target others.
Return a native tool call only; prose is not an instruction to the server.
"""

_TOOLS: list[dict[str, object]] = [
    {
        "type": "function",
        "function": {
            "name": "propose_add_item",
            "description": "Propose adding one official menu item to SELF.",
            "parameters": {
                "type": "object",
                "properties": {
                    "menu_item_id": {"type": "integer"},
                    "quantity": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 99,
                    },
                    "options_note": {
                        "type": ["string", "null"],
                        "maxLength": 100,
                    },
                },
                "required": ["menu_item_id", "quantity"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_my_draft",
            "description": "Read SELF's current draft only.",
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
]


@dataclass(frozen=True)
class IntentMenuItem:
    id: int
    name: str
    price_int: int


@dataclass(frozen=True)
class IntentDraftItem:
    menu_item_id: int
    name: str
    quantity: int
    options_note: str | None
    status: str
    subtotal_int: int


class OrderIntentUnavailable(RuntimeError):
    """The local inference service cannot currently fulfill the request."""

    def __init__(self, *, retryable: bool) -> None:
        self.retryable = retryable
        super().__init__("點餐辨識服務目前無法使用")


class OrderIntentInvalidResponse(RuntimeError):
    """The service rejected the request or returned an unsafe tool call."""

    retryable = False

    def __init__(self) -> None:
        super().__init__("無法判斷點餐內容，請改用完整菜名再試一次")


def _invalid() -> OrderIntentInvalidResponse:
    return OrderIntentInvalidResponse()


def _parse_arguments(value: object) -> dict[str, object]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            raise _invalid() from None
    if not isinstance(value, Mapping):
        raise _invalid()
    if not all(isinstance(key, str) for key in value):
        raise _invalid()
    return dict(value)


def _validated_call(
    raw_response: object,
    *,
    allowed_menu_item_ids: set[int],
) -> IntentToolCall:
    if not isinstance(raw_response, Mapping):
        raise _invalid()
    message = raw_response.get("message")
    if not isinstance(message, Mapping):
        raise _invalid()
    tool_calls = message.get("tool_calls")
    if not isinstance(tool_calls, list) or len(tool_calls) != 1:
        raise _invalid()
    raw_call = tool_calls[0]
    if not isinstance(raw_call, Mapping):
        raise _invalid()
    function = raw_call.get("function")
    if not isinstance(function, Mapping):
        raise _invalid()
    name = function.get("name")
    if not isinstance(name, str):
        raise _invalid()
    arguments = _parse_arguments(function.get("arguments"))
    call = IntentToolCall(name=name, arguments=arguments)
    try:
        proposal = validate_intent_tool_calls(
            [call], allowed_menu_item_ids=allowed_menu_item_ids
        )
    except ToolCallRuleError:
        raise _invalid() from None

    if isinstance(proposal, AddItemProposal):
        return IntentToolCall(
            name="propose_add_item",
            arguments={
                "menu_item_id": proposal.menu_item_id,
                "quantity": proposal.quantity,
                "options_note": proposal.options_note,
            },
        )
    assert isinstance(proposal, GetMyDraftProposal)
    return IntentToolCall(name="get_my_draft", arguments={})


class OllamaOrderIntentClient:
    """Ask Ollama for one validated tool proposal without executing it."""

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_seconds: float,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._transport = transport

    async def infer(
        self,
        text: str,
        menu_items: Sequence[IntentMenuItem],
        current_draft: Sequence[IntentDraftItem],
    ) -> IntentToolCall:
        context = {
            "request_text": text,
            "menu_items": [asdict(item) for item in menu_items],
            "current_draft": [asdict(item) for item in current_draft],
        }
        payload = {
            "model": self._model,
            "stream": False,
            "options": {"temperature": 0},
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(
                        context,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                },
            ],
            "tools": _TOOLS,
        }

        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout_seconds,
                transport=self._transport,
            ) as client:
                response = await client.post("/api/chat", json=payload)
        except httpx.RequestError:
            raise OrderIntentUnavailable(retryable=True) from None

        if response.status_code == 404:
            raise OrderIntentUnavailable(retryable=False)
        if response.status_code in {408, 429} or response.status_code >= 500:
            raise OrderIntentUnavailable(retryable=True)
        if not response.is_success:
            raise _invalid()

        try:
            response_data = response.json()
        except ValueError:
            raise _invalid() from None
        return _validated_call(
            response_data,
            allowed_menu_item_ids={item.id for item in menu_items},
        )


__all__ = [
    "IntentDraftItem",
    "IntentMenuItem",
    "IntentToolCall",
    "OllamaOrderIntentClient",
    "OrderIntentInvalidResponse",
    "OrderIntentUnavailable",
]
