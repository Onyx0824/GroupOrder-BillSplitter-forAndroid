"""訂單 API 測試（UC-06、UC-07、FR-08~12、BR-03、BR-04）。

兩個重點：

1. **截單有沒有真的被強制執行**（BR-03）——這是整個 B 最關鍵的規則，
   而且它很容易被繞過（漏叫一次 `enforce_cutoff` 就破功）
2. **授權**——誰能看誰的訂單，跨團會不會外洩
"""

from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.routers.orders as orders_router
from app.dependencies import MEMBER_TOKEN_HEADER
from app.models.core import Group
from app.services import auth_service, order_service

VALID_PASSWORD = "a-good-password"


# ---------------------------------------------------------------------------
# 前置資料
# ---------------------------------------------------------------------------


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


def _setup_orderable_group(client: TestClient) -> dict[str, Any]:
    """建好「團長 ＋ 團 ＋ 已確認的菜單」，回傳團的資料加上品項編號。

    這是點餐的完整前置條件（UC-06），幾乎每個測試都需要。
    """
    _register(client)
    group = _create_group(client)
    menu = client.post(
        f"/api/groups/{group['id']}/menu",
        json={
            "source": "MANUAL",
            "items": [
                {"name": "雞腿飯", "price_int": 90},
                {"name": "排骨飯", "price_int": 85},
            ],
        },
    ).json()
    client.post(f"/api/groups/{group['id']}/menu/confirm")
    return {**group, "item_ids": [i["id"] for i in menu["items"]]}


def _join_as_member(
    client: TestClient, group: dict[str, Any], name: str = "小明"
) -> dict[str, str]:
    """以團員身分加入，回傳可以直接用的 header。"""
    token = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": name},
    ).json()["member_token"]
    return {MEMBER_TOKEN_HEADER: token}


def _expire(db_session: Session, group_id: int) -> None:
    """把團的截止時間改成一小時前，模擬「時間自然流逝到截止」。

    建團時不能把截止時間設在過去（會被擋），所以只能直接改資料庫。
    `client` 與 `db_session` 共用同一條交易，所以 API 那邊讀得到。
    """
    group = db_session.get(Group, group_id)
    assert group is not None
    group.cutoff_at = auth_service.utc_now() - timedelta(hours=1)
    db_session.flush()


# ---------------------------------------------------------------------------
# 點餐（UC-06）
# ---------------------------------------------------------------------------


def test_member_can_place_an_order(client: TestClient) -> None:
    """團員點餐，訂單先進草稿（BR-08 的精神：未確認不算數）。"""
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)

    response = client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 2}]},
        headers=headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "DRAFT"
    assert body["display_name"] == "小明"
    assert body["total_int"] == 180  # 90 × 2
    assert body["items"][0]["name"] == "雞腿飯"  # 名稱有 join 出來
    assert body["can_modify"] is True


def test_subtotal_is_a_snapshot_not_a_live_lookup(client: TestClient) -> None:
    """訂單金額是下單當下的快照，之後改菜單價格不會變動。

    ⚠️ 這條是拆帳正確性的基礎。如果金額是「每次讀取時用現在的菜單價重算」，
    團長事後改一個價格就會讓已經談好的金額全部變動，
    而團員完全不知情。
    """
    group = _setup_orderable_group(client)
    item_id = group["item_ids"][0]
    client.cookies.clear()
    headers = _join_as_member(client, group)
    client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": item_id, "qty": 1}]},
        headers=headers,
    )

    # 團長退回草稿、改價、再確認
    client.post(
        "/api/auth/login",
        json={"email": "leader@example.com", "password": VALID_PASSWORD},
    )
    client.post(f"/api/groups/{group['id']}/menu/reopen")
    client.put(
        f"/api/groups/{group['id']}/menu/items/{item_id}",
        json={"name": "雞腿飯", "price_int": 200},
    )
    client.post(f"/api/groups/{group['id']}/menu/confirm")
    client.post("/api/auth/logout")
    client.cookies.clear()

    after = client.get(f"/api/groups/{group['id']}/orders/mine", headers=headers).json()
    assert after["total_int"] == 90, "訂單金額不該跟著菜單改動"


