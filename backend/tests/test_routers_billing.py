"""對帳與拆帳 API 測試（UC-08、UC-09、UC-10、FR-13、FR-16~FR-18）。

四個重點，都是純邏輯測試驗不到、但錯了會直接讓人算錯錢的事：

1. **誰參與拆帳**——草稿的人不該被收錢，團長沒點餐也必須在名單裡
2. **不變式真的跨過 HTTP 邊界成立**——Σ 每個人應付 ≡ 實付總額
3. **帳單改了，舊的拆帳結果要作廢**——不然團員會看到過期金額，而且毫無徵兆
4. **權限隔離**（NFR-06）——團員只看得到自己的金額
"""

from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dependencies import MEMBER_TOKEN_HEADER
from app.models.billing import Split
from app.models.core import Group, GroupMember
from app.services import auth_service

VALID_PASSWORD = "a-good-password"
LEADER_EMAIL = "leader@example.com"


# ---------------------------------------------------------------------------
# 前置資料
# ---------------------------------------------------------------------------


def _login_as_leader(client: TestClient) -> None:
    """重新拿回團長的 cookie。

    測團員行為時要 `client.cookies.clear()`（不然 `get_current_actor`
    會以帳號身分為準，測不到團員那條路徑），清掉之後就得用這個補回來。
    """
    response = client.post(
        "/api/auth/login", json={"email": LEADER_EMAIL, "password": VALID_PASSWORD}
    )
    assert response.status_code == 200, response.text


def _setup_group_with_menu(client: TestClient) -> dict[str, Any]:
    """建好「團長 ＋ 團 ＋ 已確認菜單」，回傳團的資料加上品項編號。"""
    assert (
        client.post(
            "/api/auth/register",
            json={"email": LEADER_EMAIL, "password": VALID_PASSWORD},
        ).status_code
        == 201
    )
    group = client.post(
        "/api/groups",
        json={
            "name": "午餐團",
            "store_name": "巷口便當",
            "cutoff_at": (auth_service.utc_now() + timedelta(hours=6)).isoformat(),
            "split_method": "EQUAL",
            "remainder_strategy": "LEADER_ABSORBS",
        },
    ).json()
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


def _join(client: TestClient, group: dict[str, Any], name: str) -> dict[str, str]:
    """以團員身分加入，回傳可直接用的 header。"""
    token = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": name},
    ).json()["member_token"]
    return {MEMBER_TOKEN_HEADER: token}


def _order(
    client: TestClient,
    group: dict[str, Any],
    item_index: int,
    *,
    headers: dict[str, str] | None = None,
    submit: bool = True,
) -> None:
    """點一份餐。`submit=False` 就停在草稿，用來測「草稿不參與拆帳」。"""
    gid = group["id"]
    assert (
        client.put(
            f"/api/groups/{gid}/orders/mine",
            json={"items": [{"menu_item_id": group["item_ids"][item_index], "qty": 1}]},
            headers=headers,
        ).status_code
        == 200
    )
    if submit:
        assert (
            client.post(
                f"/api/groups/{gid}/orders/mine/submit", headers=headers
            ).status_code
            == 200
        )


def _expire(db_session: Session, group_id: int) -> None:
    """把截止時間改成一小時前，模擬「時間自然流逝到截止」。

    建團時不能把截止時間設在過去（會被擋），所以只能直接改資料庫。
    `client` 與 `db_session` 共用同一條交易，所以 API 那邊讀得到。
    """
    group = db_session.get(Group, group_id)
    assert group is not None
    group.cutoff_at = auth_service.utc_now() - timedelta(hours=1)
    db_session.flush()


