"""收款追蹤 API（UC-11、FR-20~FR-22c、BR-11、BR-13、NFR-06）。

重點不是 CRUD 本身，而是：
1. 團長沒有收款紀錄（他那份是自己負擔的）
2. 團員「回報已轉帳」不等於「已付款」——只有團長能標記（BR-11）
3. 別團的人碰不到這一團的收款（NFR-06）
"""

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.test_routers_billing import (
    _expire,
    _join,
    _login_as_leader,
    _order,
    _put_invoice,
    _setup_group_with_menu,
    _setup_two_person_group,
)


def _with_split(
    client: TestClient, db_session: Session
) -> tuple[dict[str, Any], dict[str, str]]:
    """團長點 90、小明點 85，實付 175，已算好拆帳。回傳 (團, 小明的 header)。"""
    group, ming = _setup_two_person_group(client, db_session)
    _put_invoice(client, group["id"], total=175)
    assert client.post(f"/api/groups/{group['id']}/split").status_code == 200
    return group, ming


def _board(client: TestClient, gid: int) -> dict[str, Any]:
    response = client.get(f"/api/groups/{gid}/payments")
    assert response.status_code == 200, response.text
    return response.json()


def test_split_creates_one_payment_per_member_except_leader(
    client: TestClient, db_session: Session
) -> None:
    """算好拆帳就有收款紀錄，每人一筆、附 6 位數備註碼；團長沒有（FR-22a）。"""
    group, _ = _with_split(client, db_session)

    board = _board(client, group["id"])

    assert [r["display_name"] for r in board["rows"]] == ["小明"]
    row = board["rows"][0]
    assert row["amount_int"] == 85
    assert len(row["transfer_note_code"]) == 6 and row["transfer_note_code"].isdigit()
    assert row["status"] == "UNPAID"
    assert board["summary"]["expected_int"] == 85  # 不含團長自己的 90


def test_member_sees_code_and_account(client: TestClient, db_session: Session) -> None:
    """團員的「我要付多少」帶著備註碼與團長的收款資訊（FR-20）。"""
    group, ming = _with_split(client, db_session)
    code = _board(client, group["id"])["rows"][0]["transfer_note_code"]

    client.cookies.clear()
    before = client.get(f"/api/groups/{group['id']}/split/mine", headers=ming).json()
    assert before["payment"]["transfer_note_code"] == code
    assert before["payment_account"] is None  # 團長還沒填

    _login_as_leader(client)
    assert (
        client.put(
            f"/api/groups/{group['id']}/payment-account",
            json={"account": " 國泰 013-123456789 "},
        ).status_code
        == 200
    )
    client.cookies.clear()
    after = client.get(f"/api/groups/{group['id']}/split/mine", headers=ming).json()
    assert after["payment_account"] == "國泰 013-123456789"