def test_options_note_is_kept(client: TestClient) -> None:
    """客製化備註（少冰、半糖）要存下來給團長看。"""
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)

    body = client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={
            "items": [
                {
                    "menu_item_id": group["item_ids"][0],
                    "qty": 1,
                    "options_note": "  不要辣  ",
                }
            ]
        },
        headers=headers,
    ).json()

    assert body["items"][0]["options_note"] == "不要辣"  # 前後空白去掉


def test_same_item_for_different_recipients_stays_separate(client: TestClient) -> None:
    """代訂：同一個品項替不同人點，數量、備註、名稱都要分開保存（UX 計畫問題 8）。

    ⚠️ 這條要擋的是 #37 時的做法：前端把同品項的數量加總、備註用「；」串起來，
    結果團長只看到「雞腿飯 2 份，不辣；加辣」，分不出哪份要不辣。
    """
    group = _setup_orderable_group(client)
    chicken = group["item_ids"][0]
    client.cookies.clear()
    headers = _join_as_member(client, group, "小華")
    url = f"/api/groups/{group['id']}/orders/mine"

    saved = client.put(
        url,
        json={
            "items": [
                {"menu_item_id": chicken, "qty": 1, "options_note": "不辣"},
                {
                    "menu_item_id": chicken,
                    "qty": 1,
                    "options_note": "加辣",
                    "recipient_name": "  小明  ",
                },
                # 空白名稱等於沒填，算下單者自己的份
                {"menu_item_id": chicken, "qty": 1, "recipient_name": "   "},
            ]
        },
        headers=headers,
    )

    assert saved.status_code == 200, saved.text
    reread = client.get(url, headers=headers).json()
    items = [
        (i["recipient_name"], i["qty"], i["options_note"]) for i in reread["items"]
    ]
    assert items == [(None, 1, "不辣"), ("小明", 1, "加辣"), (None, 1, None)]
    # 付款一律算在下單者身上：三份都在小華這一張訂單裡
    assert reread["display_name"] == "小華"
    assert reread["total_int"] == 270


def test_recipient_name_length_limit(client: TestClient) -> None:
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)
    too_long = "名" * (order_service.MAX_RECIPIENT_NAME_LENGTH + 1)

    response = client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={
            "items": [
                {
                    "menu_item_id": group["item_ids"][0],
                    "qty": 1,
                    "recipient_name": too_long,
                }
            ]
        },
        headers=headers,
    )

    assert response.status_code == 422


def test_upsert_replaces_the_whole_order(client: TestClient) -> None:
    """再送一次會整份取代，不是累加。

    心智模型是「我的這一單」——使用者在草稿上加加減減，
    不會期待按兩次就變成兩倍。
    """
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)
    url = f"/api/groups/{group['id']}/orders/mine"

    client.put(
        url,
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 2}]},
        headers=headers,
    )
    body = client.put(
        url,
        json={"items": [{"menu_item_id": group["item_ids"][1], "qty": 1}]},
        headers=headers,
    ).json()

    assert len(body["items"]) == 1
    assert body["items"][0]["name"] == "排骨飯"
    assert body["total_int"] == 85


def test_cannot_order_before_menu_is_confirmed(client: TestClient) -> None:
    """菜單還在草稿就不能點（UC-06 前置條件）。"""
    _register(client)
    group = _create_group(client)
    menu = client.post(
        f"/api/groups/{group['id']}/menu",
        json={"source": "MANUAL", "items": [{"name": "雞腿飯", "price_int": 90}]},
    ).json()
    client.cookies.clear()
    headers = _join_as_member(client, group)

    response = client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": menu["items"][0]["id"], "qty": 1}]},
        headers=headers,
    )
    assert response.status_code == 422
    assert "還沒確認菜單" in response.text


