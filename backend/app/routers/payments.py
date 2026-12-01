"""收款追蹤（UC-11、FR-20~FR-22c、BR-11、BR-13）。

收款紀錄本身在拆帳算好的那一刻建立（`routers/billing.py` 的 `_create_payments`），
每個要付錢的人一筆。這支 router 處理之後的事：

| 誰 | 做什麼 |
|---|---|
| 團長 | 填收款資訊、看收款進度、標記已收款／取消標記 |
| 團員 | 回報已轉帳＋轉出帳號末五碼 |

規則在 `app/services/payment_service.py`，這一層只做驗證、查資料、組回應（AGENTS.md 3.4）。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from app.dependencies import (
    DbSession,
    ensure_not_settled,
    get_current_actor,
    get_group_or_404,
    require_group_leader,
    require_membership,
    require_unsettled_group_leader,
)
from app.models.billing import Payment, PaymentStatus, Split
from app.models.core import Group, GroupMember
from app.schemas.auth import ActorRead
from app.schemas.payment import (
    MyPaymentRead,
    PaymentAccountUpdate,
    PaymentBoardRead,
    PaymentReport,
    PaymentRowRead,
    PaymentSummaryRead,
)
from app.services import auth_service, payment_service

router = APIRouter(prefix="/api/groups/{group_id}", tags=["payments"])

#: 理由同其他 router：Starlette 正在改這個常數的名字，寫數字才不會因版本而壞
HTTP_422_UNPROCESSABLE = 422

LeaderGroup = Annotated[Group, Depends(require_group_leader)]
#: 會改資料的端點用這個：結案後擋下（D-2）。只讀的端點照舊用 LeaderGroup
UnsettledLeaderGroup = Annotated[Group, Depends(require_unsettled_group_leader)]


def _reject(message: str) -> HTTPException:
    return HTTPException(status_code=HTTP_422_UNPROCESSABLE, detail=message)


def _rows(db: DbSession, group_id: int) -> list[tuple[Payment, Split, GroupMember]]:
    """這一團所有的收款紀錄，連同金額與人名。"""
    result = db.execute(
        select(Payment, Split, GroupMember)
        .join(Split, Split.id == Payment.split_id)
        .join(GroupMember, GroupMember.id == Split.group_member_id)
        .where(GroupMember.group_id == group_id)
    ).all()
    return [(p, s, m) for p, s, m in result]


def _get_payment(db: DbSession, group_id: int, payment_id: int) -> Payment:
    """取這一團的某筆收款紀錄。不是這一團的一律 404。

    ⚠️ 一定要比對「屬不屬於這一團」。只用 payment_id 查的話，
    A 團的團長猜到 B 團的收款編號，就能幫 B 團的人標記已付款（NFR-06）。
    """
    for payment, _split, _member in _rows(db, group_id):
        if payment.id == payment_id:
            return payment
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到這筆收款")


def _board(db: DbSession, group: Group) -> PaymentBoardRead:
    rows = _rows(db, group.id)
    lines = [
        PaymentRowRead(
            id=p.id,
            group_member_id=m.id,
            display_name=m.display_name,
            amount_int=s.final_amount_int,
            transfer_note_code=p.transfer_note_code,
            status=p.status,
            reported_account_last5=p.reported_account_last5,
            marked_paid_at=p.marked_paid_at,
        )
        for p, s, m in rows
    ]
    # 團長要處理的排前面：回報過轉帳但還沒確認的 → 還沒付的 → 已收到的
    lines.sort(
        key=lambda r: (
            r.status is PaymentStatus.PAID,
            r.reported_account_last5 is None,
            r.id,
        )
    )
    summary = payment_service.summarize(
        [
            payment_service.PaymentLine(
                amount_int=r.amount_int,
                status=r.status,
                reported=r.reported_account_last5 is not None,
            )
            for r in lines
        ]
    )
    return PaymentBoardRead(
        payment_account=group.payment_account,
        rows=lines,
        summary=PaymentSummaryRead(**summary.__dict__),
    )


# ---------------------------------------------------------------------------
# 團長
# ---------------------------------------------------------------------------


@router.get("/payments", response_model=PaymentBoardRead)
def read_payment_board(db: DbSession, group: LeaderGroup) -> PaymentBoardRead:
    """收款進度與每個人的狀態（UC-11、FR-22、畫面 8）。還沒算拆帳時是空清單。"""
    return _board(db, group)


@router.put("/payment-account", response_model=PaymentBoardRead)
def update_payment_account(
    payload: PaymentAccountUpdate, db: DbSession, group: UnsettledLeaderGroup
) -> PaymentBoardRead:
    """填或修改收款資訊（FR-20）。每個團各自填（2026-09-29 決定）。"""
    try:
        group.payment_account = payment_service.validate_payment_account(
            payload.account
        )
    except ValueError as exc:
        raise _reject(str(exc)) from exc
    db.commit()
    return _board(db, group)


@router.post("/payments/{payment_id}/paid", response_model=PaymentBoardRead)
def mark_paid(
    payment_id: int, db: DbSession, group: UnsettledLeaderGroup
) -> PaymentBoardRead:
    """標記已收款（FR-21）。由團長對照銀行入帳紀錄後手動標記（BR-11，不串金流）。"""
    payment = _get_payment(db, group.id, payment_id)
    try:
        payment_service.ensure_can_mark_paid(payment.status)
    except ValueError as exc:
        raise _reject(str(exc)) from exc
    payment.status = PaymentStatus.PAID
    payment.marked_paid_at = auth_service.utc_now()
    db.commit()
    return _board(db, group)


@router.post("/payments/{payment_id}/unpaid", response_model=PaymentBoardRead)
def unmark_paid(
    payment_id: int, db: DbSession, group: UnsettledLeaderGroup
) -> PaymentBoardRead:
    """取消已收款的標記（2026-09-29 決定：結案前可以取消，標錯人很常見）。

    📌 團員回報的末五碼**不會**被清掉——那是團員說的話，不是團長的判斷。
    """
    payment = _get_payment(db, group.id, payment_id)
    try:
        payment_service.ensure_can_unmark(payment.status)
    except ValueError as exc:
        raise _reject(str(exc)) from exc
    payment.status = PaymentStatus.UNPAID
    payment.marked_paid_at = None
    db.commit()
    return _board(db, group)


# ---------------------------------------------------------------------------
# 團員
# ---------------------------------------------------------------------------


@router.post("/payments/mine/report", response_model=MyPaymentRead)
def report_transfer(
    payload: PaymentReport,
    db: DbSession,
    group: Annotated[Group, Depends(get_group_or_404)],
    actor: Annotated[ActorRead, Depends(get_current_actor)],
) -> MyPaymentRead:
    """團員回報已轉帳＋轉出帳號末五碼（FR-22b）。回報錯了可以再回報一次覆蓋。

    ⚠️ 回報**不等於**已付款。只有團長對過銀行紀錄、標記收到才算數（BR-11）——
    否則任何人按一下「我付了」就能把自己從未付清單上拿掉。
    """
    member = require_membership(db, actor, group)
    ensure_not_settled(group)
    payment = db.scalar(
        select(Payment)
        .join(Split, Split.id == Payment.split_id)
        .where(Split.group_member_id == member.id)
    )
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="你這次沒有需要付的款項"
        )
    try:
        payment_service.ensure_can_report(payment.status)
        payment.reported_account_last5 = payment_service.validate_account_last5(
            payload.account_last5
        )
    except ValueError as exc:
        raise _reject(str(exc)) from exc
    db.commit()
    return MyPaymentRead(
        transfer_note_code=payment.transfer_note_code,
        status=payment.status,
        reported_account_last5=payment.reported_account_last5,
        marked_paid_at=payment.marked_paid_at,
    )