def _splits_of(db_session: Session, group_id: int) -> list[Split]:
    """這一團的拆帳紀錄。

    ⚠️ **測試裡直接查資料庫，一定要限定到這一團**（2026-09-27 修正）。

    本機的測試跑在跟開發共用的 `grouporder` 資料庫上——每個測試的交易會回滾，
    但**開發者在瀏覽器手動測試時 commit 的資料一直都在**。原本寫
    `query(Split).count() == 0`，使用者實測算過兩次拆帳之後，這裡數到 6 而失敗。

    CI 每次用全新的空資料庫，所以永遠是綠的——這種測試只會在
    「有人真的用過系統的那台電腦上」壞掉，最難發現。
    """
    return list(
        db_session.scalars(
            select(Split)
            .join(GroupMember, GroupMember.id == Split.group_member_id)
            .where(GroupMember.group_id == group_id)
        ).all()
    )


def _put_invoice(
    client: TestClient, group_id: int, **amounts: int
) -> dict[str, Any] | None:
    """輸入帳單，回傳 JSON（失敗時回 None，讓呼叫端自己斷言狀態碼）。"""
    payload = {"total_amount_int": amounts.pop("total"), **amounts}
    response = client.put(f"/api/groups/{group_id}/invoice", json=payload)
    return response.json() if response.status_code == 200 else None


def _setup_two_person_group(
    client: TestClient, db_session: Session
) -> tuple[dict[str, Any], dict[str, str]]:
    """最常用的前置：團長點 90 元、小明點 85 元，兩人都送出，已截單。

    回傳 `(團, 小明的 header)`。
    """
    group = _setup_group_with_menu(client)
    _order(client, group, 0)  # 團長用 cookie 點雞腿飯 90

    client.cookies.clear()
    ming = _join(client, group, "小明")
    _order(client, group, 1, headers=ming)  # 小明點排骨飯 85
    _login_as_leader(client)

    _expire(db_session, group["id"])
    return group, ming


# ---------------------------------------------------------------------------
# 輸入帳單（UC-08、FR-13）
# ---------------------------------------------------------------------------