def test_cannot_order_an_item_from_another_groups_menu(client: TestClient) -> None:
    """就算猜到品項編號也點不到別團的東西。

    ⚠️ 這條防的是「只檢查 menu_item_id 存不存在、忘了比對屬於哪個菜單」——
    那種漏洞在本機測試時看不出來，因為自己的資料庫只有自己的菜單。
    """
    _register(client, "alice@example.com")
    alice_group = _create_group(client, "Alice 的團")
    alice_menu = client.post(
        f"/api/groups/{alice_group['id']}/menu",
        json={
            "source": "MANUAL",
            "items": [{"name": "只有 Alice 有", "price_int": 50}],
        },
    ).json()
    client.post(f"/api/groups/{alice_group['id']}/menu/confirm")

    bob_group = _create_group(client, "Bob 的團")
    client.post(
        f"/api/groups/{bob_group['id']}/menu",
        json={"source": "MANUAL", "items": [{"name": "Bob 的餐", "price_int": 60}]},
    )
    client.post(f"/api/groups/{bob_group['id']}/menu/confirm")
    client.cookies.clear()
    headers = _join_as_member(client, bob_group, "小華")

    response = client.put(
        f"/api/groups/{bob_group['id']}/orders/mine",
        json={"items": [{"menu_item_id": alice_menu["items"][0]["id"], "qty": 1}]},
        headers=headers,
    )
    assert response.status_code == 422
    assert "不在這個團的菜單裡" in response.text


# ---------------------------------------------------------------------------
# 狀態機在真實流程裡（BR-04、UC-07）
# ---------------------------------------------------------------------------


def test_submit_then_edit_returns_to_draft(client: TestClient) -> None:
    """送出後再改內容，訂單回到草稿（UC-07）。"""
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)
    url = f"/api/groups/{group['id']}/orders/mine"

    client.put(
        url,
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
        headers=headers,
    )
    assert client.post(url + "/submit", headers=headers).json()["status"] == "CONFIRMED"

    edited = client.put(
        url,
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 3}]},
        headers=headers,
    ).json()
    assert edited["status"] == "DRAFT"
    assert edited["total_int"] == 270


def test_cancel_is_terminal(client: TestClient) -> None:
    """取消之後不能復活，連讀都讀不到（要重點就建新的一張）。"""
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)
    url = f"/api/groups/{group['id']}/orders/mine"

    client.put(
        url,
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
        headers=headers,
    )
    client.post(url + "/submit", headers=headers)
    assert client.post(url + "/cancel", headers=headers).json()["status"] == "CANCELLED"

    # 取消的訂單不再是「我的訂單」
    assert client.get(url, headers=headers).status_code == 404


def test_cannot_submit_twice(client: TestClient) -> None:
    """重複送出要被擋（BR-04：CONFIRMED → CONFIRMED 不合法）。"""
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)
    url = f"/api/groups/{group['id']}/orders/mine"

    client.put(
        url,
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
        headers=headers,
    )
    client.post(url + "/submit", headers=headers)

    assert client.post(url + "/submit", headers=headers).status_code == 422


# ---------------------------------------------------------------------------
# 截單（BR-03、FR-11、ADR-0009）—— 這一節是重點
# ---------------------------------------------------------------------------


def test_reading_after_cutoff_locks_confirmed_orders(
    client: TestClient, db_session: Session
) -> None:
    """過了截止時間，**光是讀取**就會把已送出的訂單鎖起來（ADR-0009 惰性轉換）。

    這是「系統自動執行」的實作方式：沒有排程，靠任何一次存取來觸發。
    """
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)
    url = f"/api/groups/{group['id']}/orders/mine"
    client.put(
        url,
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
        headers=headers,
    )
    client.post(url + "/submit", headers=headers)

    _expire(db_session, group["id"])

    body = client.get(url, headers=headers).json()
    assert body["status"] == "LOCKED"
    assert body["can_modify"] is False


def test_draft_orders_are_not_locked(client: TestClient, db_session: Session) -> None:
    """草稿不會被鎖成 LOCKED——它從來沒有成立過。

    ⚠️ 如果連草稿也鎖，拆帳會把一張「使用者點開畫面但沒送出」的空訂單
    算進去，那個人就會莫名其妙收到帳單。
    """
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)
    url = f"/api/groups/{group['id']}/orders/mine"
    client.put(
        url,
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
        headers=headers,
    )

    _expire(db_session, group["id"])

    body = client.get(url, headers=headers).json()
    assert body["status"] == "DRAFT"
    assert body["can_modify"] is False  # 還是不能改，因為過了截止時間


