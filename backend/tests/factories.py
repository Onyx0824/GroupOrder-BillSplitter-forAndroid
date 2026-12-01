"""測試用的資料建立工廠。

**為什麼需要這個檔案**（2026-09-22 新增）：
原本四個測試檔各自複製貼上同一段「建一個團」的程式碼，共 6 份。
ADR-0007 幫 `group_` 加了一個必填的 `invite_token` 欄位之後，
這 6 份全部壞掉，連帶讓 21 個測試變紅——**而它們其實都在測別的東西**
（發票、菜單、訂單），只是需要一個團當前置資料而已。

把「怎麼建一個最小可用的團」集中在這裡，之後再加必填欄位就只要改一個地方。
這是測試程式碼也需要設計的具體例子：重複的前置資料建立，
會讓資料模型的每一次演進都付出不成比例的修改成本。
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models.core import (
    Group,
    GroupMember,
    RemainderStrategy,
    RoleEnum,
    SplitMethod,
)
from app.services.auth_service import generate_invite_token

#: 測試用的預設截止時間。固定值而非 now()，讓測試結果可重現
DEFAULT_CUTOFF = datetime(2026, 9, 17, 18, 0, tzinfo=ZoneInfo("Asia/Taipei"))


def make_group(
    db_session: Session,
    *,
    name: str = "測試團",
    store_name: str = "測試店",
    cutoff_at: datetime = DEFAULT_CUTOFF,
) -> Group:
    """建一個最小可用的團，給需要前置資料的測試使用。

    分攤方法與尾差規則刻意寫死成 v1 唯一支援的組合（BR-06／BR-07），
    不開放參數——要測不同規則的測試應該自己明確建立 Group，
    讓「這個測試在測分攤規則」這件事在程式碼裡看得出來。

    `invite_token` 用真正的產生函式而不是固定字串，
    這樣才會順帶驗證產生的值確實塞得進 String(32) 欄位。
    """
    group = Group(
        name=name,
        store_name=store_name,
        cutoff_at=cutoff_at,
        split_method=SplitMethod.EQUAL,  # v1 只支援平均分（BR-06）
        remainder_strategy=RemainderStrategy.LEADER_ABSORBS,  # 團長承接尾差（BR-07）
        invite_token=generate_invite_token(),  # 每個團的邀請碼必須不同（ADR-0007 3.4）
    )
    db_session.add(group)
    db_session.flush()  # flush 讓資料庫配 id，但還沒 commit（測試結束會 rollback）
    return group


def make_group_member(
    db_session: Session,
    group: Group,
    *,
    display_name: str = "測試團員",
    role: RoleEnum = RoleEnum.MEMBER,
    user_id: int | None = None,
) -> GroupMember:
    """建立具明確團歸屬的最小成員資料。"""
    member = GroupMember(
        group_id=group.id,
        user_id=user_id,
        role=role,
        display_name=display_name,
    )
    db_session.add(member)
    db_session.flush()
    return member
