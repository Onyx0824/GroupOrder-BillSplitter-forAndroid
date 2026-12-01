"""User / Group / GroupMember：身分與團的核心表。

對應 docs/04-object-design/01_物件設計.md 第 1 節、第 2 節。
"""

import enum
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class User(Base):
    """只有團長需要帳號（物件設計 5.4.1）。"""

    __tablename__ = "user_"  # "user" 是 Postgres 保留字

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String, unique=True)
    password_hash: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class UserSession(Base):
    """團長登入後的 session（ADR-0007）。

    刻意不叫 `Session`——那個名字在 SQLAlchemy 裡已經是資料庫連線的意思，
    同一份檔案出現兩種 Session 會讓 import 的人分不清楚在講哪一個。

    為什麼存資料庫而不用 JWT：JWT 簽出去就收不回來，使用者按「登出」時
    伺服器沒有任何辦法讓它失效。存一列資料，登出就是刪掉那一列。
    """

    __tablename__ = "user_session"

    # 主鍵是 cookie 裡那個隨機字串的 **SHA-256**（64 個十六進位字元，剛好塞滿 String(64)）。
    # 查詢一定是「拿 cookie 值找 session」，所以用它當主鍵就省掉一個索引。
    #
    # ⚠️ 2026-09-27 以前這裡存的是 cookie 的**原值**（ADR-0011 修正）。原值的問題是
    # 資料庫外洩時攻擊者可以直接塞進 cookie 冒名登入——而團長的權限比團員大，
    # 當時團員 token 卻反而有雜湊保護。現在兩者一致
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_.id"))
    # 到期時間存絕對時刻而非「建立時間＋天數」，讓過期判斷是單純的大小比較，
    # 不必每次都重算；TIMESTAMPTZ 確保容器（UTC）與筆電（UTC+8）算出同一個結果
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SplitMethod(str, enum.Enum):
    """附加費用與折抵的分攤方法（BR-06 第 2 步）。"""

    EQUAL = "EQUAL"  # 平均分攤——v1 唯一支援的方法，訪談實證團購實務就是平均分
    PROPORTIONAL = "PROPORTIONAL"  # 依餐點金額比例，v1 不實作，保留選項值


class RemainderStrategy(str, enum.Enum):
    """尾差歸屬規則（BR-07）。"""

    # 團員的金額往對團長有利的方向取整，團長承接剩下的差額。
    # v1 唯一支援的規則，訪談結論見 docs/02-requirements/03_待確認事項訪談清單.md
    LEADER_ABSORBS = "LEADER_ABSORBS"


