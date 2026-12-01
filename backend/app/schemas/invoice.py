"""帳單（發票）的 API 型別（UC-08、FR-13、FR-13a、BR-12）。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class InvoiceUpsert(BaseModel):
    """團長輸入這次團購實際付了多少（FR-13）。

    ⚠️ **只有 `total_amount_int` 是必填**。BR-12 說得很清楚：品項明細是選配，
    只填總額就要能跑完拆帳、收款、結案——因為台灣的手搖店、便當店經常
    不提供明細，把明細列為必要條件會讓一半以上的場景用不了系統。

    三項附加費用預設 0，是為了讓「自取、沒有外送費」這個最常見的情況
    不用填任何額外欄位。
    """

    #: 實付給店家的總額。這是拆帳不變式的右邊，也是唯一的必要輸入
    total_amount_int: int = Field(gt=0)
    #: 外送費總額（不是每人分攤後的金額，是帳單上那一行）
    delivery_fee_int: int = Field(default=0, ge=0)
    #: 服務費總額。訪談確認確實存在（Uber Eats 是「餐錢／服務費／運費」三項分開）
    service_fee_int: int = Field(default=0, ge=0)
    #: 折抵總額，**一律填負數**（折價券 50 元填 `-50`）。
    #:
    #: ⚠️ 這個約定來自資料表與 `split_service` 的分攤邏輯：分攤時四項是直接
    #: 相加的，折抵若填正數，團員會變成「付得更多」。後端不會自動幫你取負值，
    #: 填正數會被擋下來——靜默改寫使用者送來的數字，會讓前端的 bug 永遠不被發現
    discount_int: int = Field(default=0, le=0)


class DiscrepancyRead(BaseModel):
    """帳單金額與訂單加總的差額（EB-5、UC-08 例外）。

    ⚠️ 這是**提示不是錯誤**，出現它不代表流程被擋住。差額有很多正當原因
    （店家算錯、少拿一份、有沒登記的費用），系統不替團長判斷是哪一種。
    """

    expected_total_int: int
    actual_total_int: int
    #: 實付 − 應該。正值＝付得比預期多
    difference_int: int
    #: 可直接顯示在畫面上的中文說明，已經寫明「這筆差額由團長吸收」
    message: str


class InvoiceRead(BaseModel):
    """一張帳單，附帶「跟訂單對不對得起來」的判斷。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    group_id: int
    total_amount_int: int
    delivery_fee_int: int
    service_fee_int: int
    discount_int: int
    created_at: datetime

    #: 已送出訂單的餐點總額。由後端算好一起送，前端才不用再打一次訂單看板 API
    #: 才能顯示「你輸入的 1200 跟訂單的 1150 差了 50」
    submitted_meal_total_int: int
    #: 對得起來就是 None
    discrepancy: DiscrepancyRead | None
