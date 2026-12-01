"""菜單 API 測試（UC-04、FR-06、BR-08、BR-09）。

**這份測試的重點是授權**。菜單的 CRUD 本身很單純，真正容易出錯的是
「誰能動誰的菜單」——而那種漏洞在本機測試時完全看不出來，
因為自己的資料庫裡只有自己的資料。
"""

from datetime import timedelta
from io import BytesIO
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.dependencies import MEMBER_TOKEN_HEADER
from app.main import app
from app.models.core import GroupMember
from app.models.menu import Menu
from app.models.order import Order, OrderItem
from app.routers import menus as menus_router
from app.schemas.menu import MenuRecognitionRead
from app.services import auth_service
from app.services.menu_vision_service import (
    EmptyMenuRecognition,
    VisionModelInvalidResponse,
    VisionModelUnavailable,
)

VALID_PASSWORD = "a-good-password"


def _register(client: TestClient, email: str = "leader@example.com") -> None:
    assert (
        client.post(
            "/api/auth/register", json={"email": email, "password": VALID_PASSWORD}
        ).status_code
        == 201
    )


def _create_group(client: TestClient, name: str = "午餐團") -> dict[str, Any]:
    response = client.post(
        "/api/groups",
        json={
            "name": name,
            "store_name": "巷口便當",
            "cutoff_at": (auth_service.utc_now() + timedelta(hours=6)).isoformat(),
            "split_method": "EQUAL",
            "remainder_strategy": "LEADER_ABSORBS",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_menu(
    client: TestClient, group_id: int, items: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    response = client.post(
        f"/api/groups/{group_id}/menu",
        json={"source": "MANUAL", "items": items or []},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _setup(client: TestClient) -> dict[str, Any]:
    """建好一個團長 ＋ 一個團，回傳團的資料。"""
    _register(client)
    return _create_group(client)


class _FakeVisionExtractor:
    def __init__(
        self,
        result: MenuRecognitionRead | None = None,
        error: Exception | None = None,
    ) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[bytes, str]] = []

    async def extract(self, image_bytes: bytes, mime_type: str) -> MenuRecognitionRead:
        self.calls.append((image_bytes, mime_type))
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


def _png_bytes(size: tuple[int, int] = (8, 6)) -> bytes:
    output = BytesIO()
    Image.new("RGB", size, color="white").save(output, format="PNG")
    return output.getvalue()


def _use_vision_extractor(extractor: _FakeVisionExtractor) -> None:
    app.dependency_overrides[menus_router.get_vision_extractor] = lambda: extractor


def _recognize(
    client: TestClient,
    group_id: int,
    content: bytes,
    content_type: str = "image/png",
    *,
    headers: dict[str, str] | None = None,
):
    return client.post(
        f"/api/groups/{group_id}/menu/recognize",
        files={"image": ("menu", content, content_type)},
        headers=headers,
    )


# ---------------------------------------------------------------------------
# Menu image recognition
# ---------------------------------------------------------------------------


def test_leader_can_recognize_a_valid_menu_image(client: TestClient) -> None:
    group = _setup(client)
    image_bytes = _png_bytes()
    extractor = _FakeVisionExtractor(
        MenuRecognitionRead(
            items=[
                {
                    "name": "  雞腿   便當  ",
                    "price_int": 120,
                    "source_text": " 雞腿便當 120 ",
                },
                {
                    "name": "雞腿 便當",
                    "price_int": 120,
                    "source_text": "duplicate",
                },
            ],
            warnings=[" 加蛋價格請人工確認 "],
            unresolved_texts=[],
        )
    )
    _use_vision_extractor(extractor)

    response = _recognize(client, group["id"], image_bytes)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [
            {
                "name": "雞腿 便當",
                "price_int": 120,
                "source_text": "雞腿便當 120",
            }
        ],
        "warnings": ["加蛋價格請人工確認"],
        "unresolved_texts": [],
    }
    assert extractor.calls == [(image_bytes, "image/png")]


def test_anonymous_user_cannot_recognize_menu(client: TestClient) -> None:
    group = _setup(client)
    extractor = _FakeVisionExtractor()
    _use_vision_extractor(extractor)
    client.cookies.clear()

    assert _recognize(client, group["id"], _png_bytes()).status_code == 401
    assert extractor.calls == []


def test_another_leader_cannot_recognize_menu(client: TestClient) -> None:
    _register(client, "vision-alice@example.com")
    alice_group = _create_group(client, "Alice vision group")
    client.post("/api/auth/logout")
    client.cookies.clear()
    _register(client, "vision-bob@example.com")
    extractor = _FakeVisionExtractor()
    _use_vision_extractor(extractor)

    assert _recognize(client, alice_group["id"], _png_bytes()).status_code == 404
    assert extractor.calls == []


def test_member_token_cannot_recognize_menu(client: TestClient) -> None:
    group = _setup(client)
    client.cookies.clear()
    token = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "member"},
    ).json()["member_token"]
    extractor = _FakeVisionExtractor()
    _use_vision_extractor(extractor)

    response = _recognize(
        client,
        group["id"],
        _png_bytes(),
        headers={MEMBER_TOKEN_HEADER: token},
    )

    assert response.status_code == 401
    assert extractor.calls == []