def test_leader_can_enter_only_the_total(
    client: TestClient, db_session: Session
) -> None:
    """只填實付總額就能成立（BR-12：明細與費用都是選配）。

    這是台灣最常見的場景——便當店只給一張手寫金額。把明細列為必要條件，
    一半以上的團購場景系統就用不了。
    """
    group, _ = _setup_two_person_group(client, db_session)

    response = client.put(
        f"/api/groups/{group['id']}/invoice", json={"total_amount_int": 175}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_amount_int"] == 175
    assert body["delivery_fee_int"] == 0
    assert body["submitted_meal_total_int"] == 175  # 90 + 85
    assert body["discrepancy"] is None  # 剛好對得起來


def test_invoice_reports_discrepancy_without_blocking(
    client: TestClient, db_session: Session
) -> None:
    """金額對不上要提示，但**不能擋**（UC-08 例外、EB-5）。

    ⚠️ 這條規則反直覺，所以特別測：店家算錯、少拿一份、有沒登記的費用，
    都會讓帳單跟訂單對不起來。系統無從判斷是哪一種，
    擋下來只會讓整團卡死；它該做的是把差額算出來給團長看。
    """
    group, _ = _setup_two_person_group(client, db_session)

    # 訂單是 175，團長實際付了 200
    response = client.put(
        f"/api/groups/{group['id']}/invoice", json={"total_amount_int": 200}
    )

    assert response.status_code == 200, response.text  # ← 沒有被擋
    diff = response.json()["discrepancy"]
    assert diff is not None
    assert diff["expected_total_int"] == 175
    assert diff["difference_int"] == 25
    assert "團長" in diff["message"]  # 要講明這 25 元是誰吸收


def test_invoice_rejected_before_cutoff(client: TestClient) -> None:
    """還沒截單不能填帳單（UC-08 前置條件）。

    訂單還會變動的時候填帳單，兩邊就對不起來了，而且沒有任何徵兆。
    """
    group = _setup_group_with_menu(client)
    _order(client, group, 0)

    response = client.put(
        f"/api/groups/{group['id']}/invoice", json={"total_amount_int": 90}
    )

    assert response.status_code == 422
    assert "還沒結束收單" in response.json()["detail"]


def test_positive_discount_is_rejected(client: TestClient, db_session: Session) -> None:
    """折抵填正數要被擋（正負號約定）。

    Pydantic 的 `le=0` 會先擋下來，所以這裡驗的是「這條防線真的有接上」——
    若哪天有人把 `le=0` 拿掉，service 層還有第二道。
    """
    group, _ = _setup_two_person_group(client, db_session)

    response = client.put(
        f"/api/groups/{group['id']}/invoice",
        json={"total_amount_int": 175, "discount_int": 50},
    )

    assert response.status_code == 422


def test_member_cannot_enter_invoice(client: TestClient, db_session: Session) -> None:
    """團員不能填帳單（BR-09：發票由團長確認）。"""
    group, ming = _setup_two_person_group(client, db_session)
    client.cookies.clear()

    response = client.put(
        f"/api/groups/{group['id']}/invoice",
        json={"total_amount_int": 175},
        headers=ming,
    )

    # 401（沒有帳號 cookie），不是 403——不讓人用錯誤碼分辨「團存不存在」
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# 拆帳計算（UC-09、BR-06、BR-07）
# ---------------------------------------------------------------------------


def test_split_produces_the_expected_amounts(
    client: TestClient, db_session: Session
) -> None:
    """一次完整的拆帳，逐段驗算（BR-06 的六個步驟）。

    設定：團長點 90、小明點 85、外送費 61、實付 236。

    - 外送費每人分攤 = ceil(61 / 2) = **31**（BR-06 第 3 步：團員往上進位）
    - 小明 = 85 + 31 = **116**
    - 團長 = 236 − 116 = **120**（第 4 步：用減法反推）
    - 團長若照一般團員算 = 90 + 31 = 121，所以尾差 = 120 − 121 = **−1**
      （第 5 步：團長少付 1 元，這正是訪談實證的「團長多拿一點」）
    """
    group, _ = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=236, delivery_fee_int=61)

    response = client.post(f"/api/groups/{group['id']}/split")

    assert response.status_code == 200, response.text
    body = response.json()
    by_name = {s["display_name"]: s for s in body["splits"]}

    ming = by_name["小明"]
    assert ming["meal_amount_int"] == 85
    assert ming["delivery_share_int"] == 31
    assert ming["remainder_adjustment_int"] == 0  # 尾差只掛在團長身上
    assert ming["final_amount_int"] == 116

    leader = by_name[LEADER_EMAIL]
    assert leader["is_leader"] is True
    assert leader["remainder_adjustment_int"] == -1  # 團長少付 1 元，且看得見
    assert leader["final_amount_int"] == 120


def test_split_invariant_holds_through_the_api(
    client: TestClient, db_session: Session
) -> None:
    """⚠️ Σ 每個人的應付 ≡ 實付總額（BR-06 第 6 步）。

    這是整個系統唯一一條「錯了就等於系統沒有價值」的不變式。
    `split_service` 已經有單元測試，這裡再測一次是因為**中間隔了一層資料存取**：
    餐點小計算錯、漏掉某個人、把草稿也算進去，都會讓它破掉，
    而那些錯誤只在真的連資料庫跑才會出現。
    """
    group, _ = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=236, delivery_fee_int=61)

    body = client.post(f"/api/groups/{group['id']}/split").json()

    assert sum(s["final_amount_int"] for s in body["splits"]) == 236
    assert body["total_final_amount_int"] == 236


