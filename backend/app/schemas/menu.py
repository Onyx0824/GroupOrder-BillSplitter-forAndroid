"""菜單與品項的 API 型別（UC-04、FR-04~06）。

命名沿用 `app/schemas/auth.py` 定下的規則：`XxxCreate` 是請求、`XxxRead` 是回應。
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.menu import MenuSource, MenuStatus
from app.services.menu_service import MAX_ITEM_NAME_LENGTH, MAX_ITEM_PRICE


class MenuItemCreate(BaseModel):
    """新增或修改一個品項（FR-06）。"""

    name: str = Field(min_length=1, max_length=MAX_ITEM_NAME_LENGTH)
    # ⚠️ 欄位名帶 `_int` 是刻意的（AGENTS.md 3.2）：金額一律用整數，
    # 以「元」為單位。名字裡寫明型別，讓人在 code review 時一眼看出
    # 有沒有人不小心傳了小數
    price_int: int = Field(ge=0, le=MAX_ITEM_PRICE)


class MenuItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    price_int: int


class RecognizedMenuItem(BaseModel):
    """AI 從圖片提出的候選品項；不確定的價格保留為 ``None``。"""

    name: str = Field(min_length=1, max_length=MAX_ITEM_NAME_LENGTH)
    price_int: int | None = Field(default=None, ge=0, le=MAX_ITEM_PRICE)
    source_text: str


class MenuRecognitionRead(BaseModel):
    """圖片辨識結果，只是候選，不代表已寫入或發布菜單。"""

    items: list[RecognizedMenuItem]
    warnings: list[str]
    unresolved_texts: list[str]


class MenuConfirmRequest(BaseModel):
    """團長校正 AI 候選後，一次寫入並確認菜單的可選 payload。"""

    source: Literal[MenuSource.PHOTO]
    items: list[MenuItemCreate] = Field(min_length=1)


class MenuCreate(BaseModel):
    """建立菜單（UC-04）。

    v1 只開放 `MANUAL`（手動輸入）。另外兩條路徑（貼文字解析、拍照辨識）
    需要先選定 AI 供應商，見架構設計第 6 節。
    ⚠️ 仍然把 `source` 放進 API 而不是後端寫死，是因為三條路徑之後會共用
    同一支端點——先留好欄位，之後補上不用改前端的呼叫方式。
    """

    source: MenuSource = MenuSource.MANUAL
    #: 建立時可以一次帶入品項，也可以先建空菜單再逐個加
    items: list[MenuItemCreate] = Field(default_factory=list)


class MenuRead(BaseModel):
    """回傳給前端的菜單。

    含 `items`，因為畫面上「菜單」跟「品項清單」永遠一起出現——
    分成兩支 API 只會讓前端多跑一趟。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    group_id: int
    status: MenuStatus
    source: MenuSource
    items: list[MenuItemRead]
    #: 目前有幾筆訂單品項參照這份菜單。
    #: ⚠️ 由後端算好再送，不讓前端自己推論——「能不能退回草稿」這個判斷
    #: 牽涉到金額公平性，規則只能有一份，而那一份在 menu_service
    order_item_count: int
    #: 現在能不能退回草稿（已確認 ＋ 還沒有人點餐）。
    #: 前端靠這個決定要不要顯示「退回草稿」按鈕，以及文案怎麼寫——
    #: 沒有這個欄位的話，前端只能顯示一顆按了才知道會不會失敗的按鈕
    can_reopen: bool
    created_at: datetime
    updated_at: datetime
