"""Invoice / InvoiceItem / InvoiceMatch / Split / Payment：對帳、拆帳、收款。

對應 docs/04-object-design/01_物件設計.md 第 1 節、第 4 節（拆帳不變式）。

InvoiceMatch 是本次新補進 ER 圖的第 12 個 Entity（原本只有文字描述），設計依據：
一筆發票品項可能被系統提出多個候選比對，需要保留候選清單並記錄信心度／差異原因，
用三態 status（PENDING/CONFIRMED/REJECTED）而不是布林值，才能區分「還沒審查」跟
「明確被團長否決」，呼應問題定義對稽核軌跡的要求。
"""

import enum
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, String, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Invoice(Base):
    """一次團購的實際帳單。

    除了實付總額，還要分開記錄各項附加費用與折抵——因為 BR-06 第 2 步要拿這些
    數字去分攤，而 EB-4 要求團員能看懂「我為什麼要付這個金額」。
    只記總額的話，系統答不出「這 34 元是外送費 100 元三個人分來的」。
    """

    __tablename__ = "invoice"
    __table_args__ = (
        CheckConstraint("total_amount_int >= 0", name="total_amount_int_non_negative"),
        CheckConstraint("delivery_fee_int >= 0", name="delivery_fee_int_non_negative"),
        CheckConstraint("service_fee_int >= 0", name="service_fee_int_non_negative"),
        # discount_int 不加非負限制：折抵本來就是負值（減少應付金額）
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("group_.id"))
    # 實付給店家的總額，拆帳不變式的右邊就是這個數字
    total_amount_int: Mapped[int] = mapped_column()  # 元，禁止 float
    # 以下三項是「要被分攤的部分」，餐點費用不在這裡（那個由各人的訂單決定）
    delivery_fee_int: Mapped[int] = mapped_column()  # 外送費總額
    service_fee_int: Mapped[int] = mapped_column()  # 服務費總額（訪談確認確實存在）
    discount_int: Mapped[int] = mapped_column()  # 折抵總額，負值（例如折價券 -50）
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InvoiceItem(Base):
    __tablename__ = "invoice_item"
    __table_args__ = (CheckConstraint("price_int >= 0", name="price_int_non_negative"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice.id"))
    name: Mapped[str] = mapped_column(String)
    price_int: Mapped[int] = mapped_column()  # 元，禁止 float
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InvoiceMatchStatus(str, enum.Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"


class InvoiceMatch(Base):
    """發票品項與訂單品項的比對候選紀錄，一筆發票品項可以有多個候選列。"""

    __tablename__ = "invoice_match"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_item_id: Mapped[int] = mapped_column(ForeignKey("invoice_item.id"))
    # nullable：代表「找不到匹配的候選」也是一種候選結果
    order_item_id: Mapped[int | None] = mapped_column(ForeignKey("order_item.id"))
    confidence_score: Mapped[float] = mapped_column(Float)  # 0.0~1.0，不是金額
    diff_reason: Mapped[str | None] = mapped_column(String)
    status: Mapped[InvoiceMatchStatus] = mapped_column(
        SAEnum(
            InvoiceMatchStatus,
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=20,
        ),
        server_default=InvoiceMatchStatus.PENDING.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Split(Base):
    """金額可追溯性（EB-4）要求拆成餐點/分攤/折抵三段，不只存一個總額。"""

    __tablename__ = "split"

    id: Mapped[int] = mapped_column(primary_key=True)
    group_member_id: Mapped[int] = mapped_column(ForeignKey("group_member.id"))
    meal_amount_int: Mapped[int] = mapped_column()
    delivery_share_int: Mapped[int] = mapped_column()
    # 服務費與外送費分開記（訪談確認 Uber Eats 就是「餐錢／服務費／運費」三項分開），
    # 合併會讓團員看不懂自己在付什麼
    service_fee_share_int: Mapped[int] = mapped_column()
    # 折扣、尾差調整依設計可能是負值，不加非負限制（否則會讓拆帳不變式無法成立）
    discount_share_int: Mapped[int] = mapped_column()
    remainder_adjustment_int: Mapped[int] = mapped_column()  # 待 V-2 查證，見路線圖
    final_amount_int: Mapped[int] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # 團長覆核調整時更新（問題定義 5.6.1）
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PaymentStatus(str, enum.Enum):
    UNPAID = "UNPAID"
    PAID = "PAID"


class Payment(Base):
    __tablename__ = "payment"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 一筆拆帳最多一筆收款紀錄（2026-09-29 加唯一約束）。
    # 沒有這條約束的話，重複建立會讓同一個人出現兩筆「未付」，未付清單就算錯了
    split_id: Mapped[int] = mapped_column(ForeignKey("split.id"), unique=True)
    # 轉帳備註碼。原本要團員填在銀行備註欄，讓團長對出是誰轉的（BR-13）。
    # ⚠️ 2026-09-29 起不再顯示：使用者實測後認為跟末五碼重複，改只用末五碼。
    # 欄位保留（非空、唯一），建立收款紀錄時照樣產生——拿掉要做 migration，
    # 而保留沒有壞處，之後如果要恢復也不用動資料表
    transfer_note_code: Mapped[str] = mapped_column(String(8), unique=True)
    # 團員自行回報的轉出帳號末五碼，給團長核對用（可留空＝還沒回報）
    reported_account_last5: Mapped[str | None] = mapped_column(String(5))
    status: Mapped[PaymentStatus] = mapped_column(
        SAEnum(
            PaymentStatus,
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=20,
        ),
        server_default=PaymentStatus.UNPAID.value,
    )
    marked_paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
