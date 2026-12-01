"""Menu / MenuItem：菜單與品項。

對應 docs/04-object-design/01_物件設計.md 第 1 節。
"""

import enum
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class MenuStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"


class MenuSource(str, enum.Enum):
    PASTED_TEXT = "PASTED_TEXT"  # 貼上文字
    PHOTO = "PHOTO"  # 拍照辨識
    MANUAL = "MANUAL"  # 手動輸入


class Menu(Base):
    """菜單屬於團，不共用（物件設計 5.4.3 對應的規則）。"""

    __tablename__ = "menu"
    __table_args__ = (
        # 一個團只有一份菜單（2026-09-23 加）。
        #
        # 為什麼要在資料庫層擋：沒有這條約束的話，「團員該看哪一份菜單」
        # 就變成一個沒有答案的問題——而那個問題不會在建立時爆，
        # 會在團員點餐看到兩份菜單時才爆。
        #
        # 團長改錯價格想重來的做法是「退回草稿」或「刪掉重建」，
        # 不是再開一份（見 app/services/menu_service.py）。
        UniqueConstraint("group_id", name="menu_one_per_group"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("group_.id"))
    status: Mapped[MenuStatus] = mapped_column(
        SAEnum(
            MenuStatus,
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=20,
        ),
        server_default=MenuStatus.DRAFT.value,
    )
    source: Mapped[MenuSource] = mapped_column(
        SAEnum(
            MenuSource,
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=20,
        )
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # status 變動時更新（例如草稿校正確認為正式菜單）
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class MenuItem(Base):
    """同品項不同大小/價格視為不同列，不做通用選項加價機制（物件設計 v0.2 架構審查結論）。"""

    __tablename__ = "menu_item"
    __table_args__ = (CheckConstraint("price_int >= 0", name="price_int_non_negative"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    menu_id: Mapped[int] = mapped_column(ForeignKey("menu.id"))
    name: Mapped[str] = mapped_column(String)
    price_int: Mapped[int] = mapped_column()  # 元，禁止 float（AGENTS.md 3.2）
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