def test_cannot_order_or_modify_after_cutoff(
    client: TestClient, db_session: Session
) -> None:
    """截止後點餐、送出、取消一律被拒（BR-03）。"""
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)
    url = f"/api/groups/{group['id']}/orders/mine"
    client.put(
        url,
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
        headers=headers,
    )
    client.post(url + "/submit", headers=headers)

    _expire(db_session, group["id"])

    payload = {"items": [{"menu_item_id": group["item_ids"][0], "qty": 5}]}
    assert client.put(url, json=payload, headers=headers).status_code == 422
    assert client.post(url + "/submit", headers=headers).status_code == 422
    assert client.post(url + "/cancel", headers=headers).status_code == 422


def test_leader_cannot_unlock_either(client: TestClient, db_session: Session) -> None:
    """BR-03 明文規定團長也無權在截止後解鎖。

    這是整個截單機制存在的意義——規則由系統強制執行，不是由人判斷。
    團長自己也點了餐的情況下，他一樣改不動。
    """
    group = _setup_orderable_group(client)
    url = f"/api/groups/{group['id']}/orders/mine"
    # 團長也可以有自己的訂單（他也要吃飯）
    client.put(url, json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]})
    client.post(url + "/submit")

    _expire(db_session, group["id"])

    assert client.post(url + "/cancel").status_code == 422
    assert client.get(url).json()["status"] == "LOCKED"


# ---------------------------------------------------------------------------
# 訂單看板（FR-12）
# ---------------------------------------------------------------------------


def test_board_shows_all_orders_with_totals(client: TestClient) -> None:
    """團長看得到全團訂單與加總（FR-12）。"""
    group = _setup_orderable_group(client)
    board_url = f"/api/groups/{group['id']}/orders"
    leader_cookies = dict(client.cookies)

    # 兩個團員各點一份
    client.cookies.clear()
    ming = _join_as_member(client, group, "小明")
    client.put(
        f"{board_url}/mine",
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
        headers=ming,
    )
    client.post(f"{board_url}/mine/submit", headers=ming)

    hua = _join_as_member(client, group, "小華")
    client.put(
        f"{board_url}/mine",
        json={"items": [{"menu_item_id": group["item_ids"][1], "qty": 2}]},
        headers=hua,
    )
    # 小華只存草稿，沒送出

    client.cookies.update(leader_cookies)
    board = client.get(board_url).json()

    assert len(board["orders"]) == 2
    # ⚠️ 這是整個看板最重要的一條斷言（2026-09-26 修正前是錯的）。
    #
    # 「要訂多少」只能算已送出的。草稿的人如果最後沒按送出，
    # 截單後那筆不會成立（草稿不會自動送出）——把它加進總額的話，
    # 團長會照著多訂，差額自己吸收。
    assert board["submitted_total_int"] == 90, "只有小明那張送出了"
    assert board["draft_total_int"] == 170, "小華的草稿要分開列，不能混進去"
    assert board["submitted_count"] == 1
    assert board["draft_count"] == 1
    assert board["is_past_cutoff"] is False
    # 兩張訂單都要列出來——團長需要看到草稿才知道該催誰
    assert sorted(o["display_name"] for o in board["orders"]) == ["小明", "小華"]


def test_board_marks_the_leaders_own_order(client: TestClient) -> None:
    """看板上要分得出哪一張是團長自己點的（2026-09-30 實測回饋）。

    團長的 display_name 是他註冊用的 email，前端直接顯示會出現
    「demo@example.com」這種看不懂的名字，要靠 is_leader 改顯示成「你（團長）」。
    """
    group = _setup_orderable_group(client)
    board_url = f"/api/groups/{group['id']}/orders"
    leader_cookies = dict(client.cookies)

    # 團長靠登入的 cookie 點餐（他沒有團員 token）
    client.put(
        f"{board_url}/mine",
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
    )

    client.cookies.clear()
    ming = _join_as_member(client, group)
    client.put(
        f"{board_url}/mine",
        json={"items": [{"menu_item_id": group["item_ids"][1], "qty": 1}]},
        headers=ming,
    )

    client.cookies.update(leader_cookies)
    orders = client.get(board_url).json()["orders"]

    by_name = {o["display_name"]: o["is_leader"] for o in orders}
    assert by_name == {"leader@example.com": True, "小明": False}


