"""Order / OrderItem：訂單與品項。

對應 docs/04-object-design/01_物件設計.md 第 1 節、第 3 節（訂單狀態機）。
"""

import enum
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func, text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class OrderStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"
    LOCKED = "LOCKED"  # 截止時間到，系統自動執行，非人工


class Order(Base):
    __tablename__ = "order_"  # "order" 是 Postgres 保留字
    __table_args__ = (
        Index(
            "order_unique_active_group_member",
            "group_member_id",
            unique=True,
            postgresql_where=text("status <> 'CANCELLED'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_member_id: Mapped[int] = mapped_column(ForeignKey("group_member.id"))
    status: Mapped[OrderStatus] = mapped_column(
        SAEnum(
            OrderStatus,
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=20,
        ),
        server_default=OrderStatus.DRAFT.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # 每次狀態轉換時更新，對應問題定義「訂單會漏、會記錯版本」的可稽核性要求
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class OrderItem(Base):
    __tablename__ = "order_item"
    __table_args__ = (
        CheckConstraint("subtotal_int >= 0", name="subtotal_int_non_negative"),
        CheckConstraint("qty >= 1", name="qty_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("order_.id"))
    menu_item_id: Mapped[int] = mapped_column(ForeignKey("menu_item.id"))
    qty: Mapped[int] = mapped_column()
    subtotal_int: Mapped[int] = mapped_column()  # 元，禁止 float
    # 不影響價格的客製化備註（少冰/半糖/不辣等），影響價格的差異一律用不同 MenuItem 表達
    options_note: Mapped[str | None] = mapped_column(String)
    # 代訂：這份是替誰點的（UX 計畫問題 8）。NULL 代表下單者自己。
    # 只用來分清楚每份是誰的，付款一律算在下單者身上——
    # 被代訂的人沒有登入憑證，不替他建立團員或收款紀錄（2026-10-18 決定）
    recipient_name: Mapped[str | None] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
