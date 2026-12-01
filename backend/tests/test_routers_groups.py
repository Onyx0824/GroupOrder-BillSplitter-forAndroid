"""建團、看團列表、加入團的 API 測試（UC-02、UC-03、UC-05）。

重點在只存在於 HTTP 層的行為：狀態碼、資料隔離（FR-03）、
不該外流的欄位有沒有外流。
"""

from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dependencies import MEMBER_TOKEN_HEADER
from app.models.core import Group, GroupMember, RoleEnum
from app.models.order import Order, OrderStatus
from app.services import auth_service

VALID_PASSWORD = "a-good-password"


def _register(client: TestClient, email: str = "leader@example.com") -> None:
    response = client.post(
        "/api/auth/register", json={"email": email, "password": VALID_PASSWORD}
    )
    assert response.status_code == 201, response.text


def _login(client: TestClient, email: str = "leader@example.com") -> None:
    """重新拿回團長的 cookie。

    測團員行為時要 `client.cookies.clear()`（不然 `get_current_actor`
    會以帳號身分優先，測不到團員那條路徑），清掉之後就得用這個補回來。
    """
    response = client.post(
        "/api/auth/login", json={"email": email, "password": VALID_PASSWORD}
    )
    assert response.status_code == 200, response.text


def _future(hours: int = 6) -> str:
    """產生一個未來的 ISO 8601 時間字串，帶時區。"""
    return (auth_service.utc_now() + timedelta(hours=hours)).isoformat()


