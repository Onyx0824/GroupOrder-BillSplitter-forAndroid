"""註冊、登入、查詢目前身分的 API 型別。

命名規則（之後所有 schema 都照這個走）：
- `XxxCreate`：建立資源時的請求內容
- `XxxRead`：回傳給前端的內容，**只放能公開的欄位**
- 請求與回應永遠是不同的類別，不要共用

⚠️ 這些類別的名字會原封不動變成前端的 TypeScript 型別名稱（AGENTS.md 3.5），
所以改名等於改前端的 API——不要隨手重新命名。
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.core import RoleEnum
from app.services.auth_service import MIN_PASSWORD_LENGTH


class UserCreate(BaseModel):
    """註冊（UC-01）。"""

    # EmailStr 會真的驗格式（要有 @、網域部分合法），不是只檢查字串非空。
    # 擋在這一層的好處是：錯誤訊息由 FastAPI 自動產生成 422，
    # 不會變成寫進資料庫之後才發現的髒資料
    email: EmailStr
    # min_length 寫在這裡是為了讓前端在送出前就看得到規則
    # （它會出現在 OpenAPI schema 裡）；auth_service 仍會再驗一次，
    # 因為 service 層不能假設呼叫端一定做過驗證
    password: str = Field(min_length=MIN_PASSWORD_LENGTH)


class UserLogin(BaseModel):
    """登入（UC-01）。"""

    email: EmailStr
    # 登入刻意**不**檢查長度：規則之後若放寬，舊密碼仍然要能登入。
    # 在登入端點擋長度只會把既有使用者鎖在門外，擋不到任何攻擊
    password: str


class UserRead(BaseModel):
    """回傳給前端的使用者資料。

    ⚠️ 這裡沒有 `password_hash`，而且**永遠不要加**。
    """

    # from_attributes 讓 Pydantic 能直接吃 SQLAlchemy 物件（讀屬性而不是讀 dict）
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    created_at: datetime


class ActorRead(BaseModel):
    """「現在是誰在操作」的回應（對應 ADR-0007 的兩種身分）。

    團長與團員是兩種不同的身分，但前端需要一個統一的方式問「我是誰」，
    所以用同一個型別表達，靠 `kind` 區分。

    這樣前端只要呼叫一支 `/api/auth/me` 就能決定要顯示團長介面還是團員介面，
    不必先猜自己是哪種身分、再挑不同的端點去問。
    """

    #: "USER"＝有帳號的使用者（團長）；"MEMBER"＝沒有帳號、靠 token 的團員
    kind: str
    #: 團長是 user.id，團員是 group_member.id
    id: int
    #: 團長顯示 email；團員顯示加入時填的名稱
    display: str
    #: 團員才有值——團員的身分一定綁在某一個團上（ADR-0007 2.2）
    group_id: int | None = None
    #: 團員才有值
    role: RoleEnum | None = None
