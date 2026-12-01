"""Invoice / InvoiceItem / InvoiceMatch / Split / Payment 的模型測試。"""

import pytest
from sqlalchemy import Integer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import Base
from app.models.billing import (
    Invoice,
    InvoiceItem,
    InvoiceMatch,
    InvoiceMatchStatus,
    Payment,
    PaymentStatus,
    Split,
)
from app.models.core import Group, GroupMember, RoleEnum
from tests.factories import make_group


def _make_group_and_member(db_session: Session) -> tuple[Group, GroupMember]:
    """建立對帳/拆帳測試需要的最小前置資料。"""
    group = make_group(db_session)

    member = GroupMember(group_id=group.id, role=RoleEnum.MEMBER, display_name="小明")
    db_session.add(member)
    db_session.flush()
    return group, member


def test_invoice_match_defaults_to_pending(db_session: Session) -> None:
    """比對候選預設是「還沒審查」，不是「已確認」——AI 產出先進草稿。"""
    group, _ = _make_group_and_member(db_session)
    invoice = Invoice(
        group_id=group.id,
        total_amount_int=120,
        delivery_fee_int=0,
        service_fee_int=0,
        discount_int=0,
    )
    db_session.add(invoice)
    db_session.flush()

    invoice_item = InvoiceItem(invoice_id=invoice.id, name="大杯奶茶", price_int=65)
    db_session.add(invoice_item)
    db_session.flush()

    match = InvoiceMatch(
        invoice_item_id=invoice_item.id,
        order_item_id=None,  # 「找不到匹配」也是一種候選結果
        confidence_score=0.72,
        diff_reason="名稱相似度 0.72，價差 +5",
    )
    db_session.add(match)
    db_session.flush()
    db_session.refresh(match)

    assert match.status == InvoiceMatchStatus.PENDING
    assert match.order_item_id is None
    assert match.confidence_score == pytest.approx(0.72)


def test_invoice_item_can_have_multiple_candidates(db_session: Session) -> None:
    """一筆發票品項可以有多個候選比對（物件設計第 1 節的核心要求）。"""
    group, _ = _make_group_and_member(db_session)
    invoice = Invoice(
        group_id=group.id,
        total_amount_int=120,
        delivery_fee_int=0,
        service_fee_int=0,
        discount_int=0,
    )
    db_session.add(invoice)
    db_session.flush()

    invoice_item = InvoiceItem(invoice_id=invoice.id, name="大杯奶茶", price_int=65)
    db_session.add(invoice_item)
    db_session.flush()

    db_session.add_all(
        [
            InvoiceMatch(invoice_item_id=invoice_item.id, confidence_score=0.72),
            InvoiceMatch(invoice_item_id=invoice_item.id, confidence_score=0.41),
        ]
    )
    db_session.flush()

    candidates = (
        db_session.query(InvoiceMatch).filter_by(invoice_item_id=invoice_item.id).all()
    )
    assert len(candidates) == 2


def test_split_allows_negative_discount_and_remainder(db_session: Session) -> None:
    """折扣與尾差調整可以是負值，不能被非負限制擋住。

    這關係到核心不變式「Σ 團員應付 ≡ 實付總額」——如果尾差不能往負的調，
    某些情況下總額根本湊不平。
    """
    _, member = _make_group_and_member(db_session)
    split = Split(
        group_member_id=member.id,
        meal_amount_int=60,
        delivery_share_int=12,
        service_fee_share_int=5,
        discount_share_int=-8,  # 折價券抵扣
        remainder_adjustment_int=-1,  # 尾差往下修
        final_amount_int=63,
    )
    db_session.add(split)
    db_session.flush()

    fetched = db_session.get(Split, split.id)
    assert fetched is not None
    assert fetched.discount_share_int == -8
    assert fetched.remainder_adjustment_int == -1


def test_payment_defaults_to_unpaid(db_session: Session) -> None:
    """收款狀態預設未付，marked_paid_at 在標記前應為空。"""
    _, member = _make_group_and_member(db_session)
    split = Split(
        group_member_id=member.id,
        meal_amount_int=60,
        delivery_share_int=0,
        service_fee_share_int=0,
        discount_share_int=0,
        remainder_adjustment_int=0,
        final_amount_int=60,
    )
    db_session.add(split)
    db_session.flush()

    payment = Payment(split_id=split.id, transfer_note_code="A3F7")
    db_session.add(payment)
    db_session.flush()
    db_session.refresh(payment)

    assert payment.status == PaymentStatus.UNPAID
    assert payment.marked_paid_at is None