def _create_group(
    client: TestClient, name: str = "午餐團", **overrides: Any
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": name,
        "store_name": "巷口便當",
        "cutoff_at": _future(),
    }
    payload.update(overrides)
    response = client.post("/api/groups", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# ---------------------------------------------------------------------------
# 建團（UC-03）
# ---------------------------------------------------------------------------


def test_create_group_makes_creator_the_leader(client: TestClient) -> None:
    """建團的人自動成為團長（BR-01），而且團會出現在他的列表裡。"""
    _register(client)
    created = _create_group(client)

    assert created["name"] == "午餐團"
    assert created["is_past_cutoff"] is False
    assert created["invite_token"]  # 邀請碼有產生出來

    mine = client.get("/api/groups").json()
    assert [g["id"] for g in mine] == [created["id"]]


def test_create_group_requires_login(client: TestClient) -> None:
    """沒登入不能建團（UC-03 前置條件）。"""
    response = client.post(
        "/api/groups",
        json={"name": "午餐團", "store_name": "巷口便當", "cutoff_at": _future()},
    )
    assert response.status_code == 401


def test_create_group_rejects_past_cutoff(client: TestClient) -> None:
    """截止時間在過去要拒絕（UC-03 例外流程）。

    不擋的話會建出一個誰都不能點餐的團——因為 BR-03 規定截止後
    訂單一律鎖定，團長也無權解鎖，沒有任何補救辦法。
    """
    _register(client)
    past = (auth_service.utc_now() - timedelta(hours=1)).isoformat()

    response = client.post(
        "/api/groups",
        json={"name": "遲到團", "store_name": "巷口便當", "cutoff_at": past},
    )
    assert response.status_code == 422
    assert "晚於現在" in response.text


def test_create_group_rejects_unimplemented_split_method(client: TestClient) -> None:
    """PROPORTIONAL 在列舉裡但沒實作，要在建團時就擋住而不是拆帳時才爆。"""
    _register(client)

    response = client.post(
        "/api/groups",
        json={
            "name": "午餐團",
            "store_name": "巷口便當",
            "cutoff_at": _future(),
            "split_method": "PROPORTIONAL",
        },
    )
    assert response.status_code == 422


def test_each_group_gets_a_distinct_invite_token(client: TestClient) -> None:
    """兩個團的邀請碼不能一樣，否則連結會指到錯的團。"""
    _register(client)
    first = _create_group(client, name="午餐團")
    second = _create_group(client, name="下午茶團")

    assert first["invite_token"] != second["invite_token"]


# ---------------------------------------------------------------------------
# 看我的團（UC-02、FR-03）
# ---------------------------------------------------------------------------


def test_groups_are_isolated_between_users(client: TestClient) -> None:
    """FR-03：各團資料完全隔離，我看不到別人的團。

    這是整份測試裡最重要的一條——查詢少一個 where 條件就會全站外洩，
    而本機資料庫通常只有自己的資料，光靠手動測試很難發現。
    """
    _register(client, "alice@example.com")
    alice_group = _create_group(client, name="Alice 的團")
    client.post("/api/auth/logout")
    client.cookies.clear()

    _register(client, "bob@example.com")
    bob_group = _create_group(client, name="Bob 的團")

    bob_sees = client.get("/api/groups").json()
    assert [g["id"] for g in bob_sees] == [bob_group["id"]]
    assert alice_group["id"] not in [g["id"] for g in bob_sees]


def test_list_groups_requires_login(client: TestClient) -> None:
    assert client.get("/api/groups").status_code == 401


def test_groups_are_listed_newest_first(client: TestClient) -> None:
    """列表照建立時間由新到舊——最近開的團最可能是要操作的那個。"""
    _register(client)
    first = _create_group(client, name="比較早的團")
    second = _create_group(client, name="比較晚的團")

    listed = [g["id"] for g in client.get("/api/groups").json()]
    assert listed == [second["id"], first["id"]]


# ---------------------------------------------------------------------------
# 加入團（UC-05、FR-07、NFR-01）
# ---------------------------------------------------------------------------


def test_preview_needs_no_identity(client: TestClient) -> None:
    """拿著邀請連結、沒有任何身分也能看到這是哪一團（UC-05 第一步）。"""
    _register(client)
    group = _create_group(client)
    client.cookies.clear()  # 變回完全的陌生人

    response = client.get(f"/api/groups/invite/{group['invite_token']}")

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "午餐團"
    assert body["store_name"] == "巷口便當"
    assert body["is_past_cutoff"] is False


def test_preview_does_not_leak_sensitive_fields(client: TestClient) -> None:
    """預覽是唯一不需身分的端點，欄位必須克制。

    特別是 `invite_token` 與 `id` 不該出現——知道邀請碼的人本來就能加入，
    但不需要拿到團的內部 id，那會讓他能去猜其他端點。

    📌 `closed_at` 是 2026-09-27 加進來的（FR-11a）。判斷它可以公開的理由：
    它只是一個時間戳，而看得到這個畫面的人本來就看得到 `cutoff_at`。
    不給的話，點連結進來的人會對著「12:00 截止」的畫面納悶為什麼加不進去——
    那個困惑的成本比一個時間戳的資訊量高得多。
    """
    _register(client)
    group = _create_group(client)
    client.cookies.clear()

    body = client.get(f"/api/groups/invite/{group['invite_token']}").json()

    assert set(body) == {
        "name",
        "store_name",
        "cutoff_at",
        "is_past_cutoff",
        "closed_at",
        # 2026-09-29（D-2）：只是一個時間，團員要知道這團已經結案、不用再付了
        "settled_at",
    }


def test_preview_rejects_unknown_token(client: TestClient) -> None:
    assert client.get("/api/groups/invite/not-a-real-token").status_code == 404


def test_member_can_join_without_an_account(client: TestClient) -> None:
    """團員只填顯示名稱就能加入，全程不經過註冊（FR-07、NFR-01）。"""
    _register(client)
    group = _create_group(client)
    client.cookies.clear()

    response = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "小明"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["display_name"] == "小明"
    assert body["role"] == "MEMBER"
    assert body["group_id"] == group["id"]
    assert body["member_token"]  # 明文 token 只在這裡出現這一次


def test_join_result_token_actually_works(client: TestClient) -> None:
    """拿到的 token 要真的能用來證明身分——不然發了等於沒發。"""
    _register(client)
    group = _create_group(client)
    client.cookies.clear()

    token = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "小明"},
    ).json()["member_token"]

    me = client.get("/api/auth/me", headers={MEMBER_TOKEN_HEADER: token})

    assert me.status_code == 200
    assert me.json()["kind"] == "MEMBER"
    assert me.json()["display"] == "小明"
    assert me.json()["group_id"] == group["id"]