def test_each_breakdown_adds_up(client: TestClient, db_session: Session) -> None:
    """每個人的四段金額相加 ≡ 他的應付（EB-4 金額可追溯性）。

    只有總額對得上是不夠的——若某人的明細加起來不等於他的總額，
    畫面上展開就會出現「餐點 85 ＋ 外送 31 ＝ 116，可是要你付 120」，
    那正是這個系統想解決的「說不清楚」。
    """
    group, _ = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=236, delivery_fee_int=61, discount_int=-20)

    body = client.post(f"/api/groups/{group['id']}/split").json()

    for split in body["splits"]:
        parts = (
            split["meal_amount_int"]
            + split["delivery_share_int"]
            + split["service_fee_share_int"]
            + split["discount_share_int"]
            + split["remainder_adjustment_int"]
        )
        assert parts == split["final_amount_int"], split["display_name"]


def test_draft_orders_do_not_pay(client: TestClient, db_session: Session) -> None:
    """⚠️ 只停在草稿的人不參與拆帳，也不分攤外送費。

    他沒有按送出，截單後那張訂單不會成立——既然沒訂到東西，
    當然不該收他的錢。這跟訂單看板「要訂多少」不算草稿是同一條規則
    （`order_service.SUBMITTED_STATUSES`），兩邊必須一致。
    """
    group = _setup_group_with_menu(client)
    _order(client, group, 0)  # 團長送出 90

    client.cookies.clear()
    ming = _join(client, group, "小明")
    _order(client, group, 1, headers=ming)  # 小明送出 85

    hua = _join(client, group, "小華")
    _order(client, group, 1, headers=hua, submit=False)  # 小華停在草稿
    _login_as_leader(client)
    _expire(db_session, group["id"])

    _put_invoice(client, group["id"], total=175)
    body = client.post(f"/api/groups/{group['id']}/split").json()

    names = {s["display_name"] for s in body["splits"]}
    assert "小華" not in names
    assert body["participant_count"] == 2
    # 被排除的人數要顯示出來，團長才不會以為系統漏算了誰
    assert body["excluded_count"] == 1


def test_leader_is_included_even_without_ordering(
    client: TestClient, db_session: Session
) -> None:
    """⚠️ 團長沒點餐也一定在拆帳名單裡（餐點 0 元）。

    不是為了收他的錢，而是**尾差必須有人承接**（BR-07）。
    BR-06 第 4 步是「團長 ＝ 實付 − Σ 團員」，把團長排除在外，
    那筆差額就無處可去，不變式會直接破掉。
    """
    group = _setup_group_with_menu(client)  # 團長不點餐

    client.cookies.clear()
    ming = _join(client, group, "小明")
    _order(client, group, 1, headers=ming)  # 只有小明點了 85
    _login_as_leader(client)
    _expire(db_session, group["id"])

    _put_invoice(client, group["id"], total=100, delivery_fee_int=15)
    body = client.post(f"/api/groups/{group['id']}/split").json()

    leader = next(s for s in body["splits"] if s["is_leader"])
    assert leader["meal_amount_int"] == 0
    # 小明：85 + ceil(15/2)=8 → 93；團長 = 100 − 93 = 7
    assert leader["final_amount_int"] == 7
    assert sum(s["final_amount_int"] for s in body["splits"]) == 100


def test_split_rejected_without_invoice(
    client: TestClient, db_session: Session
) -> None:
    """還沒填帳單就按拆帳 → 擋下來，訊息直接講下一步該做什麼。"""
    group, _ = _setup_two_person_group(client, db_session)

    response = client.post(f"/api/groups/{group['id']}/split")

    assert response.status_code == 422
    assert "還沒輸入帳單" in response.json()["detail"]


def test_split_rejected_before_cutoff(client: TestClient) -> None:
    """還沒截單就按拆帳 → 擋下來。訂單還會變，現在算出來的必然過期。"""
    group = _setup_group_with_menu(client)
    _order(client, group, 0)

    response = client.post(f"/api/groups/{group['id']}/split")

    assert response.status_code == 422
    assert "還沒結束收單" in response.json()["detail"]


