"""訂單的 API 型別（UC-06、UC-07、FR-08~12）。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.order import OrderStatus
from app.services.order_service import (
    MAX_ITEM_QTY,
    MAX_OPTIONS_NOTE_LENGTH,
    MAX_RECIPIENT_NAME_LENGTH,
)


class OrderItemCreate(BaseModel):
    """訂單裡的一個品項。"""

    menu_item_id: int
    qty: int = Field(ge=1, le=MAX_ITEM_QTY)
    #: 不影響價格的客製化備註（少冰／半糖／不辣）。
    #: 影響價格的差異一律用不同的 MenuItem 表達（物件設計 v0.2 結論），
    #: 否則拆帳時無從得知那個備註要加多少錢
    options_note: str | None = Field(default=None, max_length=MAX_OPTIONS_NOTE_LENGTH)
    #: 代訂：這份是替誰點的。不填代表下單者自己；付款一律算在下單者身上
    recipient_name: str | None = Field(
        default=None, max_length=MAX_RECIPIENT_NAME_LENGTH
    )


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    menu_item_id: int
    #: 品項名稱。從菜單 join 出來，讓前端不用再查一次菜單才知道點了什麼
    name: str
    qty: int
    #: ⚠️ 下單當下的金額快照，不是「現在的菜單價 × 數量」。
    #: 菜單價格之後改動不會影響這個值（order_service.calculate_subtotal）
    subtotal_int: int
    options_note: str | None
    #: NULL 代表下單者自己
    recipient_name: str | None


class OrderUpsert(BaseModel):
    """建立或整份取代一張訂單草稿（UC-06 第 4 步）。

    ⚠️ 刻意做成「整份取代」而不是逐項增刪。理由是點餐的心智模型是
    「我的這一單」——使用者在草稿畫面上加加減減，最後按一次送出。
    做成逐項 API 會讓前端要處理「哪些是新增、哪些是修改、哪些要刪」，
    而那個比對邏輯放在前端遲早會出錯。
    """

    items: list[OrderItemCreate] = Field(min_length=1)


class OrderRead(BaseModel):
    """一張訂單。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    group_member_id: int
    #: 下單的人。團員沒有帳號，顯示名稱就是他唯一的識別（ADR-0007）
    display_name: str
    #: 是不是團長自己的那一單（2026-09-30 實測回饋）。團長的 display_name
    #: 目前是他註冊用的 email，前端靠這個欄位改顯示「你（團長）」，
    #: 跟拆帳明細（SplitRead.is_leader）同一套做法
    is_leader: bool
    status: OrderStatus
    items: list[OrderItemRead]
    #: 這張訂單的總金額。由後端加總，不讓前端自己算——
    #: 前端算一次、後端算一次，兩邊遲早會不一致（架構設計第 2 節）
    total_int: int
    #: 現在還能不能改（未過截止時間 ＋ 狀態允許）。
    #: 由後端算好再送，前端才不用重現一遍規則
    can_modify: bool
    created_at: datetime
    updated_at: datetime


class OrderBoardRead(BaseModel):
    """團長的訂單看板（FR-12、畫面 5）。

    ⚠️ **「已送出」與「草稿」的金額刻意分成兩個欄位**（2026-09-26 修正）。

    原本只有一個 `total_int`，而它把草稿也加進去了。團長會照著那個數字
    去跟店家訂餐——但草稿的人如果最後沒按送出，截單後那筆訂單不會成立
    （草稿不會自動送出），錢就由團長自己吸收。

    分成兩個之後，「要訂多少」只有一個答案，不會被還沒確定的訂單污染。
    """

    orders: list[OrderRead]
    #: **團長該照著訂的金額**：只算已送出（CONFIRMED／LOCKED）的訂單。
    #: 拆帳時「餐點費用」那一段用的也是這個數字，兩邊必須一致
    submitted_total_int: int
    #: 還在草稿的金額。**僅供參考，不要加進 `submitted_total_int`**——
    #: 這些人點了東西但還沒按送出，截單後不會自動成立
    draft_total_int: int
    #: 已送出的訂單數
    submitted_count: int
    #: 還在草稿的訂單數。團長靠這個知道「還有幾個人要催」
    draft_count: int
    #: 這個團是否已截單。截單後看板就是最終結果，可以往下走對帳
    is_past_cutoff: bool
    #: **原訂**截止時間。看板要顯示「還剩多久」，也要在提前截單後
    #: 對照出「原訂幾點」（BR-03a）
    cutoff_at: datetime
    #: 團長提前結束收單的時間（FR-11a）。None 代表沒提前。
    #:
    #: ⚠️ 跟 `cutoff_at` 一起送，是為了讓畫面寫得出
    #: 「原訂 12:00，團長於 11:45 提前結束收單」這句完整的話。
    #: 只送一個旗標的話，團員只會看到「已截單」，不知道發生過什麼
    closed_at: datetime | None


class OrderItemDraftSummaryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    menu_item_id: int
    draft_total_qty: int
    draft_member_count: int


class OrderDraftSummaryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: list[OrderItemDraftSummaryRead]
    draft_order_count: int
    draft_item_count: int
    draft_total_int: int


class OrderItemDetailEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    order_item_id: int
    group_member_id: int
    display_name: str
    qty: int
    options_note: str | None
    #: 代訂名稱；NULL 代表下單者自己
    recipient_name: str | None
    subtotal_int: int
    order_status: OrderStatus
    can_modify: bool


class OrderItemDetailsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    menu_item_id: int
    name: str
    price_int: int
    draft_total_qty: int
    draft_member_count: int
    entries: list[OrderItemDetailEntryRead]


class OrderItemLeaderUpdate(BaseModel):
    qty: int = Field(ge=1, le=MAX_ITEM_QTY)
    options_note: str | None = Field(default=None, max_length=MAX_OPTIONS_NOTE_LENGTH)


class OrderDraftBatchSubmitRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    submitted_order_count: int
    submitted_item_count: int
    submitted_total_int: int