def test_join_trims_whitespace_in_display_name(client: TestClient) -> None:
    """前後空白要去掉，否則「小明」與「小明 」會變成兩個人。"""
    _register(client)
    group = _create_group(client)
    client.cookies.clear()

    body = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "  小明  "},
    ).json()

    assert body["display_name"] == "小明"


def test_join_rejects_blank_display_name(client: TestClient) -> None:
    """只有空白等於沒填。"""
    _register(client)
    group = _create_group(client)
    client.cookies.clear()

    response = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "   "},
    )
    assert response.status_code == 422


def test_join_rejects_unknown_token(client: TestClient) -> None:
    response = client.post(
        "/api/groups/invite/not-a-real-token/join", json={"display_name": "小明"}
    )
    assert response.status_code == 404


def test_cannot_join_after_cutoff(client: TestClient, db_session: Session) -> None:
    """團已截單就不能再加入，並且要說明原因（UC-05 例外流程）。

    建團時不能把截止時間設在過去（會被擋下來），所以這裡先正常建團，
    再直接改資料庫把時間往前挪——模擬「時間自然流逝到截止」。

    `client` 與 `db_session` 共用同一條交易（見 conftest 的 client fixture），
    所以這裡改的資料，API 那邊讀得到。
    """
    _register(client)
    group = _create_group(client)
    assert (
        client.get(f"/api/groups/invite/{group['invite_token']}").json()[
            "is_past_cutoff"
        ]
        is False
    )

    stored = db_session.get(Group, group["id"])
    assert stored is not None
    stored.cutoff_at = auth_service.utc_now() - timedelta(hours=1)
    db_session.flush()

    # 預覽端點要誠實反映已截止的狀態，讓前端能顯示「已截單」而不是照樣給加入按鈕
    assert (
        client.get(f"/api/groups/invite/{group['invite_token']}").json()[
            "is_past_cutoff"
        ]
        is True
    )

    response = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "遲到的小明"},
    )
    assert response.status_code == 409
    assert "截止" in response.text


# ---------------------------------------------------------------------------
# 重複加入（2026-09-23 修正的 bug）
#
# 這組測試釘住的是一個「測試全綠、系統卻是錯的」的情況：
# 重複的成員不會破壞拆帳的核心不變式（Σ split = 實付總額仍然成立），
# 所以 split_service 的 43 個測試全部會過——錢只是被算在不存在的人頭上。
# ---------------------------------------------------------------------------


def test_leader_cannot_join_own_group(client: TestClient) -> None:
    """團長點自己的邀請連結不能把自己變成團員。

    不擋的話，同一個人在 group_member 裡會有「團長 ＋ 團員」兩筆，
    拆帳按人頭平均分時被算兩次。
    ⚠️ 而且團長自己看不出來——get_current_actor() 以帳號身分優先，
    畫面上仍然顯示團長，那個幽靈團員只會在金額算錯時才浮現。
    """
    _register(client)
    group = _create_group(client)

    # 保留 cookie，模擬「團長在同一個瀏覽器點了自己發出去的連結」
    response = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "我也想點餐"},
    )

    assert response.status_code == 409
    assert "團長" in response.text


def test_member_cannot_join_twice_with_the_same_name(client: TestClient) -> None:
    """同一個團裡不能有兩個同名的人。

    顯示名稱是團員唯一的識別依據（他們沒有帳號），團長的收款清單上
    看到兩個「小明」根本分不出誰是誰。
    """
    _register(client)
    group = _create_group(client)
    client.cookies.clear()

    first = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "小明"},
    )
    assert first.status_code == 201

    second = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "小明"},
    )
    assert second.status_code == 409
    assert "小明" in second.text


