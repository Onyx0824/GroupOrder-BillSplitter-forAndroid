"""拆帳結果的 API 型別（UC-09、UC-10、FR-16~FR-18、EB-4）。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.invoice import InvoiceRead
from app.schemas.payment import MyPaymentRead


class SplitRead(BaseModel):
    """一位成員的應付金額，四段分開（FR-17、EB-4）。

    ⚠️ **四段金額不是為了好看，是這個系統的核心價值**。問題定義第一句話是
    「做一次沒人說得清楚規則的分帳」——只給一個總額就回到了原本的問題：
    團員收到「你要付 187 元」而不知道為什麼，只能選擇相信或不相信。

    四段相加必然等於 `final_amount_int`（後端每次寫入前都會驗，
    見 `split_service.verify_amount_breakdown`）。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    group_member_id: int
    #: 團員沒有帳號，顯示名稱是他唯一的識別（ADR-0007）
    display_name: str
    #: 團長要在畫面上標出來，因為尾差是算在他身上的（BR-07）
    is_leader: bool

    #: ① 自己點的東西（已送出訂單的品項小計加總）
    meal_amount_int: int
    #: ② 分攤到的外送費
    delivery_share_int: int
    #: ③ 分攤到的服務費
    service_fee_share_int: int
    #: ④ 分攤到的折抵，負值
    discount_share_int: int
    #: ⑤ 尾差調整。**只有團長會是非 0**（BR-07 的 `LEADER_ABSORBS`）。
    #:
    #: ⚠️ 這一欄**不得隱藏**。訪談的結論是團長多拿一點大家都能接受，
    #: 真正會出問題的是「藏在四捨五入裡」——所以規則是算出來、寫在畫面上
    remainder_adjustment_int: int
    #: ①+②+③+④+⑤
    final_amount_int: int

    created_at: datetime
    updated_at: datetime


class SplitBoardRead(BaseModel):
    """團長的拆帳結果總覽（UC-09、畫面 7）。"""

    splits: list[SplitRead]
    #: 依據的帳單，連同差額提示一起帶出來
    invoice: InvoiceRead
    #: Σ 所有人的 `final_amount_int`。依不變式必然等於 `invoice.total_amount_int`，
    #: 送出來是為了讓前端能把這條等式直接顯示給團長看——
    #: 「大家加起來 ＝ 你付出去的」是他最想確認的一件事
    total_final_amount_int: int
    #: 參與拆帳的人數（不含沒送出訂單的人）
    participant_count: int
    #: 這個團裡加入了但**沒有送出訂單**、因此不用付錢的人數。
    #: 顯示出來團長才不會以為系統漏算了誰
    excluded_count: int


class MySplitRead(BaseModel):
    """團員的「我要付多少」（UC-10、FR-17、EB-4）。

    刻意**不回傳其他人的金額**——團員只需要知道自己的（NFR-06 權限隔離）。
    """

    split: SplitRead
    group_name: str
    store_name: str
    #: 帳單的實付總額，讓團員能自己驗算「我這份是從多少錢裡分出來的」
    invoice_total_amount_int: int
    #: 一起分攤的人數
    participant_count: int
    #: 付款資訊（D-1，2026-09-29）：狀態、有沒有回報過末五碼。
    #: 放在這裡而不是另開端點：團員頁每 30 秒問一次這支，一起拿到就不用多發請求。
    #: 團長自己沒有收款紀錄（他那份是自己負擔的），所以是 None
    payment: MyPaymentRead | None
    #: 團長的收款資訊。團長還沒填是 None——畫面要提醒團員「等團長填好帳號」
    payment_account: str | None
