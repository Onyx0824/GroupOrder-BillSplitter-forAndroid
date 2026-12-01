"""結案（UC-13；TBD-05 於 2026-09-29 決定：隨時可結，但有人未付要先確認）。

三件事：
1. 什麼時候能結案（收單結束才行；有人未付要先確認）
2. 結案後**所有修改**都被擋——帳單、拆帳、收款、菜單
3. 結案後**查帳照樣可以**——團長要能回頭看，團員要能看到自己付了多少
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.services import group_service
from tests.test_routers_billing import _expire, _setup_group_with_menu
from tests.test_routers_payments import _board, _with_split

# ---------------------------------------------------------------------------
# 規則（純邏輯）
# ---------------------------------------------------------------------------


def test_settle_rules() -> None:
    with pytest.raises(ValueError, match="還沒結束收單"):
        group_service.ensure_can_settle(False, 0, 0, force=True)

    with pytest.raises(
        group_service.UnpaidRemainError, match="2 人未付款（共 300 元）"
    ):
        group_service.ensure_can_settle(True, 2, 300, force=False)

    # 確認過（force）就可以；全部付清不用確認
    group_service.ensure_can_settle(True, 2, 300, force=True)
    group_service.ensure_can_settle(True, 0, 0, force=False)


# ---------------------------------------------------------------------------
# 什麼時候能結案
# ---------------------------------------------------------------------------


def test_cannot_settle_before_orders_close(client: TestClient) -> None:
    group = _setup_group_with_menu(client)

    r = client.post(f"/api/groups/{group['id']}/settle", json={})

    assert r.status_code == 422
    assert "還沒結束收單" in r.json()["detail"]


def test_unpaid_needs_confirmation_then_settles(
    client: TestClient, db_session: Session
) -> None:
    """⚠️ 還有人沒付：第一次被擋（409）並講明幾人多少錢；確認後才結案。

    不能一按就結——團長要先知道自己要吸收多少、放棄追誰。
    """
    group, _ = _with_split(client, db_session)
    url = f"/api/groups/{group['id']}/settle"

    first = client.post(url, json={})
    assert first.status_code == 409
    assert "1 人未付款（共 85 元）" in first.json()["detail"]

    second = client.post(url, json={"force": True})
    assert second.status_code == 200, second.text
    assert second.json()["settled_at"] is not None

    listed = client.get("/api/groups").json()
    assert next(g for g in listed if g["id"] == group["id"])["settled_at"] is not None


def test_all_paid_settles_without_confirmation(
    client: TestClient, db_session: Session
) -> None:
    group, _ = _with_split(client, db_session)
    pid = _board(client, group["id"])["rows"][0]["id"]
    client.post(f"/api/groups/{group['id']}/payments/{pid}/paid")

    r = client.post(f"/api/groups/{group['id']}/settle", json={})

    assert r.status_code == 200, r.text


def test_group_with_nothing_to_collect_can_settle(
    client: TestClient, db_session: Session
) -> None:
    """沒人點餐、沒有拆帳的團（例如團購取消了）也要能結案，不然會永遠掛在進行中。"""
    group = _setup_group_with_menu(client)
    _expire(db_session, group["id"])

    r = client.post(f"/api/groups/{group['id']}/settle", json={})

    assert r.status_code == 200, r.text


def test_cannot_settle_twice(client: TestClient, db_session: Session) -> None:
    group = _setup_group_with_menu(client)
    _expire(db_session, group["id"])
    client.post(f"/api/groups/{group['id']}/settle", json={})

    r = client.post(f"/api/groups/{group['id']}/settle", json={})

    assert r.status_code == 409
    assert "已經結案" in r.json()["detail"]


def test_only_the_leader_settles(client: TestClient, db_session: Session) -> None:
    group, ming = _with_split(client, db_session)
    client.cookies.clear()

    r = client.post(
        f"/api/groups/{group['id']}/settle", json={"force": True}, headers=ming
    )

    assert r.status_code == 401


# ---------------------------------------------------------------------------
# 結案之後
# ---------------------------------------------------------------------------


def test_everything_is_frozen_after_settle(
    client: TestClient, db_session: Session
) -> None:
    """⚠️ 結案後，帳單、拆帳、收款、菜單的每一種修改都要被擋（409）。

    逐一列出來測，是因為這條規則靠的是「每支修改端點都換成了結案檢查的依賴」——
    新增端點時忘了換，就會出現一個結案後還能改的漏洞，而且平常不會有人發現。
    """
    group, ming = _with_split(client, db_session)
    gid = group["id"]
    pid = _board(client, gid)["rows"][0]["id"]
    assert (
        client.post(f"/api/groups/{gid}/settle", json={"force": True}).status_code
        == 200
    )

    leader_writes = [
        ("put", f"/api/groups/{gid}/invoice", {"total_amount_int": 999}),
        ("post", f"/api/groups/{gid}/split", None),
        ("put", f"/api/groups/{gid}/payment-account", {"account": "國泰 013"}),
        ("post", f"/api/groups/{gid}/payments/{pid}/paid", None),
        ("post", f"/api/groups/{gid}/payments/{pid}/unpaid", None),
        ("post", f"/api/groups/{gid}/menu/items", {"name": "新品", "price_int": 50}),
    ]
    for method, url, body in leader_writes:
        r = client.request(method, url, json=body)
        assert r.status_code == 409, f"{method.upper()} {url} → {r.status_code}"
        assert "已經結案" in r.json()["detail"]

    client.cookies.clear()
    report = client.post(
        f"/api/groups/{gid}/payments/mine/report",
        json={"account_last5": "12345"},
        headers=ming,
    )
    assert report.status_code == 409


def test_records_stay_readable_after_settle(
    client: TestClient, db_session: Session
) -> None:
    """結案後查帳照樣可以。結案當下沒付的人，紀錄保持「未付」。"""
    group, ming = _with_split(client, db_session)
    gid = group["id"]
    client.post(f"/api/groups/{gid}/settle", json={"force": True})

    assert client.get(f"/api/groups/{gid}/split").status_code == 200
    board = _board(client, gid)
    assert board["rows"][0]["status"] == "UNPAID"  # 結案時誰沒付，就留在這裡

    client.cookies.clear()
    mine = client.get(f"/api/groups/{gid}/split/mine", headers=ming)
    assert mine.status_code == 200
    summary = client.get(f"/api/groups/{gid}/summary", headers=ming).json()
    assert summary["settled_at"] is not None  # 團員頁靠這個顯示「已結案」