def test_duplicate_check_ignores_surrounding_whitespace(client: TestClient) -> None:
    """「小明」與「小明 」是同一個人，不能鑽空白的漏洞繞過重複檢查。

    去空白發生在重複檢查之前，順序不能顛倒。
    """
    _register(client)
    group = _create_group(client)
    client.cookies.clear()

    client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "小明"},
    )
    response = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "  小明  "},
    )

    assert response.status_code == 409


def test_same_name_in_different_groups_is_allowed(client: TestClient) -> None:
    """不同團裡可以有同名的人——唯一性是「團內」的，不是全站的。

    全站唯一會讓熱門名字（例如「我」）先搶先贏，那顯然不對。
    """
    _register(client)
    first_group = _create_group(client, name="A 團")
    second_group = _create_group(client, name="B 團")
    client.cookies.clear()

    for group in (first_group, second_group):
        response = client.post(
            f"/api/groups/invite/{group['invite_token']}/join",
            json={"display_name": "小明"},
        )
        assert response.status_code == 201


def test_anonymous_members_without_accounts_do_not_collide(
    client: TestClient, db_session: Session
) -> None:
    """多個不綁帳號的團員（user_id = NULL）可以共存。

    這條在防止把唯一約束加得太嚴——Postgres 把 NULL 視為互不相同，
    所以 (group_id, user_id) 的唯一約束不會影響沒有帳號的團員。
    如果哪天有人改成部分索引或加了 COALESCE，這個測試會紅。
    """
    _register(client)
    group = _create_group(client)
    client.cookies.clear()

    for name in ("小明", "小華", "小美"):
        assert (
            client.post(
                f"/api/groups/invite/{group['invite_token']}/join",
                json={"display_name": name},
            ).status_code
            == 201
        )

    members = db_session.scalars(
        select(GroupMember).where(
            GroupMember.group_id == group["id"],
            GroupMember.user_id.is_(None),
        )
    ).all()
    assert len(members) == 3


def test_split_would_count_each_member_exactly_once(
    client: TestClient, db_session: Session
) -> None:
    """拆帳的輸入裡，每個真實的人只能出現一次。

    這是整組測試真正要保護的東西。拆帳按人頭平均分（BR-06），
    多一筆幽靈成員就多一份沒有人會付的帳單，差額最後由團長吸收。
    """
    _register(client)
    group = _create_group(client)

    # 團長試圖把自己加成團員（應該被擋）
    client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "團長的分身"},
    )
    client.cookies.clear()

    # 兩個真實團員，其中一個重複送出（應該被擋）
    for name in ("小明", "小華", "小明"):
        client.post(
            f"/api/groups/invite/{group['invite_token']}/join",
            json={"display_name": name},
        )

    members = db_session.scalars(
        select(GroupMember).where(GroupMember.group_id == group["id"])
    ).all()

    # 團長 1 ＋ 團員 2 = 3 個人，不是 5 個
    assert len(members) == 3
    assert sum(1 for m in members if m.role is RoleEnum.LEADER) == 1
    assert sorted(m.display_name for m in members if m.role is RoleEnum.MEMBER) == [
        "小明",
        "小華",
    ]


# ---------------------------------------------------------------------------
# 提前結束收單（FR-11a、BR-03a）
# ---------------------------------------------------------------------------


def test_leader_can_close_early(client: TestClient) -> None:
    """團長提前結束收單，團立刻變成已截止（FR-11a）。

    ⚠️ 重點是 `cutoff_at` **沒有被改動**——原訂時間要留著（BR-03a），
    不然團員看不出團長提前結束過。
    """
    _register(client)
    group = _create_group(client)
    assert group["is_past_cutoff"] is False
    assert group["closed_at"] is None

    response = client.post(f"/api/groups/{group['id']}/close")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["is_past_cutoff"] is True
    assert body["closed_at"] is not None
    assert body["cutoff_at"] == group["cutoff_at"]  # 原訂時間原封不動