def test_board_requires_leader(client: TestClient) -> None:
    """團員看不到全團訂單（他只能看自己的）。"""
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)

    assert (
        client.get(f"/api/groups/{group['id']}/orders", headers=headers).status_code
        == 401
    )


def test_another_leader_cannot_see_your_board(client: TestClient) -> None:
    """別團的團長看不到你的訂單看板，而且是 404 不是 403。"""
    _register(client, "alice@example.com")
    alice_group = _create_group(client, "Alice 的團")
    client.post("/api/auth/logout")
    client.cookies.clear()

    _register(client, "bob@example.com")
    assert client.get(f"/api/groups/{alice_group['id']}/orders").status_code == 404


def test_board_locks_orders_after_cutoff(
    client: TestClient, db_session: Session
) -> None:
    """團長打開看板時也會觸發截單（看板沒經過 CutoffGroup，要自己呼叫）。

    ⚠️ 這條是針對一個實際的疏漏風險：看板用的是 `require_group_leader`
    取團，不會自動跑 `enforce_cutoff`。漏掉的話團長在截止後打開看板，
    會看到訂單還是「已送出」而不是「已鎖定」。
    """
    group = _setup_orderable_group(client)
    board_url = f"/api/groups/{group['id']}/orders"
    leader_cookies = dict(client.cookies)

    client.cookies.clear()
    headers = _join_as_member(client, group)
    client.put(
        f"{board_url}/mine",
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
        headers=headers,
    )
    client.post(f"{board_url}/mine/submit", headers=headers)

    _expire(db_session, group["id"])
    client.cookies.update(leader_cookies)

    board = client.get(board_url).json()
    assert board["is_past_cutoff"] is True
    assert board["orders"][0]["status"] == "LOCKED"


# ---------------------------------------------------------------------------
# 授權
# ---------------------------------------------------------------------------


def test_member_cannot_touch_another_groups_orders(client: TestClient) -> None:
    """團員只能動自己那一團的訂單（FR-03 資料隔離）。"""
    _register(client, "alice@example.com")
    first = _create_group(client, "第一團")
    client.post(
        f"/api/groups/{first['id']}/menu",
        json={"source": "MANUAL", "items": [{"name": "餐點", "price_int": 50}]},
    )
    client.post(f"/api/groups/{first['id']}/menu/confirm")
    second = _create_group(client, "第二團")
    client.cookies.clear()

    headers = _join_as_member(client, first, "小明")

    assert (
        client.get(
            f"/api/groups/{second['id']}/orders/mine", headers=headers
        ).status_code
        == 404
    )


def test_anonymous_cannot_order(client: TestClient) -> None:
    """沒有任何身分不能點餐。"""
    group = _setup_orderable_group(client)
    client.cookies.clear()

    response = client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
    )
    assert response.status_code == 401


def test_order_with_no_items_is_rejected(client: TestClient) -> None:
    """空訂單沒有意義——不想點就不要建，或取消。"""
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)

    response = client.put(
        f"/api/groups/{group['id']}/orders/mine", json={"items": []}, headers=headers
    )
    assert response.status_code == 422


def test_reading_order_before_placing_one_is_404(client: TestClient) -> None:
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)

    response = client.get(f"/api/groups/{group['id']}/orders/mine", headers=headers)
    assert response.status_code == 404
    assert "還沒有訂單" in response.text


# ---------------------------------------------------------------------------
# 錯誤路徑：平常跑不到，但出事時要給對訊息
# ---------------------------------------------------------------------------


def test_cannot_order_before_menu_exists(client: TestClient) -> None:
    """團還沒建菜單就點餐——訊息要說「還沒建立菜單」而不是「找不到」。

    ⚠️ 這跟「菜單還在草稿」是不同的情況，團員要分得出來該等什麼。
    """
    _register(client)
    group = _create_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)

    response = client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": 1, "qty": 1}]},
        headers=headers,
    )
    assert response.status_code == 422
    assert "還沒建立菜單" in response.text