def test_recomputing_replaces_instead_of_accumulating(
    client: TestClient, db_session: Session
) -> None:
    """重按拆帳是整批重算，不是多寫一份。

    團長發現帳單打錯、改完再算一次，是預期中的操作。若變成累加，
    第二次之後每個人都會出現兩筆金額，而不變式也會立刻破掉。
    """
    group, _ = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=175)
    client.post(f"/api/groups/{group['id']}/split")

    body = client.post(f"/api/groups/{group['id']}/split").json()

    assert len(body["splits"]) == 2  # 不是 4


def test_changing_the_invoice_invalidates_the_split(
    client: TestClient, db_session: Session
) -> None:
    """⚠️ 改帳單會把既有的拆帳結果作廢。

    不作廢的話，團員打開「我要付多少」會看到用**舊帳單**算出來的金額，
    而畫面上完全沒有線索顯示它已經過期——這種靜默的錯誤比報錯嚴重得多。
    """
    group, _ = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=175)
    assert client.post(f"/api/groups/{group['id']}/split").status_code == 200

    # 團長發現少算了外送費，回去改帳單
    _put_invoice(client, group["id"], total=236, delivery_fee_int=61)

    response = client.get(f"/api/groups/{group['id']}/split")
    assert response.status_code == 404
    assert "還沒算過拆帳" in response.json()["detail"]


# ---------------------------------------------------------------------------
# 團員：我要付多少（UC-10、NFR-06）
# ---------------------------------------------------------------------------


def test_member_sees_only_their_own_amount(
    client: TestClient, db_session: Session
) -> None:
    """團員看得到自己的四段明細，看不到別人的（UC-10、EB-4、NFR-06）。"""
    group, ming = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=236, delivery_fee_int=61)
    client.post(f"/api/groups/{group['id']}/split")

    client.cookies.clear()
    response = client.get(f"/api/groups/{group['id']}/split/mine", headers=ming)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["split"]["display_name"] == "小明"
    assert body["split"]["final_amount_int"] == 116
    assert body["split"]["delivery_share_int"] == 31  # 明細展得開
    assert body["store_name"] == "巷口便當"
    assert body["participant_count"] == 2
    # ⚠️ 回應裡不該出現任何別人的資料
    assert "splits" not in body


def test_member_cannot_read_the_whole_board(
    client: TestClient, db_session: Session
) -> None:
    """團員打團長的拆帳總覽 → 擋下來（NFR-06）。

    那份名單有其他人的姓名與消費金額，不是團員該看到的東西。
    """
    group, ming = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=175)
    client.post(f"/api/groups/{group['id']}/split")
    client.cookies.clear()

    response = client.get(f"/api/groups/{group['id']}/split", headers=ming)

    assert response.status_code == 401


def test_member_gets_a_clear_message_before_the_split_is_ready(
    client: TestClient, db_session: Session
) -> None:
    """還沒拆帳時團員來看 → 404，但訊息要講「等一下再看」而不是技術用語。"""
    group, ming = _setup_two_person_group(client, db_session)
    client.cookies.clear()

    response = client.get(f"/api/groups/{group['id']}/split/mine", headers=ming)

    assert response.status_code == 404
    assert "還沒算好" in response.json()["detail"]


def test_outsider_cannot_read_anything(client: TestClient, db_session: Session) -> None:
    """別團的團員拿自己的 token 來查 → 404（NFR-06 權限隔離）。"""
    group, _ = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=175)
    client.post(f"/api/groups/{group['id']}/split")

    # 另外開一團，用那團的團員身分來查這一團
    other = client.post(
        "/api/groups",
        json={
            "name": "別團",
            "store_name": "別家店",
            "cutoff_at": (auth_service.utc_now() + timedelta(hours=6)).isoformat(),
            "split_method": "EQUAL",
            "remainder_strategy": "LEADER_ABSORBS",
        },
    ).json()
    client.cookies.clear()
    outsider = _join(client, other, "路人")

    response = client.get(f"/api/groups/{group['id']}/split/mine", headers=outsider)

    assert response.status_code == 404