def test_invoice_rejects_negative_total(db_session: Session) -> None:
    """發票總額不可能是負的。"""
    group, _ = _make_group_and_member(db_session)
    db_session.add(
        Invoice(
            group_id=group.id,
            total_amount_int=-1,
            delivery_fee_int=0,
            service_fee_int=0,
            discount_int=0,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_all_money_columns_are_integers() -> None:
    """跨表防呆：所有 _int 結尾的金額欄位，型別一定要是整數。

    這條直接對應 AGENTS.md 3.2 的鐵律（禁止用 float 表示金額），
    比純靠 code review 可靠——未來有人趕時間把某個金額欄位寫成 Float，
    這個測試會立刻紅燈。
    """
    offenders: list[str] = []
    for mapper in Base.registry.mappers:  # 走訪所有已註冊的模型
        for column in mapper.columns:
            if column.key.endswith("_int") and not isinstance(column.type, Integer):
                offenders.append(f"{mapper.class_.__name__}.{column.key}")

    assert offenders == [], f"這些金額欄位不是整數型別：{offenders}"


def test_payment_transfer_note_code_must_be_unique(db_session: Session) -> None:
    """轉帳備註碼必須唯一——重複的話團長就分不出兩筆入帳是誰轉的（BR-13）。"""
    _, member = _make_group_and_member(db_session)
    splits = []
    for _ in range(2):
        split = Split(
            group_member_id=member.id,
            meal_amount_int=60,
            delivery_share_int=0,
            service_fee_share_int=0,
            discount_share_int=0,
            remainder_adjustment_int=0,
            final_amount_int=60,
        )
        db_session.add(split)
        db_session.flush()
        splits.append(split)

    db_session.add(Payment(split_id=splits[0].id, transfer_note_code="DUP1"))
    db_session.flush()
    # 第二筆用同一組備註碼，應該被資料庫擋下來
    db_session.add(Payment(split_id=splits[1].id, transfer_note_code="DUP1"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_split_has_separate_service_fee_column(db_session: Session) -> None:
    """服務費與外送費要分開記（訪談確認：Uber Eats 是餐錢／服務費／運費三項分開）。

    合併成一欄的話，團員在「我要付多少」畫面上會看不懂自己到底在付什麼，
    違背金額可追溯性（EB-4）。
    """
    _, member = _make_group_and_member(db_session)
    split = Split(
        group_member_id=member.id,
        meal_amount_int=100,
        delivery_share_int=34,
        service_fee_share_int=17,
        discount_share_int=-16,
        remainder_adjustment_int=0,
        final_amount_int=135,
    )
    db_session.add(split)
    db_session.flush()

    fetched = db_session.get(Split, split.id)
    assert fetched is not None
    # 四段費用各自獨立，加總等於應付金額
    assert (
        fetched.meal_amount_int
        + fetched.delivery_share_int
        + fetched.service_fee_share_int
        + fetched.discount_share_int
        + fetched.remainder_adjustment_int
        == fetched.final_amount_int
    )


def test_invoice_records_fee_breakdown(db_session: Session) -> None:
    """發票要分開記錄外送費、服務費、折抵，不能只記總額。

    沒有這三個數字，BR-06 第 2 步（分攤附加費用）根本算不出來，
    團員也看不懂「我這 34 元是怎麼來的」（EB-4 金額可追溯性）。
    """
    group, _ = _make_group_and_member(db_session)
    invoice = Invoice(
        group_id=group.id,
        total_amount_int=350,  # 餐點 300 + 外送 100 + 服務費 0 - 折抵 50
        delivery_fee_int=100,
        service_fee_int=0,
        discount_int=-50,  # 折抵記負值
    )
    db_session.add(invoice)
    db_session.flush()

    fetched = db_session.get(Invoice, invoice.id)
    assert fetched is not None
    assert fetched.delivery_fee_int == 100
    assert fetched.discount_int == -50  # 負值要能存進去


def test_invoice_rejects_negative_delivery_fee(db_session: Session) -> None:
    """外送費不可能是負的（折抵才會是負值，那是另一個欄位）。"""
    group, _ = _make_group_and_member(db_session)
    db_session.add(
        Invoice(
            group_id=group.id,
            total_amount_int=100,
            delivery_fee_int=-1,
            service_fee_int=0,
            discount_int=0,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