def test_invalid_image_never_calls_vision_extractor(client: TestClient) -> None:
    group = _setup(client)
    extractor = _FakeVisionExtractor()
    _use_vision_extractor(extractor)

    response = _recognize(client, group["id"], b"not-an-image", "image/jpeg")

    assert response.status_code == 400
    assert extractor.calls == []


def test_mismatched_image_mime_never_calls_vision_extractor(
    client: TestClient,
) -> None:
    group = _setup(client)
    extractor = _FakeVisionExtractor()
    _use_vision_extractor(extractor)

    response = _recognize(client, group["id"], _png_bytes(), "image/jpeg")

    assert response.status_code == 400
    assert extractor.calls == []


def test_oversized_image_never_calls_vision_extractor(client: TestClient) -> None:
    group = _setup(client)
    extractor = _FakeVisionExtractor()
    _use_vision_extractor(extractor)

    response = _recognize(
        client,
        group["id"],
        b"x" * (10 * 1024 * 1024 + 1),
        "image/jpeg",
    )

    assert response.status_code == 400
    assert extractor.calls == []


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (EmptyMenuRecognition("empty"), 422),
        (VisionModelInvalidResponse("invalid"), 502),
        (VisionModelUnavailable("unavailable"), 503),
    ],
)
def test_recognition_provider_failures_are_sanitized_and_do_not_create_menu(
    client: TestClient,
    db_session: Session,
    error: Exception,
    expected_status: int,
) -> None:
    group = _setup(client)
    extractor = _FakeVisionExtractor(error=error)
    _use_vision_extractor(extractor)

    response = _recognize(client, group["id"], _png_bytes())

    assert response.status_code == expected_status
    assert str(error) not in response.json()["detail"]
    assert db_session.scalar(select(Menu).where(Menu.group_id == group["id"])) is None


# ---------------------------------------------------------------------------
# 建立與校正（FR-06）
# ---------------------------------------------------------------------------


def test_new_menu_starts_as_draft(client: TestClient) -> None:
    """新建的菜單一律是草稿，即使是手動輸入也一樣（BR-08）。

    這樣三條建立路徑（手動／貼文字／拍照）的下游流程才會完全相同，
    之後補上 AI 路徑不必另寫一套確認流程。
    """
    group = _setup(client)
    menu = _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 90}])

    assert menu["status"] == "DRAFT"
    assert menu["source"] == "MANUAL"
    assert [i["name"] for i in menu["items"]] == ["雞腿飯"]


def test_can_add_update_and_delete_items(client: TestClient) -> None:
    """完整的品項 CRUD（FR-06）。"""
    group = _setup(client)
    _create_menu(client, group["id"])
    base = f"/api/groups/{group['id']}/menu"

    added = client.post(base + "/items", json={"name": "排骨飯", "price_int": 85})
    assert added.status_code == 201
    item_id = added.json()["items"][0]["id"]

    updated = client.put(
        f"{base}/items/{item_id}", json={"name": "排骨飯（大）", "price_int": 100}
    )
    assert updated.status_code == 200
    assert updated.json()["items"][0] == {
        "id": item_id,
        "name": "排骨飯（大）",
        "price_int": 100,
    }

    deleted = client.delete(f"{base}/items/{item_id}")
    assert deleted.status_code == 200
    assert deleted.json()["items"] == []


