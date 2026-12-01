"""Contract tests for the Ollama native order-intent tool adapter."""

import json

import httpx
import pytest

from app.integrations.ollama_order_intent import (
    IntentDraftItem,
    IntentMenuItem,
    OllamaOrderIntentClient,
    OrderIntentInvalidResponse,
    OrderIntentUnavailable,
)


def _client(handler, *, timeout: float = 12.5) -> OllamaOrderIntentClient:
    return OllamaOrderIntentClient(
        base_url="http://ollama.test:11434/",
        model="qwen3-vl:8b-instruct",
        timeout_seconds=timeout,
        transport=httpx.MockTransport(handler),
    )


def _success(
    request: httpx.Request,
    *,
    name: str = "propose_add_item",
    arguments: object | None = None,
) -> httpx.Response:
    if arguments is None:
        arguments = {"menu_item_id": 11, "quantity": 2, "options_note": "少冰"}
    return httpx.Response(
        200,
        json={
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"function": {"name": name, "arguments": arguments}}],
            }
        },
        request=request,
    )


@pytest.mark.anyio
async def test_posts_complete_scoped_context_and_exact_tool_schemas() -> None:
    menu_items = [
        IntentMenuItem(id=11, name="紅茶", price_int=30),
        IntentMenuItem(id=12, name="雞腿便當", price_int=120),
    ]
    current_draft = [
        IntentDraftItem(
            menu_item_id=12,
            name="雞腿便當",
            quantity=1,
            options_note="不要辣",
            status="DRAFT",
            subtotal_int=120,
        )
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "http://ollama.test:11434/api/chat"
        assert request.extensions["timeout"] == {
            "connect": 12.5,
            "read": 12.5,
            "write": 12.5,
            "pool": 12.5,
        }
        payload = json.loads(request.content)
        assert payload["model"] == "qwen3-vl:8b-instruct"
        assert payload["stream"] is False
        assert payload["options"] == {"temperature": 0}
        assert len(payload["messages"]) == 2
        assert payload["messages"][0]["role"] == "system"
        assert "SELF" in payload["messages"][0]["content"]
        context = json.loads(payload["messages"][1]["content"])
        assert context == {
            "request_text": "我要兩杯紅茶，少冰",
            "menu_items": [
                {"id": 11, "name": "紅茶", "price_int": 30},
                {"id": 12, "name": "雞腿便當", "price_int": 120},
            ],
            "current_draft": [
                {
                    "menu_item_id": 12,
                    "name": "雞腿便當",
                    "quantity": 1,
                    "options_note": "不要辣",
                    "status": "DRAFT",
                    "subtotal_int": 120,
                }
            ],
        }
        assert "group_id" not in request.content.decode()
        assert "group_member_id" not in request.content.decode()
        assert "line_user_id" not in request.content.decode()
        assert payload["tools"] == [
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
        return _success(request)

    call = await _client(handler).infer("我要兩杯紅茶，少冰", menu_items, current_draft)

    assert call.name == "propose_add_item"
    assert call.arguments == {
        "menu_item_id": 11,
        "quantity": 2,
        "options_note": "少冰",
    }


@pytest.mark.anyio
@pytest.mark.parametrize(
    "arguments",
    [
        {"menu_item_id": 11, "quantity": 1, "options_note": None},
        json.dumps({"menu_item_id": 11, "quantity": 1, "options_note": "  微糖  "}),
    ],
)
async def test_accepts_object_or_json_string_arguments(arguments: object) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _success(request, arguments=arguments)

    call = await _client(handler).infer("紅茶", [IntentMenuItem(11, "紅茶", 30)], [])

    assert call.name == "propose_add_item"
    assert call.arguments["menu_item_id"] == 11
    assert call.arguments["quantity"] == 1
    if isinstance(arguments, str):
        assert call.arguments["options_note"] == "微糖"


@pytest.mark.anyio
async def test_accepts_the_read_only_get_my_draft_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _success(request, name="get_my_draft", arguments={})

    call = await _client(handler).infer(
        "我的草稿", [IntentMenuItem(11, "紅茶", 30)], []
    )

    assert call.name == "get_my_draft"
    assert call.arguments == {}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "tool_calls",
    [
        [],
        [
            {"function": {"name": "get_my_draft", "arguments": {}}},
            {"function": {"name": "get_my_draft", "arguments": {}}},
        ],
        [{"function": {"name": "delete_order", "arguments": {}}}],
        [{"function": {"name": "propose_add_item", "arguments": {}}}],
        [{"function": {"arguments": {}}}],
        [{"function": {"name": "get_my_draft", "arguments": "{bad-json"}}],
        [{"function": {"name": "get_my_draft", "arguments": []}}],
        [{}],
    ],
)
async def test_rejects_malformed_or_unsafe_tool_calls(tool_calls: object) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"message": {"tool_calls": tool_calls}},
            request=request,
        )

    with pytest.raises(OrderIntentInvalidResponse) as captured:
        await _client(handler).infer(
            "private user order text",
            [IntentMenuItem(11, "private menu name", 30)],
            [],
        )

    assert captured.value.retryable is False
    assert "private user order text" not in str(captured.value)
    assert "private menu name" not in str(captured.value)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (b"not-json", "text/plain"),
        (json.dumps({"message": {}}).encode(), "application/json"),
        (json.dumps({"message": []}).encode(), "application/json"),
    ],
)
async def test_rejects_malformed_outer_success_response(
    body: bytes, content_type: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=body,
            headers={"content-type": content_type},
            request=request,
        )

    with pytest.raises(OrderIntentInvalidResponse):
        await _client(handler).infer("紅茶", [IntentMenuItem(11, "紅茶", 30)], [])


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status_code", "error_type", "retryable"),
    [
        (400, OrderIntentInvalidResponse, False),
        (404, OrderIntentUnavailable, False),
        (429, OrderIntentUnavailable, True),
        (500, OrderIntentUnavailable, True),
        (503, OrderIntentUnavailable, True),
    ],
)
async def test_maps_http_failures_without_exposing_upstream_body(
    status_code: int,
    error_type: type[Exception],
    retryable: bool,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code,
            text="private upstream body and model path",
            request=request,
        )

    with pytest.raises(error_type) as captured:
        await _client(handler).infer(
            "secret user text", [IntentMenuItem(11, "秘密菜單", 30)], []
        )

    assert captured.value.retryable is retryable
    assert "private upstream body" not in str(captured.value)
    assert "secret user text" not in str(captured.value)
    assert captured.value.__cause__ is None


@pytest.mark.anyio
@pytest.mark.parametrize("error_type", [httpx.ConnectError, httpx.ReadTimeout])
async def test_network_failures_are_sanitized_and_retryable(error_type) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error_type("private network detail", request=request)

    with pytest.raises(OrderIntentUnavailable) as captured:
        await _client(handler).infer(
            "secret user text", [IntentMenuItem(11, "秘密菜單", 30)], []
        )

    assert captured.value.retryable is True
    assert "private network detail" not in str(captured.value)
    assert "secret user text" not in str(captured.value)
    assert captured.value.__cause__ is None