class Group(Base):
    __tablename__ = "group_"  # "group" 是 Postgres 保留字

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    store_name: Mapped[str] = mapped_column(String)
    # **原訂**截止時間。團長提前截單時這一欄**不會被改動**（BR-03a）
    cutoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # 團長按下「提前結束收單」的時間（FR-11a、BR-03a）。None 代表沒有提前截，
    # 一切照 cutoff_at 走。
    #
    # ⚠️ **為什麼要多一欄，而不是把 cutoff_at 改成現在**：
    # 覆寫的話，11:50 來點餐被擋的團員會看到「截止時間 11:45」，
    # 完全看不出團長提前改過——那正是本系統要消滅的「說不清楚」。
    # 兩個時間都留著，畫面才寫得出「原訂 12:00，團長於 11:45 提前結束收單」。
    #
    # ⚠️ 一旦寫入就**不可復原**（BR-03a）。這是 BR-03「團長無權在截止後解鎖」
    # 的直接延伸——同一條規則的兩面，不是兩條規則
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 團長的收款資訊，顯示在團員的「我要付多少」上（FR-20、2026-09-29 決定）。
    # 自由輸入（「國泰 013-123456789」或 LINE Pay 手機號都可以），每個團各自填——
    # 不同團可以用不同帳戶，也只會給這一團的團員看到。None 代表還沒填
    payment_account: Mapped[str | None] = mapped_column(String(100))
    # 結案時間（UC-13、TBD-05）。None 代表還沒結案。
    # ⚠️ 跟 closed_at 不一樣：closed_at 是「收單結束」，settled_at 是「整團結案」——
    # 收單結束後還要對帳、拆帳、收款，全部處理完（或團長決定不等了）才結案。
    # 結案後這一團的帳單、拆帳、收款、菜單都不能再改
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 邀請連結用的隨機字串（ADR-0007 3.4）。不能用 group_id 當網址，
    # 否則把 /join/1 改成 /join/2 就能看到別團的菜單與金額
    invite_token: Mapped[str] = mapped_column(String(32), unique=True)
    # 分攤方法與尾差規則都是「設定」而非寫死的常數（AGENTS.md 第 5 節）。
    # 刻意不給 server_default——由 group_service 在建團時明確指定，
    # 這樣規則是「看得見的指派」而不是藏在資料庫預設值裡。
    split_method: Mapped[SplitMethod] = mapped_column(
        SAEnum(SplitMethod, native_enum=False, create_constraint=True, length=20)
    )
    remainder_strategy: Mapped[RemainderStrategy] = mapped_column(
        SAEnum(RemainderStrategy, native_enum=False, create_constraint=True, length=30)
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class RoleEnum(str, enum.Enum):
    LEADER = "LEADER"  # 團長
    MEMBER = "MEMBER"  # 團員


class GroupMember(Base):
    """role 屬於「成員關係」，不屬於 User（物件設計 5.4.2 對應的規則）。"""

    __tablename__ = "group_member"
    __table_args__ = (
        # 同一個團裡不能有兩個同名的人（2026-09-23 修正）。
        #
        # 為什麼需要這個約束：顯示名稱是團員唯一的識別依據（他們沒有帳號），
        # 團長的收款清單上看到兩個「小明」根本分不出誰是誰。
        # 更嚴重的是拆帳按人頭平均分——多一筆重複的成員，就會多算一份帳單，
        # 而那份錢沒有人會付，最後由團長自己吸收。
        #
        # ⚠️ 這條約束是最後一道防線。API 層也會擋（回 409 並給出可讀訊息），
        # 但程式碼可能漏掉某條路徑，資料庫不會。
        UniqueConstraint(
            "group_id", "display_name", name="group_member_unique_display_name"
        ),
        # 同一個帳號在同一個團裡只能有一個身分。
        # 這條擋的是「團長點自己的邀請連結，把自己變成第二個團員」——
        # 那會讓同一個人在拆帳時被算兩次。
        # ⚠️ 用 UniqueConstraint 而非部分索引：Postgres 的唯一約束把 NULL
        # 視為互不相同，所以不綁帳號的團員（user_id = NULL）不受影響，
        # 想加幾個就加幾個，正是我們要的行為
        UniqueConstraint("group_id", "user_id", name="group_member_unique_user"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("group_.id"))
    # 團員可以不綁帳號（物件設計 5.4.1）
    user_id: Mapped[int | None] = mapped_column(ForeignKey("user_.id"))
    # 存雜湊值，不存明文（物件設計 v0.2 架構審查結論）。
    #
    # ⚠️ 2026-09-27 起存的是 SHA-256，**不是**比照密碼用 Argon2（ADR-0011）。
    # 唯一索引讓身分判斷可以「拿雜湊直接查一次」；改版前的 Argon2 舊格式
    # 會在團員下次使用時自動升級（見 dependencies.get_current_member）。
    # 團長這一列是 NULL（他用帳號登入）——Postgres 的唯一索引允許多個 NULL
    member_token_hash: Mapped[str | None] = mapped_column(
        String, unique=True, index=True
    )
    role: Mapped[RoleEnum] = mapped_column(
        SAEnum(
            RoleEnum,
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=20,
        )
    )
    display_name: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
