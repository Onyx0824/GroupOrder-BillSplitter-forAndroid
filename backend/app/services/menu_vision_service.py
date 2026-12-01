"""Pure validation and normalization for menu-image recognition."""

from io import BytesIO
from typing import Protocol

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from app.schemas.menu import MenuRecognitionRead, RecognizedMenuItem
from app.services.menu_service import MAX_ITEM_NAME_LENGTH, MAX_ITEM_PRICE

_FORMAT_TO_MIME = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}


class InvalidMenuImage(ValueError):
    """The upload is not a supported, safe menu image."""


class EmptyMenuRecognition(ValueError):
    """Recognition did not produce any usable menu item."""


class VisionModelUnavailable(RuntimeError):
    """The configured vision provider cannot currently serve the request."""


class VisionModelInvalidResponse(RuntimeError):
    """The vision provider returned data outside the required contract."""


class VisionExtractedMenuItem(BaseModel):
    """Provider output before size labels are folded into display names."""

    name: str = Field(min_length=1, max_length=MAX_ITEM_NAME_LENGTH)
    size_label: str | None = Field(default=None, min_length=1, max_length=30)
    price_int: int | None = Field(default=None, ge=0, le=MAX_ITEM_PRICE)
    source_text: str


class VisionExtractionResult(BaseModel):
    """Strict provider-facing schema; it is not exposed by the public API."""

    items: list[VisionExtractedMenuItem]
    warnings: list[str]
    unresolved_texts: list[str]


class VisionMenuExtractor(Protocol):
    """Provider-neutral interface used by the menu recognition endpoint."""

    async def extract(
        self,
        image_bytes: bytes,
        mime_type: str,
    ) -> VisionExtractionResult:
        """Extract candidate menu items from a validated in-memory image."""
        ...


def validate_menu_image(
    image_bytes: bytes,
    declared_content_type: str | None,
    max_bytes: int,
    max_pixels: int,
) -> str:
    """Validate upload bytes and return the MIME detected by Pillow.

    The compressed-size check intentionally happens before image decoding. The
    image remains in memory and Pillow's process-wide decompression limit is
    left unchanged; this feature enforces its own configured pixel ceiling.
    """

    if not image_bytes:
        raise InvalidMenuImage("圖片內容不可為空")
    if len(image_bytes) > max_bytes:
        raise InvalidMenuImage("圖片檔案超過允許大小")

    try:
        with Image.open(BytesIO(image_bytes)) as image:
            detected_mime = _FORMAT_TO_MIME.get(image.format or "")
            if detected_mime is None:
                raise InvalidMenuImage("僅支援 JPEG、PNG 或 WebP 圖片")

            width, height = image.size
            if width <= 0 or height <= 0 or width * height > max_pixels:
                raise InvalidMenuImage("圖片像素超過允許上限")

            image.verify()
    except InvalidMenuImage:
        raise
    except (
        Image.DecompressionBombError,
        UnidentifiedImageError,
        OSError,
        ValueError,
    ) as exc:
        raise InvalidMenuImage("無法讀取有效的圖片內容") from exc

    normalized_declared_type = (declared_content_type or "").strip().lower()
    if normalized_declared_type != detected_mime:
        raise InvalidMenuImage("圖片格式與 Content-Type 不一致")

    return detected_mime


def normalize_menu_recognition(
    result: VisionExtractionResult | MenuRecognitionRead,
) -> MenuRecognitionRead:
    """Clean provider output without inventing prices or pricing rules."""

    items: list[RecognizedMenuItem] = []
    seen: set[tuple[str, int | None]] = set()

    for item in result.items:
        name = _name_with_size(item.name, getattr(item, "size_label", None))
        if not name:
            continue

        key = (name.casefold(), item.price_int)
        if key in seen:
            continue
        seen.add(key)

        items.append(
            RecognizedMenuItem(
                name=name,
                price_int=item.price_int,
                source_text=item.source_text.strip(),
            )
        )

    if not items:
        raise EmptyMenuRecognition("未辨識到可用的菜單品項")

    return MenuRecognitionRead(
        items=items,
        warnings=_clean_text_list(result.warnings),
        unresolved_texts=_clean_text_list(result.unresolved_texts),
    )


def _name_with_size(name: str, size_label: str | None) -> str:
    """Append a recognized size once, using one consistent display format."""

    cleaned_name = " ".join(name.split())
    cleaned_size = " ".join((size_label or "").split())
    if len(cleaned_size) >= 2 and (cleaned_size[0], cleaned_size[-1]) in {
        ("(", ")"),
        ("（", "）"),
    }:
        cleaned_size = cleaned_size[1:-1].strip()
    if not cleaned_name or not cleaned_size:
        return cleaned_name

    full_width_suffix = f"（{cleaned_size}）"
    ascii_suffix = f"({cleaned_size})"
    if cleaned_name.endswith((full_width_suffix, ascii_suffix)):
        return cleaned_name

    display_name = f"{cleaned_name}{full_width_suffix}"
    if len(display_name) > MAX_ITEM_NAME_LENGTH:
        raise VisionModelInvalidResponse("視覺辨識品項名稱超過允許長度")
    return display_name


def _clean_text_list(values: list[str]) -> list[str]:
    """Trim provider notes while retaining their original order and meaning."""

    return [cleaned for value in values if (cleaned := value.strip())]