# ---------------------------------------------------------------------------
# 讀帳單、以及「算錯就整筆不寫」的防線
# ---------------------------------------------------------------------------


def test_leader_can_read_back_the_invoice(
    client: TestClient, db_session: Session
) -> None:
    """讀回帳單時，差額提示要跟著一起算（團長重新整理頁面會走這條）。"""
    group, _ = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=200)

    response = client.get(f"/api/groups/{group['id']}/invoice")

    assert response.status_code == 200, response.text
    assert response.json()["discrepancy"]["difference_int"] == 25  # 200 − 175


def test_reading_invoice_before_entering_it(
    client: TestClient, db_session: Session
) -> None:
    """還沒填帳單就來讀 → 404。這是正常狀態，不是錯誤。"""
    group, _ = _setup_two_person_group(client, db_session)

    response = client.get(f"/api/groups/{group['id']}/invoice")

    assert response.status_code == 404
    assert "還沒輸入帳單" in response.json()["detail"]


def test_reading_split_board_before_entering_invoice(
    client: TestClient, db_session: Session
) -> None:
    """拆帳總覽在還沒填帳單時 → 404，訊息指向「先去填帳單」。"""
    group, _ = _setup_two_person_group(client, db_session)

    response = client.get(f"/api/groups/{group['id']}/split")

    assert response.status_code == 404
    assert "還沒輸入帳單" in response.json()["detail"]


def test_addons_exceeding_total_are_rejected(
    client: TestClient, db_session: Session
) -> None:
    """外送費比實付總額還多 → 擋下來。

    ⚠️ 這條**Pydantic 擋不到**（它只驗單一欄位的範圍，驗不了跨欄位的關係），
    所以是 `invoice_service.validate_charges` 真正在守的那一條。
    不擋的話會變成有人收到負數帳單，而錯誤訊息會是看不懂的不變式失敗。
    """
    group, _ = _setup_two_person_group(client, db_session)

    response = client.put(
        f"/api/groups/{group['id']}/invoice",
        json={"total_amount_int": 500, "delivery_fee_int": 800},
    )

    assert response.status_code == 422
    assert "比實付總額" in response.json()["detail"]


def test_unsupported_split_method_is_rejected(
    client: TestClient, db_session: Session
) -> None:
    """v1 只支援平均分（BR-06、TBD-02）。

    建團 API 目前只收 `EQUAL`，所以這裡直接改資料庫來模擬——
    驗的是「若哪天有人加了 PROPORTIONAL 的入口卻沒實作演算法，
    後端會擋下來」，而不是默默算出一個錯的結果。
    """
    from app.models.core import SplitMethod

    group, _ = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=175)

    row = db_session.get(Group, group["id"])
    assert row is not None
    row.split_method = SplitMethod.PROPORTIONAL
    db_session.flush()

    response = client.post(f"/api/groups/{group['id']}/split")

    assert response.status_code == 422
    assert "尚未支援" in response.json()["detail"]


def test_a_failed_verification_writes_nothing(
    client: TestClient, db_session: Session, monkeypatch: Any
) -> None:
    """⚠️ 驗證失敗就整筆不寫，不留半套資料。

    這裡用 monkeypatch 讓四段金額的驗證必定失敗，模擬「演算法有 bug」。
    真正要確認的不是那個 500，而是**資料庫裡一筆 split 都沒有**——
    寫了一半的拆帳結果比完全沒寫危險得多：畫面會顯示得好好的，
    只是某幾個人的金額不見了，而總額對不上。
    """
    from app.routers import billing
    from app.services.split_service import SplitInvariantError

    group, _ = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=175)

    def _always_fail(result: Any) -> None:
        raise SplitInvariantError("測試用的假失敗")

    monkeypatch.setattr(billing.split_service, "verify_amount_breakdown", _always_fail)

    response = client.post(f"/api/groups/{group['id']}/split")

    assert response.status_code == 500
    assert _splits_of(db_session, group["id"]) == []