def test_closing_blocks_further_ordering(client: TestClient) -> None:
    """⚠️ 提前結束之後團員就不能再點餐了（BR-03）。

    這條比「欄位有沒有寫進去」重要得多。`closed_at` 有值但點餐照樣成功，
    等於這個功能根本沒作用——而團長會以為自己已經鎖住訂單，
    然後照著當下的數字去跟店家訂。
    """
    _register(client)
    group = _create_group(client)
    menu = client.post(
        f"/api/groups/{group['id']}/menu",
        json={"source": "MANUAL", "items": [{"name": "雞腿飯", "price_int": 90}]},
    ).json()
    client.post(f"/api/groups/{group['id']}/menu/confirm")
    item_id = menu["items"][0]["id"]

    client.cookies.clear()
    token = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "小明"},
    ).json()["member_token"]
    headers = {MEMBER_TOKEN_HEADER: token}

    # 截單前點得了
    assert (
        client.put(
            f"/api/groups/{group['id']}/orders/mine",
            json={"items": [{"menu_item_id": item_id, "qty": 1}]},
            headers=headers,
        ).status_code
        == 200
    )

    # 團長提前結束
    _login(client)
    assert client.post(f"/api/groups/{group['id']}/close").status_code == 200

    # 截單後點不了
    client.cookies.clear()
    response = client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": item_id, "qty": 2}]},
        headers=headers,
    )

    assert response.status_code == 422
    assert "收單已經結束" in response.json()["detail"]


def test_closing_locks_submitted_orders_immediately(
    client: TestClient, db_session: Session
) -> None:
    """提前結束會**當場**把已送出的訂單鎖成 LOCKED（ADR-0009）。

    ⚠️ **這個測試的第一版是假的，寫法值得記下來。**

    原本是「呼叫 close → 打訂單看板 → 斷言 status 是 LOCKED」，看起來很合理，
    但那條路徑驗不到東西：**訂單看板端點自己也會呼叫 `enforce_cutoff`**
    （ADR-0009 的惰性轉換設計）。所以就算 `close_group` 完全不鎖訂單，
    讀看板的那一刻也會把它鎖起來，測試照樣綠燈。

    把 `close_group` 裡的 `enforce_cutoff(db, group)` 整行刪掉重跑，
    32 個測試**全部通過**——那時才發現這條測試從來沒在測它宣稱的東西。

    改成**直接查資料庫**，中間不經過任何會順手觸發 `enforce_cutoff` 的端點。
    這樣才驗得到「按下結束收單的當下，資料就是一致的」。
    """
    _register(client)
    group = _create_group(client)
    menu = client.post(
        f"/api/groups/{group['id']}/menu",
        json={"source": "MANUAL", "items": [{"name": "雞腿飯", "price_int": 90}]},
    ).json()
    client.post(f"/api/groups/{group['id']}/menu/confirm")
    item_id = menu["items"][0]["id"]

    client.cookies.clear()
    token = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "小明"},
    ).json()["member_token"]
    headers = {MEMBER_TOKEN_HEADER: token}
    client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": item_id, "qty": 1}]},
        headers=headers,
    )
    client.post(f"/api/groups/{group['id']}/orders/mine/submit", headers=headers)

    _login(client)
    client.post(f"/api/groups/{group['id']}/close")

    # ⚠️ 不打任何 API，直接看資料庫——經過端點就會被惰性轉換蓋掉結果。
    #
    # ⚠️ 一定要用 group_id 篩選。測試跑在跟開發共用的那個資料庫上
    # （交易會回滾，但**別人先前 commit 的資料還在**），
    # 不篩的話會撈到手動測試留下的訂單，得到 MultipleResultsFound
    order = db_session.scalars(
        select(Order)
        .join(GroupMember, GroupMember.id == Order.group_member_id)
        .where(GroupMember.group_id == group["id"])
    ).one()
    assert order.status is OrderStatus.LOCKED