def test_item_name_is_trimmed_through_the_api(client: TestClient) -> None:
    group = _setup(client)
    _create_menu(client, group["id"])

    response = client.post(
        f"/api/groups/{group['id']}/menu/items",
        json={"name": "  珍珠奶茶  ", "price_int": 60},
    )
    assert response.json()["items"][0]["name"] == "珍珠奶茶"


def test_rejects_negative_price(client: TestClient) -> None:
    group = _setup(client)
    _create_menu(client, group["id"])

    response = client.post(
        f"/api/groups/{group['id']}/menu/items",
        json={"name": "雞腿飯", "price_int": -1},
    )
    assert response.status_code == 422


def test_one_menu_per_group(client: TestClient) -> None:
    """一個團只能有一份菜單，否則「團員該看哪一份」沒有答案。"""
    group = _setup(client)
    _create_menu(client, group["id"])

    second = client.post(
        f"/api/groups/{group['id']}/menu", json={"source": "MANUAL", "items": []}
    )
    assert second.status_code == 409


def test_updating_items_touches_the_menu_timestamp(client: TestClient) -> None:
    """改品項要讓菜單的 updated_at 跟著動（NFR-05 可追溯性）。

    ⚠️ 品項是獨立的表，SQLAlchemy 的 onupdate 只在**那一列自己**被 UPDATE
    時才觸發——不手動碰一下菜單，前端會以為菜單從來沒變過。
    """
    group = _setup(client)
    menu = _create_menu(client, group["id"])

    after = client.post(
        f"/api/groups/{group['id']}/menu/items",
        json={"name": "雞腿飯", "price_int": 90},
    ).json()

    assert after["updated_at"] > menu["updated_at"]


# ---------------------------------------------------------------------------
# 確認與退回（BR-08、BR-09）
# ---------------------------------------------------------------------------


def test_confirm_opens_the_menu_for_ordering(client: TestClient) -> None:
    group = _setup(client)
    _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 90}])

    response = client.post(f"/api/groups/{group['id']}/menu/confirm")

    assert response.status_code == 200
    assert response.json()["status"] == "CONFIRMED"