def test_cannot_edit_a_locked_order_even_when_reading_first(
    client: TestClient, db_session: Session
) -> None:
    """已鎖定的訂單不能用「再送一次 upsert」的方式偷改。

    ⚠️ 這條走的是 upsert 裡的 `ensure_can_modify` 分支——跟
    `test_cannot_order_or_modify_after_cutoff` 不同：那一條是被
    「已過截止時間」擋下來，這一條是訂單狀態本身已經是終態。
    兩道防線都要有，因為時間判斷與狀態判斷可能不同步（惰性轉換）。
    """
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)
    url = f"/api/groups/{group['id']}/orders/mine"
    client.put(
        url,
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
        headers=headers,
    )
    client.post(url + "/submit", headers=headers)

    # 先讓它被鎖定，再把截止時間改回未來——模擬「狀態已鎖但時間看起來還沒到」
    _expire(db_session, group["id"])
    client.get(url, headers=headers)  # 觸發惰性轉換，訂單變 LOCKED
    stored = db_session.get(Group, group["id"])
    assert stored is not None
    stored.cutoff_at = auth_service.utc_now() + timedelta(hours=1)
    db_session.flush()

    response = client.put(
        url,
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 9}]},
        headers=headers,
    )
    assert response.status_code == 422
    assert "已鎖定" in response.text


def test_qty_over_the_limit_is_rejected(client: TestClient) -> None:
    """數量上限擋住打錯的情況。

    ⚠️ Pydantic 的 `le=MAX_ITEM_QTY` 會先擋下來（422），
    這條測的是「規則真的有接上」，而不是只寫在 service 裡沒人叫。
    """
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)

    response = client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1000}]},
        headers=headers,
    )
    assert response.status_code == 422


def test_submit_and_cancel_need_an_existing_order(client: TestClient) -> None:
    """還沒點餐就按送出／取消，要回 404 而不是默默成功。"""
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)
    url = f"/api/groups/{group['id']}/orders/mine"

    assert client.post(url + "/submit", headers=headers).status_code == 404
    assert client.post(url + "/cancel", headers=headers).status_code == 404


def test_service_errors_become_422_not_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """service 丟出的 ValueError 要被轉成 422，不能變成 500。

    ⚠️ 這條走的是一段**目前從 API 到不了的防護**：Pydantic 已經先擋掉
    所有壞輸入（qty 的範圍、備註長度），所以 service 層的檢查在正常情況下
    不會觸發。

    那段防護仍然該留著——AGENTS.md 3.4 的分層原則是 service 不能假設
    呼叫端驗證過。但「留著」不等於「寫對了」，所以用 monkeypatch 讓它
    真的丟一次，確認 router 有接住並轉成可讀的 422 而不是讓例外冒出去。
    """

    def _boom(unit_price_int: int, qty: int) -> int:
        raise ValueError("測試用的計算失敗")

    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)
    monkeypatch.setattr(order_service, "calculate_subtotal", _boom)

    response = client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
        headers=headers,
    )

    assert response.status_code == 422
    assert "測試用的計算失敗" in response.text


# ---------------------------------------------------------------------------
# 看板的金額分流（2026-09-26）
#
# 使用者看畫面時發現「餐點總額」把草稿也算進去了。那不只是顯示問題——
# 團長會照著那個數字跟店家訂餐，而草稿的人如果最後沒送出，
# 截單後那筆不會成立，差額由團長自己吸收。
# ---------------------------------------------------------------------------