def test_closing_does_not_promote_drafts(client: TestClient) -> None:
    """⚠️ 草稿不會因為截單而自動送出，也不會被鎖成 LOCKED。

    這個人從頭到尾沒有按送出，訂單從來沒有成立過。
    自動幫他送出等於替他決定要付錢；鎖成 LOCKED 則會讓拆帳把一張
    沒人承認的訂單算進去。
    """
    _register(client)
    group = _create_group(client)
    menu = client.post(
        f"/api/groups/{group['id']}/menu",
        json={"source": "MANUAL", "items": [{"name": "雞腿飯", "price_int": 90}]},
    ).json()
    client.post(f"/api/groups/{group['id']}/menu/confirm")
    item_id = menu["items"][0]["id"]

    client.cookies.clear()
    token = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "小華"},
    ).json()["member_token"]
    client.put(  # 只建草稿，不送出
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": item_id, "qty": 1}]},
        headers={MEMBER_TOKEN_HEADER: token},
    )

    _login(client)
    client.post(f"/api/groups/{group['id']}/close")

    board = client.get(f"/api/groups/{group['id']}/orders").json()
    assert board["orders"][0]["status"] == "DRAFT"  # 還是草稿
    assert board["submitted_total_int"] == 0  # 不列入「要訂多少」
    assert board["draft_count"] == 1


def test_cannot_close_twice(client: TestClient) -> None:
    """⚠️ 提前結束不可復原，也不能重複按（BR-03a）。

    重複按通常代表前端按鈕沒有在送出後停用，值得當場發現而不是默默成功。
    """
    _register(client)
    group = _create_group(client)
    assert client.post(f"/api/groups/{group['id']}/close").status_code == 200

    response = client.post(f"/api/groups/{group['id']}/close")

    assert response.status_code == 409
    assert "已經結束收單" in response.json()["detail"]


def test_cannot_close_after_the_deadline_passed(
    client: TestClient, db_session: Session
) -> None:
    """原訂時間已經到了就不用再按「提前結束」。

    讓它成功會在紀錄上留下「團長在截止之後還做了一個動作」，那不是事實——
    收單早就結束了，不是他結束的。
    """
    _register(client)
    group = _create_group(client)
    row = db_session.get(Group, group["id"])
    assert row is not None
    row.cutoff_at = auth_service.utc_now() - timedelta(hours=1)
    db_session.flush()

    response = client.post(f"/api/groups/{group['id']}/close")

    assert response.status_code == 409
    assert "原訂的截止時間" in response.json()["detail"]


def test_member_cannot_close_the_group(client: TestClient) -> None:
    """團員不能替團長結束收單（BR-01：一個團只有一位團長）。"""
    _register(client)
    group = _create_group(client)
    client.cookies.clear()
    token = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "小明"},
    ).json()["member_token"]

    response = client.post(
        f"/api/groups/{group['id']}/close",
        headers={MEMBER_TOKEN_HEADER: token},
    )

    assert response.status_code == 401


def test_other_leader_cannot_close_my_group(client: TestClient) -> None:
    """別團的團長來關我的團 → 404（NFR-06 權限隔離）。

    ⚠️ 回 404 不回 403：不讓人用錯誤碼分辨「這個團不存在」與「你沒權限」。
    """
    _register(client, "a@example.com")
    group = _create_group(client)
    client.post("/api/auth/logout")
    _register(client, "b@example.com")

    response = client.post(f"/api/groups/{group['id']}/close")

    assert response.status_code == 404


def test_closed_group_rejects_new_members(client: TestClient) -> None:
    """提前結束之後，邀請連結就不能再加入了（UC-05 例外流程）。

    ⚠️ 預覽畫面也要看得出來——不然點進來的人會對著「12:00 截止」
    的畫面納悶為什麼加不進去。
    """
    _register(client)
    group = _create_group(client)
    client.post(f"/api/groups/{group['id']}/close")
    client.cookies.clear()

    preview = client.get(f"/api/groups/invite/{group['invite_token']}").json()
    assert preview["is_past_cutoff"] is True
    assert preview["closed_at"] is not None

    response = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": "來晚的人"},
    )

    assert response.status_code == 409