def test_photo_confirm_creates_and_confirms_menu_when_none_exists(
    client: TestClient,
) -> None:
    group = _setup(client)

    response = client.post(
        f"/api/groups/{group['id']}/menu/confirm",
        json={
            "source": "PHOTO",
            "items": [
                {"name": "雞腿便當", "price_int": 120},
                {"name": "排骨便當", "price_int": 110},
            ],
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "CONFIRMED"
    assert body["source"] == "PHOTO"
    assert [(item["name"], item["price_int"]) for item in body["items"]] == [
        ("雞腿便當", 120),
        ("排骨便當", 110),
    ]


def test_photo_confirm_replaces_existing_draft_items(client: TestClient) -> None:
    group = _setup(client)
    old_menu = _create_menu(
        client,
        group["id"],
        [{"name": "舊品項", "price_int": 1}],
    )

    response = client.post(
        f"/api/groups/{group['id']}/menu/confirm",
        json={
            "source": "PHOTO",
            "items": [{"name": "新菜色", "price_int": 99}],
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == old_menu["id"]
    assert body["source"] == "PHOTO"
    assert body["status"] == "CONFIRMED"
    assert [(item["name"], item["price_int"]) for item in body["items"]] == [
        ("新菜色", 99)
    ]


def test_photo_confirmed_menu_is_immediately_orderable_by_member(
    client: TestClient,
) -> None:
    group = _setup(client)
    confirmed = client.post(
        f"/api/groups/{group['id']}/menu/confirm",
        json={
            "source": "PHOTO",
            "items": [{"name": "牛肉麵", "price_int": 150}],
        },
    ).json()
    item_id = confirmed["items"][0]["id"]
    client.cookies.clear()
    token = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "ordering member"},
    ).json()["member_token"]
    headers = {MEMBER_TOKEN_HEADER: token}

    menu_response = client.get(
        f"/api/groups/{group['id']}/menu",
        headers=headers,
    )
    order_response = client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": item_id, "qty": 2}]},
        headers=headers,
    )

    assert menu_response.status_code == 200
    assert menu_response.json()["status"] == "CONFIRMED"
    assert order_response.status_code == 200, order_response.text
    assert order_response.json()["total_int"] == 300


@pytest.mark.parametrize(
    "payload",
    [
        {"source": "PHOTO", "items": []},
        {"source": "PHOTO", "items": [{"name": "無價品項", "price_int": None}]},
        {
            "source": "PHOTO",
            "items": [
                {"name": "重複品項", "price_int": 10},
                {"name": "  重複品項 ", "price_int": 20},
            ],
        },
    ],
)
def test_invalid_photo_confirm_does_not_replace_existing_draft(
    client: TestClient,
    payload: dict[str, Any],
) -> None:
    group = _setup(client)
    _create_menu(
        client,
        group["id"],
        [{"name": "保留品項", "price_int": 88}],
    )

    response = client.post(
        f"/api/groups/{group['id']}/menu/confirm",
        json=payload,
    )
    after = client.get(f"/api/groups/{group['id']}/menu").json()

    assert response.status_code == 422
    assert after["status"] == "DRAFT"
    assert [(item["name"], item["price_int"]) for item in after["items"]] == [
        ("保留品項", 88)
    ]


def test_repeated_photo_confirm_does_not_duplicate_or_replace_published_menu(
    client: TestClient,
) -> None:
    group = _setup(client)
    url = f"/api/groups/{group['id']}/menu/confirm"
    first = client.post(
        url,
        json={
            "source": "PHOTO",
            "items": [{"name": "已發布品項", "price_int": 80}],
        },
    ).json()

    repeated = client.post(
        url,
        json={
            "source": "PHOTO",
            "items": [{"name": "不應覆寫", "price_int": 999}],
        },
    )
    after = client.get(f"/api/groups/{group['id']}/menu").json()

    assert repeated.status_code == 422
    assert after["id"] == first["id"]
    assert [(item["name"], item["price_int"]) for item in after["items"]] == [
        ("已發布品項", 80)
    ]


def test_photo_confirm_rolls_back_when_commit_fails(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    group = _setup(client)
    _create_menu(
        client,
        group["id"],
        [{"name": "交易前品項", "price_int": 70}],
    )

    def fail_commit() -> None:
        raise SQLAlchemyError("private database failure")

    monkeypatch.setattr(db_session, "commit", fail_commit)

    response = client.post(
        f"/api/groups/{group['id']}/menu/confirm",
        json={
            "source": "PHOTO",
            "items": [{"name": "不完整更新", "price_int": 999}],
        },
    )
    after = client.get(f"/api/groups/{group['id']}/menu").json()

    assert response.status_code == 500
    assert "private database failure" not in response.text
    assert after["status"] == "DRAFT"
    assert after["source"] == "MANUAL"
    assert [(item["name"], item["price_int"]) for item in after["items"]] == [
        ("交易前品項", 70)
    ]


def test_cannot_confirm_empty_menu(client: TestClient) -> None:
    group = _setup(client)
    _create_menu(client, group["id"])

    assert client.post(f"/api/groups/{group['id']}/menu/confirm").status_code == 422


def test_confirmed_menu_rejects_edits(client: TestClient) -> None:
    """確認後不能直接改，要先退回草稿。"""
    group = _setup(client)
    _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 90}])
    client.post(f"/api/groups/{group['id']}/menu/confirm")

    response = client.post(
        f"/api/groups/{group['id']}/menu/items",
        json={"name": "排骨飯", "price_int": 85},
    )
    assert response.status_code == 422
    assert "退回草稿" in response.text


