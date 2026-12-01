"""建團、看團列表、加入團的 API 型別（UC-02、UC-03、UC-05）。

命名沿用 `app/schemas/auth.py` 定下的規則：`XxxCreate` 是請求、`XxxRead` 是回應。
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.core import RemainderStrategy, RoleEnum, SplitMethod


class GroupCreate(BaseModel):
    """建團（UC-03、FR-02）。"""

    name: str = Field(min_length=1, max_length=50)
    store_name: str = Field(min_length=1, max_length=50)
    # 必須帶時區。前端送 ISO 8601 格式（例如 "2026-09-30T18:00:00+08:00"），
    # Pydantic 會解析成 timezone-aware 的 datetime。
    # 不帶時區的字串會被 group_service 擋下來——刻意的，見該檔的 _require_aware
    cutoff_at: datetime
    # 給預設值讓前端可以不送。v1 也只支援這兩個值，
    # 但仍然放進 API 而不是寫死在後端，因為 AGENTS.md 第 5 節說這是「設定」
    split_method: SplitMethod = SplitMethod.EQUAL
    remainder_strategy: RemainderStrategy = RemainderStrategy.LEADER_ABSORBS


class GroupRead(BaseModel):
    """回傳給團長的團資料。

    ⚠️ 含 `invite_token`——這個欄位**只能給團長看**。
    團員拿到別人的邀請碼沒有直接危害（那本來就是拿來分享的），
    但把它放進任何團員也看得到的回應，等於讓團員能替團長發邀請。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    store_name: str
    cutoff_at: datetime
    split_method: SplitMethod
    remainder_strategy: RemainderStrategy
    invite_token: str
    created_at: datetime
    #: 是否已結束收單（BR-03、BR-03a）。由後端算好再送，
    #: 不讓前端自己比較時間——前端的時鐘是使用者的電腦時鐘，可能是錯的
    is_past_cutoff: bool
    #: 團長提前結束收單的時間（FR-11a）。None 代表沒有提前，一切照 `cutoff_at`。
    #:
    #: ⚠️ 這一欄要**顯示在畫面上**，不能只拿來當旗標。團員 11:50 來點餐被擋時，
    #: 他有權知道是「原訂 12:00 但團長 11:45 提前結束」，而不是以為自己記錯時間
    closed_at: datetime | None
    #: 結案時間（UC-13）。None 代表還沒結案；團列表靠它分「進行中／已結案」
    settled_at: datetime | None


class GroupPreview(BaseModel):
    """拿著邀請連結、但還沒加入時看到的資訊（UC-05 第一步）。

    這是**唯一一個不需要任何身分就能看的端點**，所以欄位要克制：
    只有「這是哪一團、還能不能加入」，看不到成員名單、訂單、金額。
    知道邀請碼的人本來就能加入，讓他先看到團名是合理的；
    但讓他看到誰已經點了什麼，就超出必要範圍了。
    """

    name: str
    store_name: str
    cutoff_at: datetime
    is_past_cutoff: bool
    #: 團長提前結束的時間。還沒加入的人也要看得到——
    #: 不然他會對著「12:00 截止」的畫面納悶為什麼按鈕是灰的
    closed_at: datetime | None
    #: 結案了沒。團員頁用它顯示「這團已結案」
    settled_at: datetime | None


class GroupJoin(BaseModel):
    """加入團（UC-05、FR-07）。只要顯示名稱，不需要註冊（NFR-01）。"""

    display_name: str = Field(min_length=1, max_length=20)


class MemberCredential(BaseModel):
    """加入成功後回傳的團員憑證。

    ⚠️ `member_token` 是**明文**，而且**只在這一次回應裡出現**——
    資料庫只存雜湊（SHA-256，ADR-0011），之後再也查不回來（ADR-0007 3.3）。
    前端必須把它存進 localStorage，弄丟就只能請團長重發邀請。
    """

    member_token: str
    group_id: int
    member_id: int
    display_name: str
    role: RoleEnum


class SettleRequest(BaseModel):
    """結案（UC-13）。

    還有人沒付款時，第一次送 `force=false` 會被擋下（409）並告訴你還有幾人、多少錢；
    團長看過未付名單、確定要結案，再送一次 `force=true`（TBD-05，2026-09-29 決定）。
    """

    force: bool = False
