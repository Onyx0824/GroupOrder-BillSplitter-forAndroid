"""Ollama vision adapter for extracting structured menu candidates."""

import base64

import httpx

from app.services.menu_vision_service import (
    VisionExtractionResult,
    VisionModelInvalidResponse,
    VisionModelUnavailable,
)

_SYSTEM_PROMPT = """You extract a Taiwanese menu image into JSON only.
Use integer TWD prices. If a price is uncertain, use null.
For size-specific prices, output one item per size. Put only the base product
name in name and copy the exact size text (for example 小, 中, 大, 小杯, 大杯)
into size_label. Use null when an item has no size. Never combine multiple
sizes or prices into one item.
Put add-on pricing or ambiguous text in warnings/unresolved_texts; never invent it.
Preserve the relevant original text in each item's source_text.
"""


class OllamaVisionMenuExtractor:
    """Call Ollama's chat API with an image and a strict response schema."""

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

    async def extract(
        self,
        image_bytes: bytes,
        mime_type: str,
    ) -> VisionExtractionResult:
        """Extract menu candidates without persisting the source image."""

        payload = {
            "model": self._model,
            "stream": False,
            "format": VisionExtractionResult.model_json_schema(),
            "options": {"temperature": 0},
            "messages": [
                {
                    "role": "user",
                    "content": f"{_SYSTEM_PROMPT}\nInput MIME type: {mime_type}",
                    "images": [base64.b64encode(image_bytes).decode("ascii")],
                }
            ],
        }

        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout_seconds,
                transport=self._transport,
            ) as client:
                response = await client.post("/api/chat", json=payload)
        except httpx.RequestError:
            raise VisionModelUnavailable("視覺辨識服務目前無法使用") from None

        if response.status_code == 404 or response.status_code >= 500:
            raise VisionModelUnavailable("視覺辨識服務目前無法使用")
        if not response.is_success:
            raise VisionModelInvalidResponse("視覺辨識服務拒絕了辨識請求")

        try:
            content = response.json()["message"]["content"]
            return VisionExtractionResult.model_validate_json(content)
        except (KeyError, TypeError, ValueError):
            raise VisionModelInvalidResponse("視覺辨識服務回傳無效資料") from None