def test_reopen_lets_the_leader_fix_a_typo(client: TestClient) -> None:
    """確認後發現價格打錯，退回草稿改掉再確認一次。

    這是刻意保留的逃生門——沒有它的話，把「90」打成「900」並按下確認
    就無法挽回，只能重開一個團，而那會讓已加入的團員全部要重新加入。
    """
    group = _setup(client)
    menu = _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 900}])
    item_id = menu["items"][0]["id"]
    base = f"/api/groups/{group['id']}/menu"
    client.post(base + "/confirm")

    assert client.post(base + "/reopen").json()["status"] == "DRAFT"

    fixed = client.put(
        f"{base}/items/{item_id}", json={"name": "雞腿飯", "price_int": 90}
    )
    assert fixed.json()["items"][0]["price_int"] == 90
    assert client.post(base + "/confirm").json()["status"] == "CONFIRMED"


def test_cannot_reopen_a_draft(client: TestClient) -> None:
    group = _setup(client)
    _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 90}])

    response = client.post(f"/api/groups/{group['id']}/menu/reopen")
    assert response.status_code == 422
    assert "本來就是草稿" in response.text


def test_delete_whole_menu(client: TestClient) -> None:
    group = _setup(client)
    _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 90}])

    assert client.delete(f"/api/groups/{group['id']}/menu").status_code == 204
    assert client.get(f"/api/groups/{group['id']}/menu").status_code == 404
    # 刪掉之後可以重建
    _create_menu(client, group["id"])


# ---------------------------------------------------------------------------
# 授權：這一節才是重點
# ---------------------------------------------------------------------------


def test_anonymous_cannot_touch_the_menu(client: TestClient) -> None:
    group = _setup(client)
    _create_menu(client, group["id"])
    client.cookies.clear()

    base = f"/api/groups/{group['id']}/menu"
    assert client.get(base).status_code == 401
    assert (
        client.post(base + "/items", json={"name": "X", "price_int": 1}).status_code
        == 401
    )
    assert client.post(base + "/confirm").status_code == 401


def test_another_leader_cannot_see_or_edit_your_menu(client: TestClient) -> None:
    """別團的團長動不到你的菜單——而且看到的是 404，不是 403。

    ⚠️ 回 403 等於告訴對方「這個團存在，只是你沒權限」，
    那是他不該知道的資訊。對沒有權限的人來說，
    「不存在」與「你看不到」應該是同一個答案。
    """
    _register(client, "alice@example.com")
    alice_group = _create_group(client, "Alice 的團")
    _create_menu(client, alice_group["id"], [{"name": "雞腿飯", "price_int": 90}])
    client.post("/api/auth/logout")
    client.cookies.clear()

    _register(client, "bob@example.com")
    base = f"/api/groups/{alice_group['id']}/menu"

    assert client.get(base).status_code == 404
    assert (
        client.post(base + "/items", json={"name": "亂加", "price_int": 1}).status_code
        == 404
    )
    assert client.post(base + "/confirm").status_code == 404
    assert client.delete(base).status_code == 404


def test_member_can_read_but_not_edit(client: TestClient) -> None:
    """團員看得到菜單（要點餐），但不能改（BR-09：菜單由團長確認）。"""
    group = _setup(client)
    _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 90}])
    client.cookies.clear()

    token = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "小明"},
    ).json()["member_token"]
    headers = {MEMBER_TOKEN_HEADER: token}
    base = f"/api/groups/{group['id']}/menu"

    assert client.get(base, headers=headers).status_code == 200
    # 改菜單需要帳號身分，團員沒有 → 401
    assert (
        client.post(
            base + "/items",
            json={"name": "我自己加的", "price_int": 1},
            headers=headers,
        ).status_code
        == 401
    )
    assert client.post(base + "/confirm", headers=headers).status_code == 401