# ---------------------------------------------------------------------------
# 團員看得到的團狀態（2026-09-27 依實測回饋新增）
# ---------------------------------------------------------------------------


def _join_member(
    client: TestClient, group: dict[str, Any], name: str
) -> dict[str, str]:
    token = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": name},
    ).json()["member_token"]
    return {MEMBER_TOKEN_HEADER: token}


def test_member_sees_the_group_was_closed_early(client: TestClient) -> None:
    """⚠️ 團長提前結束後，團員**不必按任何按鈕**就能知道（實測回饋）。

    原本團員的點餐頁不抓團的狀態，要等選完品項按送出、被擋下來才知道截單了。
    這支讓點餐頁可以定時問「收單結束了沒、為什麼結束」。
    """
    _register(client)
    group = _create_group(client)
    client.cookies.clear()
    headers = _join_member(client, group, "小明")

    before = client.get(f"/api/groups/{group['id']}/summary", headers=headers)
    assert before.status_code == 200, before.text
    assert before.json()["is_past_cutoff"] is False

    _login(client)
    client.post(f"/api/groups/{group['id']}/close")
    client.cookies.clear()

    after = client.get(f"/api/groups/{group['id']}/summary", headers=headers).json()
    assert after["is_past_cutoff"] is True
    assert after["closed_at"] is not None  # 看得出是「提前結束」
    assert after["cutoff_at"] == group["cutoff_at"]  # 也看得到原訂時間


def test_summary_does_not_leak_more_than_the_preview(client: TestClient) -> None:
    """回傳的欄位跟公開預覽一樣克制——看不到邀請碼、分攤規則、團的 id。

    刻意重用 `GroupPreview` 就是為了這個：那組欄位已經審過一次。
    """
    _register(client)
    group = _create_group(client)
    client.cookies.clear()
    headers = _join_member(client, group, "小明")

    body = client.get(f"/api/groups/{group['id']}/summary", headers=headers).json()

    assert set(body) == {
        "name",
        "store_name",
        "cutoff_at",
        "is_past_cutoff",
        "closed_at",
        # 2026-09-29（D-2）：只是一個時間，團員要知道這團已經結案、不用再付了
        "settled_at",
    }


def test_outsider_cannot_read_the_summary(client: TestClient) -> None:
    """別團的團員拿自己的 token 來問 → 404（NFR-06）。"""
    _register(client)
    group = _create_group(client)
    other = _create_group(client, name="別團")
    client.cookies.clear()
    outsider = _join_member(client, other, "路人")

    response = client.get(f"/api/groups/{group['id']}/summary", headers=outsider)

    assert response.status_code == 404


def test_blocked_message_does_not_claim_the_deadline_passed(client: TestClient) -> None:
    """⚠️ 提前結束後被擋，訊息**不能說「過了截止時間」**（實測回饋）。

    原訂是明天 21:58，團員今天 19:05 看到「已經過了截止時間」，
    會以為是系統時間壞了。訊息要寫兩種截單原因都成立的話。
    """
    _register(client)
    group = _create_group(client)
    menu = client.post(
        f"/api/groups/{group['id']}/menu",
        json={"source": "MANUAL", "items": [{"name": "雞腿飯", "price_int": 90}]},
    ).json()
    client.post(f"/api/groups/{group['id']}/menu/confirm")

    client.cookies.clear()
    headers = _join_member(client, group, "小明")  # 截單前加入

    _login(client)
    client.post(f"/api/groups/{group['id']}/close")  # 團長提前結束
    client.cookies.clear()

    response = client.put(
        f"/api/groups/{group['id']}/orders/mine",
        json={"items": [{"menu_item_id": menu["items"][0]["id"], "qty": 1}]},
        headers=headers,
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "收單已經結束" in detail
    assert "過了截止時間" not in detail
