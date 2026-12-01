"""Contract tests for the Ollama menu-vision adapter."""

import base64
import json

import httpx
import pytest

from app.integrations.ollama_vision import OllamaVisionMenuExtractor
from app.services.menu_vision_service import (
    VisionModelInvalidResponse,
    VisionModelUnavailable,
)


def _extractor(handler) -> OllamaVisionMenuExtractor:
    return OllamaVisionMenuExtractor(
        base_url="http://ollama.test:11434",
        model="qwen3-vl:8b",
        timeout_seconds=90,
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.anyio
async def test_ollama_adapter_posts_structured_non_streaming_request() -> None:
    image_bytes = b"test-image-bytes"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "http://ollama.test:11434/api/chat"
        payload = json.loads(request.content)
        assert payload["model"] == "qwen3-vl:8b"
        assert payload["stream"] is False
        assert payload["options"]["temperature"] == 0
        assert payload["messages"][0]["images"] == [
            base64.b64encode(image_bytes).decode("ascii")
        ]
        item_schema = payload["format"]["$defs"]["VisionExtractedMenuItem"]
        assert "size_label" in item_schema["properties"]
        return httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "items": [
                                {
                                    "name": "雞腿便當",
                                    "size_label": "大",
                                    "price_int": 120,
                                    "source_text": "雞腿便當 大 120",
                                }
                            ],
                            "warnings": [],
                            "unresolved_texts": [],
                        }
                    ),
                }
            },
            request=request,
        )

    extractor = OllamaVisionMenuExtractor(
        base_url="http://ollama.test:11434/",
        model="qwen3-vl:8b",
        timeout_seconds=90,
        transport=httpx.MockTransport(handler),
    )

    result = await extractor.extract(image_bytes, "image/jpeg")

    assert result.items[0].name == "雞腿便當"
    assert result.items[0].size_label == "大"
    assert result.items[0].price_int == 120


@pytest.mark.anyio
@pytest.mark.parametrize("error_type", [httpx.ConnectError, httpx.ReadTimeout])
async def test_ollama_adapter_sanitizes_network_failures(error_type) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error_type("private network detail", request=request)

    with pytest.raises(VisionModelUnavailable) as captured:
        await _extractor(handler).extract(b"secret-image-bytes", "image/jpeg")

    error_text = str(captured.value)
    assert "private network detail" not in error_text
    assert "secret-image-bytes" not in error_text
    assert captured.value.__cause__ is None


@pytest.mark.anyio
@pytest.mark.parametrize("status_code", [404, 500, 503])
async def test_ollama_adapter_maps_unavailable_http_statuses(status_code: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code,
            text="private upstream detail",
            request=request,
        )

    with pytest.raises(VisionModelUnavailable) as captured:
        await _extractor(handler).extract(b"image", "image/png")

    assert "private upstream detail" not in str(captured.value)


@pytest.mark.anyio
async def test_ollama_adapter_maps_other_non_success_status_to_invalid_response() -> (
    None
):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="private request detail", request=request)

    with pytest.raises(VisionModelInvalidResponse) as captured:
        await _extractor(handler).extract(b"image", "image/png")

    assert "private request detail" not in str(captured.value)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "content",
    [
        'Here is the result: {"items": []}',
        "{not-json}",
        json.dumps(
            {
                "items": [
                    {
                        "name": "雞腿便當",
                        "price_int": "unknown",
                        "source_text": "雞腿便當",
                    }
                ],
                "warnings": [],
                "unresolved_texts": [],
            }
        ),
    ],
)
async def test_ollama_adapter_rejects_invalid_structured_content(content: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": content}},
            request=request,
        )

    with pytest.raises(VisionModelInvalidResponse) as captured:
        await _extractor(handler).extract(b"image", "image/webp")

    assert content not in str(captured.value)


@pytest.mark.anyio
async def test_ollama_adapter_rejects_malformed_outer_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {}}, request=request)

    with pytest.raises(VisionModelInvalidResponse):
        await _extractor(handler).extract(b"image", "image/jpeg")