def test_member_cannot_read_another_groups_menu(client: TestClient) -> None:
    """團員只能看自己那一團的菜單（FR-03 資料隔離）。"""
    _register(client, "alice@example.com")
    alice_group = _create_group(client, "Alice 的團")
    _create_menu(client, alice_group["id"], [{"name": "雞腿飯", "price_int": 90}])
    other_group = _create_group(client, "另一個團")
    _create_menu(client, other_group["id"], [{"name": "排骨飯", "price_int": 85}])
    client.post("/api/auth/logout")
    client.cookies.clear()

    token = client.post(
        f"/api/groups/invite/{alice_group['invite_token']}/join",
        json={"display_name": "小明"},
    ).json()["member_token"]
    headers = {MEMBER_TOKEN_HEADER: token}

    assert (
        client.get(f"/api/groups/{alice_group['id']}/menu", headers=headers).status_code
        == 200
    )
    assert (
        client.get(f"/api/groups/{other_group['id']}/menu", headers=headers).status_code
        == 404
    )


def test_cannot_touch_items_of_another_groups_menu(client: TestClient) -> None:
    """就算猜到品項編號也改不到別團的菜單。

    ⚠️ 這條在防的是「只用 item_id 查，忘了比對 menu_id」的寫法——
    那種漏洞在本機測試時完全看不出來，因為自己的資料庫只有自己的菜單。
    """
    _register(client, "alice@example.com")
    alice_group = _create_group(client, "Alice 的團")
    alice_menu = _create_menu(
        client, alice_group["id"], [{"name": "雞腿飯", "price_int": 90}]
    )
    alice_item_id = alice_menu["items"][0]["id"]
    client.post("/api/auth/logout")
    client.cookies.clear()

    _register(client, "bob@example.com")
    bob_group = _create_group(client, "Bob 的團")
    _create_menu(client, bob_group["id"])

    # Bob 拿自己的團號、配上 Alice 的品項編號
    response = client.put(
        f"/api/groups/{bob_group['id']}/menu/items/{alice_item_id}",
        json={"name": "被改掉了", "price_int": 1},
    )
    assert response.status_code == 404

    # 確認 Alice 的品項沒被動到
    client.post("/api/auth/logout")
    client.cookies.clear()
    client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": VALID_PASSWORD},
    )
    still = client.get(f"/api/groups/{alice_group['id']}/menu").json()
    assert still["items"][0]["name"] == "雞腿飯"


def test_menu_of_nonexistent_group_is_404(client: TestClient) -> None:
    _register(client)
    assert client.get("/api/groups/999999/menu").status_code == 404


def test_group_without_menu_is_404(client: TestClient) -> None:
    """團存在但還沒建菜單——要能分辨這跟「團不存在」不同。"""
    group = _setup(client)
    response = client.get(f"/api/groups/{group['id']}/menu")

    assert response.status_code == 404
    assert "還沒有菜單" in response.text


# ---------------------------------------------------------------------------
# service 層的規則有沒有真的接上 API
#
# ⚠️ 這幾條容易被誤以為多餘——Pydantic 已經擋掉負價格（ge=0）與空字串
# （min_length=1）了。但 Pydantic 擋不到「只有空白的名稱」：
# "   " 的長度是 3，通得過 min_length=1，要靠 service 層才擋得下來。
# 沒有這些測試的話，哪天有人把 service 的呼叫拿掉也不會有人發現。
# ---------------------------------------------------------------------------


def test_whitespace_only_name_is_rejected_when_adding(client: TestClient) -> None:
    """只有空白的名稱通得過 Pydantic，要靠 service 層擋。"""
    group = _setup(client)
    _create_menu(client, group["id"])

    response = client.post(
        f"/api/groups/{group['id']}/menu/items",
        json={"name": "   ", "price_int": 60},
    )
    assert response.status_code == 422
    assert "不能是空白" in response.text


def test_whitespace_only_name_is_rejected_when_updating(client: TestClient) -> None:
    group = _setup(client)
    menu = _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 90}])
    item_id = menu["items"][0]["id"]

    response = client.put(
        f"/api/groups/{group['id']}/menu/items/{item_id}",
        json={"name": "  ", "price_int": 90},
    )
    assert response.status_code == 422
    assert "不能是空白" in response.text