def test_draft_orders_never_count_toward_what_to_buy(client: TestClient) -> None:
    """草稿金額絕對不能混進「要訂多少」。

    這條用三種狀態一起測：已送出、草稿、已取消。
    只有已送出的那筆該進 `submitted_total_int`。
    """
    group = _setup_orderable_group(client)
    board_url = f"/api/groups/{group['id']}/orders"
    leader_cookies = dict(client.cookies)
    client.cookies.clear()

    # 送出的：90 元
    ming = _join_as_member(client, group, "已送出的人")
    client.put(
        f"{board_url}/mine",
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
        headers=ming,
    )
    client.post(f"{board_url}/mine/submit", headers=ming)

    # 草稿的：85 元（不該算進去）
    hua = _join_as_member(client, group, "還在草稿的人")
    client.put(
        f"{board_url}/mine",
        json={"items": [{"menu_item_id": group["item_ids"][1], "qty": 1}]},
        headers=hua,
    )

    # 取消的：送出後又取消，完全不該出現
    mei = _join_as_member(client, group, "取消掉的人")
    client.put(
        f"{board_url}/mine",
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 5}]},
        headers=mei,
    )
    client.post(f"{board_url}/mine/submit", headers=mei)
    client.post(f"{board_url}/mine/cancel", headers=mei)

    client.cookies.update(leader_cookies)
    board = client.get(board_url).json()

    assert board["submitted_total_int"] == 90, "只有真的送出的才算"
    assert board["draft_total_int"] == 85
    assert board["submitted_count"] == 1
    assert board["draft_count"] == 1
    # 已取消的連列都不列——那個人退出了這次團購
    assert [o["display_name"] for o in board["orders"]] == [
        "已送出的人",
        "還在草稿的人",
    ]


def test_draft_totals_are_zero_when_everyone_submitted(client: TestClient) -> None:
    """全部都送出時，草稿相關的數字是 0（畫面才不會顯示多餘的提醒）。"""
    group = _setup_orderable_group(client)
    board_url = f"/api/groups/{group['id']}/orders"
    leader_cookies = dict(client.cookies)
    client.cookies.clear()

    headers = _join_as_member(client, group, "小明")
    client.put(
        f"{board_url}/mine",
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 2}]},
        headers=headers,
    )
    client.post(f"{board_url}/mine/submit", headers=headers)

    client.cookies.update(leader_cookies)
    board = client.get(board_url).json()

    assert board["submitted_total_int"] == 180
    assert board["draft_total_int"] == 0
    assert board["draft_count"] == 0


def test_locked_orders_still_count_as_submitted(
    client: TestClient, db_session: Session
) -> None:
    """截單後訂單變成 LOCKED，那仍然算「已送出」。

    ⚠️ 這條在防止「只比對 CONFIRMED」的寫法——截單之後所有已送出的訂單
    都會轉成 LOCKED，只認 CONFIRMED 的話總額會突然變成 0，
    而那正是團長最需要這個數字的時刻（他要去結帳了）。
    """
    group = _setup_orderable_group(client)
    board_url = f"/api/groups/{group['id']}/orders"
    leader_cookies = dict(client.cookies)
    client.cookies.clear()

    headers = _join_as_member(client, group, "小明")
    client.put(
        f"{board_url}/mine",
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 1}]},
        headers=headers,
    )
    client.post(f"{board_url}/mine/submit", headers=headers)

    _expire(db_session, group["id"])
    client.cookies.update(leader_cookies)
    board = client.get(board_url).json()

    assert board["is_past_cutoff"] is True
    assert board["orders"][0]["status"] == "LOCKED"
    assert board["submitted_total_int"] == 90, "截單後金額不能歸零"
    assert board["submitted_count"] == 1


# ---------------------------------------------------------------------------
# 團長草稿管理 API（LINE ordering 共用）
# ---------------------------------------------------------------------------


def _create_member_draft(
    client: TestClient, group: dict[str, Any], name: str = "小明"
) -> tuple[dict[str, str], dict[str, Any]]:
    leader_cookies = dict(client.cookies)
    client.cookies.clear()
    headers = _join_as_member(client, group, name)
    response = client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": group["item_ids"][0], "qty": 2}]},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    client.cookies.update(leader_cookies)
    return headers, response.json()


def test_item_summary_includes_confirmed_menu_items_with_zero_rows(
    client: TestClient,
) -> None:
    group = _setup_orderable_group(client)
    _create_member_draft(client, group)

    response = client.get(f"/api/groups/{group['id']}/orders/item-summary")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [
            {
                "menu_item_id": group["item_ids"][0],
                "draft_total_qty": 2,
                "draft_member_count": 1,
            },
            {
                "menu_item_id": group["item_ids"][1],
                "draft_total_qty": 0,
                "draft_member_count": 0,
            },
        ],
        "draft_order_count": 1,
        "draft_item_count": 1,
        "draft_total_int": 180,
    }


