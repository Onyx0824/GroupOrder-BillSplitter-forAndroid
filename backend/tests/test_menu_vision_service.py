"""Pure validation tests for menu-image recognition inputs and results."""

from io import BytesIO

import pytest
from PIL import Image

from app.schemas.menu import MenuRecognitionRead, RecognizedMenuItem
from app.services.menu_vision_service import (
    EmptyMenuRecognition,
    InvalidMenuImage,
    VisionExtractedMenuItem,
    VisionExtractionResult,
    VisionModelInvalidResponse,
    normalize_menu_recognition,
    validate_menu_image,
)


def _image_bytes(image_format: str, size: tuple[int, int] = (8, 6)) -> bytes:
    output = BytesIO()
    Image.new("RGB", size, color="white").save(output, format=image_format)
    return output.getvalue()


@pytest.mark.parametrize(
    ("image_format", "declared_content_type", "expected_mime"),
    [
        ("JPEG", "image/jpeg", "image/jpeg"),
        ("PNG", "image/png", "image/png"),
        ("WEBP", "image/webp", "image/webp"),
    ],
)
def test_validate_menu_image_accepts_supported_formats(
    image_format: str,
    declared_content_type: str,
    expected_mime: str,
) -> None:
    image_bytes = _image_bytes(image_format)

    assert (
        validate_menu_image(
            image_bytes,
            declared_content_type,
            max_bytes=len(image_bytes),
            max_pixels=48,
        )
        == expected_mime
    )


def test_validate_menu_image_rejects_fake_jpeg_bytes() -> None:
    with pytest.raises(InvalidMenuImage):
        validate_menu_image(b"not-a-jpeg", "image/jpeg", 100, 1_000)


def test_validate_menu_image_rejects_unsupported_gif() -> None:
    with pytest.raises(InvalidMenuImage):
        validate_menu_image(_image_bytes("GIF"), "image/gif", 10_000, 1_000)


def test_validate_menu_image_checks_byte_limit_before_decode(monkeypatch) -> None:
    def fail_if_called(*args, **kwargs):
        pytest.fail("oversized input must be rejected before Pillow decodes it")

    monkeypatch.setattr("app.services.menu_vision_service.Image.open", fail_if_called)

    with pytest.raises(InvalidMenuImage):
        validate_menu_image(b"123456", "image/jpeg", max_bytes=5, max_pixels=1_000)


def test_validate_menu_image_rejects_excessive_decoded_pixels() -> None:
    with pytest.raises(InvalidMenuImage):
        validate_menu_image(
            _image_bytes("PNG", size=(11, 10)),
            "image/png",
            max_bytes=10_000,
            max_pixels=100,
        )


def test_validate_menu_image_rejects_declared_mime_mismatch() -> None:
    with pytest.raises(InvalidMenuImage):
        validate_menu_image(_image_bytes("PNG"), "image/jpeg", 10_000, 1_000)


def test_normalize_menu_recognition_trims_and_deduplicates_stably() -> None:
    result = MenuRecognitionRead(
        items=[
            RecognizedMenuItem(
                name="  招牌   雞腿便當  ",
                price_int=120,
                source_text="  招牌雞腿 120  ",
            ),
            RecognizedMenuItem(
                name="招牌 雞腿便當",
                price_int=120,
                source_text="duplicate",
            ),
            RecognizedMenuItem(
                name="招牌 雞腿便當（大）",
                price_int=150,
                source_text="  大份 150 ",
            ),
        ],
        warnings=["  加蛋 +15 元，請人工確認  "],
        unresolved_texts=["  加料價格依現場公告  "],
    )

    normalized = normalize_menu_recognition(result)

    assert [(item.name, item.price_int) for item in normalized.items] == [
        ("招牌 雞腿便當", 120),
        ("招牌 雞腿便當（大）", 150),
    ]
    assert normalized.items[0].source_text == "招牌雞腿 120"
    assert normalized.warnings == ["加蛋 +15 元，請人工確認"]
    assert normalized.unresolved_texts == ["加料價格依現場公告"]


def test_normalize_menu_recognition_preserves_uncertain_price() -> None:
    result = MenuRecognitionRead(
        items=[
            RecognizedMenuItem(
                name="今日特餐",
                price_int=None,
                source_text="今日特餐 價格模糊",
            )
        ],
        warnings=[],
        unresolved_texts=[],
    )

    assert normalize_menu_recognition(result).items[0].price_int is None


def test_normalize_menu_recognition_distinguishes_same_item_by_size() -> None:
    result = VisionExtractionResult(
        items=[
            VisionExtractedMenuItem(
                name="珍珠奶茶",
                size_label="小",
                price_int=45,
                source_text="珍珠奶茶 小 45",
            ),
            VisionExtractedMenuItem(
                name="珍珠奶茶",
                size_label="中",
                price_int=55,
                source_text="珍珠奶茶 中 55",
            ),
            VisionExtractedMenuItem(
                name="珍珠奶茶",
                size_label="大",
                price_int=65,
                source_text="珍珠奶茶 大 65",
            ),
        ],
        warnings=[],
        unresolved_texts=[],
    )

    normalized = normalize_menu_recognition(result)

    assert [(item.name, item.price_int) for item in normalized.items] == [
        ("珍珠奶茶（小）", 45),
        ("珍珠奶茶（中）", 55),
        ("珍珠奶茶（大）", 65),
    ]


def test_normalize_menu_recognition_does_not_repeat_existing_size_suffix() -> None:
    result = VisionExtractionResult(
        items=[
            VisionExtractedMenuItem(
                name="珍珠奶茶（大）",
                size_label="大",
                price_int=65,
                source_text="珍珠奶茶 大 65",
            )
        ],
        warnings=[],
        unresolved_texts=[],
    )

    normalized = normalize_menu_recognition(result)

    assert normalized.items[0].name == "珍珠奶茶（大）"


@pytest.mark.parametrize("size_label", ["(大)", "（大）"])
def test_normalize_menu_recognition_removes_outer_size_parentheses(
    size_label: str,
) -> None:
    result = VisionExtractionResult(
        items=[
            VisionExtractedMenuItem(
                name="珍珠奶茶",
                size_label=size_label,
                price_int=65,
                source_text="珍珠奶茶 大 65",
            )
        ],
        warnings=[],
        unresolved_texts=[],
    )

    normalized = normalize_menu_recognition(result)

    assert normalized.items[0].name == "珍珠奶茶（大）"


def test_normalize_menu_recognition_rejects_overlong_name_with_size() -> None:
    result = VisionExtractionResult(
        items=[
            VisionExtractedMenuItem(
                name="飲" * 50,
                size_label="大",
                price_int=65,
                source_text="超長品名 大 65",
            )
        ],
        warnings=[],
        unresolved_texts=[],
    )

    with pytest.raises(VisionModelInvalidResponse):
        normalize_menu_recognition(result)


def test_normalize_menu_recognition_rejects_empty_result() -> None:
    result = MenuRecognitionRead(items=[], warnings=[], unresolved_texts=[])

    with pytest.raises(EmptyMenuRecognition):
        normalize_menu_recognition(result)