def test_cannot_delete_menu_once_someone_ordered(
    client: TestClient, db_session: Session
) -> None:
    """有人點過餐就不能刪菜單。

    ⚠️ 硬刪會留下指向不存在品項的訂單，拆帳時查不到東西。
    資料庫的外鍵也會擋，但那會變成 500；在 API 層先擋是為了回一個
    人看得懂的 409。

    📌 訂單的 API 還沒做（那是 B 的工作），所以這裡直接寫資料庫建出
    「已經有人點餐」的狀態。這樣測的是 menus.py 的判斷，不依賴尚未存在的功能。
    """
    group = _setup(client)
    menu = _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 90}])
    item_id = menu["items"][0]["id"]

    member = db_session.scalar(
        select(GroupMember).where(GroupMember.group_id == group["id"])
    )
    assert member is not None
    order = Order(group_member_id=member.id)
    db_session.add(order)
    db_session.flush()
    db_session.add(
        OrderItem(order_id=order.id, menu_item_id=item_id, qty=1, subtotal_int=90)
    )
    db_session.flush()

    response = client.delete(f"/api/groups/{group['id']}/menu")
    assert response.status_code == 409
    assert "已經有人點餐" in response.text


def test_cannot_reopen_menu_once_someone_ordered(
    client: TestClient, db_session: Session
) -> None:
    """有人點過餐就不能退回草稿——團員會看到自己點的東西改名或消失。"""
    group = _setup(client)
    menu = _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 90}])
    item_id = menu["items"][0]["id"]
    client.post(f"/api/groups/{group['id']}/menu/confirm")

    member = db_session.scalar(
        select(GroupMember).where(GroupMember.group_id == group["id"])
    )
    assert member is not None
    order = Order(group_member_id=member.id)
    db_session.add(order)
    db_session.flush()
    db_session.add(
        OrderItem(order_id=order.id, menu_item_id=item_id, qty=1, subtotal_int=90)
    )
    db_session.flush()

    response = client.post(f"/api/groups/{group['id']}/menu/reopen")
    assert response.status_code == 422
    assert "已經有人點餐" in response.text


# ---------------------------------------------------------------------------
# 回應要帶著「現在能不能退回」，讓畫面不必自己猜
# ---------------------------------------------------------------------------


def test_draft_menu_cannot_be_reopened(client: TestClient) -> None:
    """草稿本來就是草稿，can_reopen 要是 false（不該顯示退回按鈕）。"""
    group = _setup(client)
    menu = _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 90}])

    assert menu["can_reopen"] is False
    assert menu["order_item_count"] == 0


def test_confirmed_menu_can_be_reopened_before_anyone_orders(
    client: TestClient,
) -> None:
    group = _setup(client)
    _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 90}])

    confirmed = client.post(f"/api/groups/{group['id']}/menu/confirm").json()

    assert confirmed["can_reopen"] is True


def test_can_reopen_turns_false_once_someone_orders(
    client: TestClient, db_session: Session
) -> None:
    """有人點餐之後，畫面就不該再顯示「退回草稿」按鈕。

    ⚠️ 這是使用者 2026-09-23 實際測試時提出的問題：畫面說「確認後不能修改」
    卻又給了一顆能改的按鈕，看起來自相矛盾。
    真正的規則是「還沒有人點餐時才能退回」，而畫面必須把這個條件反映出來。
    """
    group = _setup(client)
    menu = _create_menu(client, group["id"], [{"name": "雞腿飯", "price_int": 90}])
    item_id = menu["items"][0]["id"]
    confirmed = client.post(f"/api/groups/{group['id']}/menu/confirm").json()
    assert confirmed["can_reopen"] is True

    member = db_session.scalar(
        select(GroupMember).where(GroupMember.group_id == group["id"])
    )
    assert member is not None
    order = Order(group_member_id=member.id)
    db_session.add(order)
    db_session.flush()
    db_session.add(
        OrderItem(order_id=order.id, menu_item_id=item_id, qty=1, subtotal_int=90)
    )
    db_session.flush()

    after = client.get(f"/api/groups/{group['id']}/menu").json()

    assert after["order_item_count"] == 1
    assert after["can_reopen"] is False