def test_item_details_and_leader_patch_return_updated_values(
    client: TestClient,
) -> None:
    group = _setup_orderable_group(client)
    _, order = _create_member_draft(client, group)
    item_id = order["items"][0]["id"]
    url = f"/api/groups/{group['id']}/orders/items"

    details = client.get(f"{url}/{group['item_ids'][0]}/details")
    patched = client.patch(
        f"{url}/{item_id}", json={"qty": 3, "options_note": " 少冰 "}
    )

    assert details.status_code == 200, details.text
    assert details.json()["entries"][0] == {
        "order_item_id": item_id,
        "group_member_id": order["group_member_id"],
        "display_name": "小明",
        "qty": 2,
        "options_note": None,
        "recipient_name": None,
        "subtotal_int": 180,
        "order_status": "DRAFT",
        "can_modify": True,
    }
    assert patched.status_code == 200, patched.text
    assert patched.json()["qty"] == 3
    assert patched.json()["options_note"] == "少冰"
    assert patched.json()["subtotal_int"] == 270


def test_leader_mutations_emit_sanitized_audit_events(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    group = _setup_orderable_group(client)
    _, first = _create_member_draft(client, group, "甲")
    _, second = _create_member_draft(client, group, "乙")
    base = f"/api/groups/{group['id']}/orders"
    audit: list[dict[str, object]] = []

    def capture_audit(_message: str, *, extra: dict[str, object]) -> None:
        audit.append(extra)

    monkeypatch.setattr(orders_router.logger, "info", capture_audit)

    patched = client.patch(
        f"{base}/items/{first['items'][0]['id']}",
        json={"qty": 2, "options_note": "秘密備註"},
    )
    deleted = client.delete(f"{base}/items/{second['items'][0]['id']}")
    submitted = client.post(f"{base}/drafts/submit")

    assert patched.status_code == 200, patched.text
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert submitted.status_code == 200, submitted.text
    assert submitted.json() == {
        "submitted_order_count": 1,
        "submitted_item_count": 1,
        "submitted_total_int": 180,
    }
    board = client.get(base).json()
    assert board["orders"][0]["status"] == "CONFIRMED"
    assert [record["action"] for record in audit] == [
        "update",
        "delete",
        "batch_submit",
    ]
    assert all(record["group_id"] == group["id"] for record in audit)
    assert all(isinstance(record["actor_user_id"], int) for record in audit)
    assert [record["order_item_id"] for record in audit] == [
        first["items"][0]["id"],
        second["items"][0]["id"],
        first["items"][0]["id"],
    ]
    serialized_logs = " ".join(str(record) for record in audit)
    assert "秘密備註" not in serialized_logs
    assert "甲" not in serialized_logs
    assert "乙" not in serialized_logs


@pytest.mark.parametrize(
    "suffix",
    [
        "item-summary",
        "items/1/details",
        "items/1",
        "drafts/submit",
    ],
)
def test_draft_management_endpoints_reject_member_tokens(
    client: TestClient, suffix: str
) -> None:
    group = _setup_orderable_group(client)
    client.cookies.clear()
    headers = _join_as_member(client, group)
    method = (
        "patch"
        if suffix == "items/1"
        else "post"
        if suffix == "drafts/submit"
        else "get"
    )
    kwargs: dict[str, Any] = {"headers": headers}
    if method == "patch":
        kwargs["json"] = {"qty": 1, "options_note": None}

    response = getattr(client, method)(
        f"/api/groups/{group['id']}/orders/{suffix}", **kwargs
    )

    assert response.status_code in {401, 404}


def test_draft_management_hides_foreign_group_ids(client: TestClient) -> None:
    _register(client, "alice@example.com")
    alice = _create_group(client, "Alice 團")
    client.post("/api/auth/logout")
    client.cookies.clear()
    _register(client, "bob@example.com")

    assert (
        client.get(f"/api/groups/{alice['id']}/orders/item-summary").status_code == 404
    )
    assert (
        client.get(f"/api/groups/{alice['id']}/orders/items/1/details").status_code
        == 404
    )
