"""收款追蹤的 API 型別（UC-11、FR-20~FR-22c）。"""

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.billing import PaymentStatus
from app.services.payment_service import MAX_PAYMENT_ACCOUNT_LENGTH


class PaymentAccountUpdate(BaseModel):
    """團長填收款資訊。自由輸入，例如「國泰 013-123456789」或 LINE Pay 手機號。"""

    account: str = Field(max_length=MAX_PAYMENT_ACCOUNT_LENGTH)


class PaymentReport(BaseModel):
    """團員回報已轉帳（FR-22b）。"""

    #: 轉出帳號的最後 5 碼，給團長對照銀行的入帳紀錄
    account_last5: str = Field(max_length=10)


class MyPaymentRead(BaseModel):
    """團員自己的付款狀態（顯示在「我要付多少」上）。"""

    #: 轉帳時填在銀行備註欄的號碼。團長靠它認出這筆錢是誰轉的（BR-13）
    transfer_note_code: str
    status: PaymentStatus
    #: 團員回報的轉出帳號末五碼；None 代表還沒回報
    reported_account_last5: str | None
    marked_paid_at: datetime | None


class PaymentRowRead(MyPaymentRead):
    """團長收款追蹤頁的一列（畫面 8）。"""

    id: int
    group_member_id: int
    display_name: str
    amount_int: int


class PaymentSummaryRead(BaseModel):
    expected_int: int
    collected_int: int
    pending_int: int
    paid_count: int
    unpaid_count: int
    #: 團員說已轉帳、團長還沒確認的筆數——團長最該先處理的
    reported_unpaid_count: int


class PaymentBoardRead(BaseModel):
    """團長的收款追蹤（UC-11、畫面 8）。

    ⚠️ **不含團長自己**：團長那份是他自己負擔的，不需要轉給誰。
    """

    payment_account: str | None
    #: 排序：還沒付的在前面（團長要處理的），回報過轉帳的又排在更前面
    rows: list[PaymentRowRead]
    summary: PaymentSummaryRead