def test_cannot_recompute_after_leader_marked_paid(
    client: TestClient, db_session: Session
) -> None:
    """⚠️ 團長已經標記收到某人的錢，就不准重算拆帳。

    重算會改變金額，而那個人已經照舊金額付了。
    （2026-09-29 D-1 起用真正的 API 標記；先前 D 還沒做時是手動塞一筆收款紀錄模擬）
    """
    group, _ = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=175)
    assert client.post(f"/api/groups/{group['id']}/split").status_code == 200

    payment_id = client.get(f"/api/groups/{group['id']}/payments").json()["rows"][0][
        "id"
    ]
    assert (
        client.post(f"/api/groups/{group['id']}/payments/{payment_id}/paid").status_code
        == 200
    )

    response = client.post(f"/api/groups/{group['id']}/split")

    assert response.status_code == 422
    assert "不能重算拆帳" in response.json()["detail"]


def test_cannot_recompute_after_member_reported_transfer(
    client: TestClient, db_session: Session
) -> None:
    """團員回報已轉帳也一樣擋——他可能已經照舊金額轉了，只是團長還沒確認。"""
    group, ming = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=175)
    client.post(f"/api/groups/{group['id']}/split")

    client.cookies.clear()
    assert (
        client.post(
            f"/api/groups/{group['id']}/payments/mine/report",
            json={"account_last5": "12345"},
            headers=ming,
        ).status_code
        == 200
    )
    _login_as_leader(client)

    # 改帳單會刪掉拆帳，一樣要擋
    response = client.put(
        f"/api/groups/{group['id']}/invoice", json={"total_amount_int": 200}
    )

    assert response.status_code == 422
    assert "不能重算拆帳" in response.json()["detail"]


def test_recompute_is_still_allowed_before_anyone_acts(
    client: TestClient, db_session: Session
) -> None:
    """⚠️ 還沒有人動作之前，改帳單、重算都要照常可以。

    D-1 之前的規則是「有任何收款紀錄就擋」。拆帳一算好就會建收款紀錄，
    照舊規則團長改帳單後就永遠不能重算了——這條測試守的就是那個改動。
    """
    group, _ = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=175)
    client.post(f"/api/groups/{group['id']}/split")

    assert _put_invoice(client, group["id"], total=236, delivery_fee_int=61) is not None
    response = client.post(f"/api/groups/{group['id']}/split")

    assert response.status_code == 200, response.text
    # 收款紀錄跟著重建：還是一人一筆，不會越積越多
    rows = client.get(f"/api/groups/{group['id']}/payments").json()["rows"]
    assert len(rows) == 1  # 小明一筆；團長沒有收款紀錄


def test_algorithm_failure_is_a_server_error_not_a_user_error(
    client: TestClient, db_session: Session, monkeypatch: Any
) -> None:
    """⚠️ 總額對不上時回 500，不是 422。

    422 的意思是「你填的東西有問題」。但不變式破掉代表**我們的演算法算錯了**，
    團長填的數字完全沒問題——回 422 會讓他一直去檢查自己的金額，
    永遠找不到原因。錯誤歸屬要講對，不然除錯的人會找錯方向。
    """
    from app.routers import billing
    from app.services.split_service import SplitInvariantError

    group, _ = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=175)

    def _always_fail(**kwargs: Any) -> None:
        raise SplitInvariantError("測試用的假失敗")

    monkeypatch.setattr(billing.split_service, "calculate_split", _always_fail)

    response = client.post(f"/api/groups/{group['id']}/split")

    assert response.status_code == 500
    assert _splits_of(db_session, group["id"]) == []  # 一樣什麼都不寫