def test_report_is_not_payment(client: TestClient, db_session: Session) -> None:
    """⚠️ 團員回報已轉帳，狀態還是「未付」，只有團長能標記收到（BR-11）。

    否則任何人按一下「我付了」就能把自己從未付清單上拿掉。
    """
    group, ming = _with_split(client, db_session)

    client.cookies.clear()
    r = client.post(
        f"/api/groups/{group['id']}/payments/mine/report",
        json={"account_last5": "１２３４５"},  # 全形也要收
        headers=ming,
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "UNPAID"
    assert r.json()["reported_account_last5"] == "12345"

    _login_as_leader(client)
    summary = _board(client, group["id"])["summary"]
    assert summary["unpaid_count"] == 1
    assert summary["reported_unpaid_count"] == 1  # 團長最該先處理的


def test_leader_marks_and_unmarks(client: TestClient, db_session: Session) -> None:
    """標記收到 → 可以取消（結案前，2026-09-29 決定）；重複操作會被擋。"""
    group, _ = _with_split(client, db_session)
    pid = _board(client, group["id"])["rows"][0]["id"]
    base = f"/api/groups/{group['id']}/payments/{pid}"

    paid = client.post(f"{base}/paid").json()
    assert paid["rows"][0]["status"] == "PAID"
    assert paid["rows"][0]["marked_paid_at"] is not None
    assert paid["summary"]["collected_int"] == 85
    assert client.post(f"{base}/paid").status_code == 422  # 重複標記

    unpaid = client.post(f"{base}/unpaid").json()
    assert unpaid["rows"][0]["status"] == "UNPAID"
    assert unpaid["rows"][0]["marked_paid_at"] is None
    assert client.post(f"{base}/unpaid").status_code == 422


def test_member_cannot_report_after_paid(
    client: TestClient, db_session: Session
) -> None:
    group, ming = _with_split(client, db_session)
    pid = _board(client, group["id"])["rows"][0]["id"]
    client.post(f"/api/groups/{group['id']}/payments/{pid}/paid")

    client.cookies.clear()
    r = client.post(
        f"/api/groups/{group['id']}/payments/mine/report",
        json={"account_last5": "12345"},
        headers=ming,
    )
    assert r.status_code == 422
    assert "不用再回報" in r.json()["detail"]


def test_member_cannot_mark_paid(client: TestClient, db_session: Session) -> None:
    """標記收款是團長的事（FR-21、BR-11）。團員打這支 → 401。"""
    group, ming = _with_split(client, db_session)
    pid = _board(client, group["id"])["rows"][0]["id"]

    client.cookies.clear()
    r = client.post(f"/api/groups/{group['id']}/payments/{pid}/paid", headers=ming)
    assert r.status_code == 401


def test_payment_of_another_group_is_not_reachable(
    client: TestClient, db_session: Session
) -> None:
    """⚠️ 拿自己另一團的網址、塞這一團的收款編號 → 404（NFR-06）。

    防的是「只用 payment_id 查、忘了比對屬於哪一團」的寫法——
    那樣 A 團的團長猜到編號，就能幫 B 團的人標記已付款。
    """
    group, _ = _with_split(client, db_session)
    pid = _board(client, group["id"])["rows"][0]["id"]
    other = client.post(
        "/api/groups",
        json={
            "name": "我的另一團",
            "store_name": "別家",
            "cutoff_at": group["cutoff_at"],
            "split_method": "EQUAL",
            "remainder_strategy": "LEADER_ABSORBS",
        },
    )
    assert other.status_code == 201, other.text

    r = client.post(f"/api/groups/{other.json()['id']}/payments/{pid}/paid")
    assert r.status_code == 404


def test_invalid_inputs_are_rejected(client: TestClient, db_session: Session) -> None:
    group, ming = _with_split(client, db_session)
    assert (
        client.put(
            f"/api/groups/{group['id']}/payment-account", json={"account": "   "}
        ).status_code
        == 422
    )
    client.cookies.clear()
    r = client.post(
        f"/api/groups/{group['id']}/payments/mine/report",
        json={"account_last5": "1234"},
        headers=ming,
    )
    assert r.status_code == 422


def test_leader_has_no_payment_to_report(
    client: TestClient, db_session: Session
) -> None:
    """團長自己沒有收款紀錄（他那份是自己負擔的），回報 → 404。"""
    group, _ = _with_split(client, db_session)

    r = client.post(
        f"/api/groups/{group['id']}/payments/mine/report",
        json={"account_last5": "12345"},
    )
    assert r.status_code == 404
    assert "沒有需要付的款項" in r.json()["detail"]


def test_transfer_code_collision_draws_again(
    client: TestClient, db_session: Session, monkeypatch: Any
) -> None:
    """備註碼撞到已存在的就重抽（6 位數字 100 萬種，平常幾乎撞不到，所以用假的產生器測）。

    撞到了卻沒重抽的話，會違反唯一約束，**整個拆帳就失敗了**。
    """
    from app.services import payment_service

    group = _setup_group_with_menu(client)
    _order(client, group, 0)  # 團長
    client.cookies.clear()
    for name in ("小明", "小華"):
        _order(client, group, 1, headers=_join(client, group, name))
    _login_as_leader(client)
    _expire(db_session, group["id"])
    _put_invoice(client, group["id"], total=260)

    # 第二個人第一次抽到的號碼跟第一個人一樣
    draws = iter(["111111", "111111", "222222"])
    monkeypatch.setattr(payment_service, "generate_transfer_code", lambda: next(draws))

    assert client.post(f"/api/groups/{group['id']}/split").status_code == 200
    codes = sorted(r["transfer_note_code"] for r in _board(client, group["id"])["rows"])
    assert codes == ["111111", "222222"]
