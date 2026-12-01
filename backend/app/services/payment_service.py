"""收款追蹤的規則（UC-11、FR-20~FR-22c、BR-11、BR-13）。

純邏輯層，不碰資料庫也不碰 HTTP（AGENTS.md 3.4）。

## 這個系統怎麼「收款」

不串金流（BR-11，理由見問題定義 5.7.3）。流程是：

```
團員看到：要付 91 元、付到「國泰 013-123456789」
團員轉帳 → 回報「已轉帳」＋轉出帳號末五碼 12345
團長打開銀行 App 看到一筆 91 元、轉出帳號尾數 12345 → 在系統標記已收款
```

**末五碼是整個流程的關鍵**（BR-13）：團長看到帳戶多了 91 元，
沒有它的話，他只能靠記憶猜是誰轉的——那正是這個系統要解決的痛點。

📌 2026-09-29 以前還有一組「轉帳備註碼」要團員填在銀行備註欄。使用者實測後
認為跟末五碼重複，已從畫面上拿掉（BR-13 修正）。`generate_transfer_code` 仍保留：
`payment.transfer_note_code` 欄位非空、有唯一約束，建立收款紀錄時照樣要填。
"""

import secrets
import unicodedata
from dataclasses import dataclass

from app.models.billing import PaymentStatus

#: 轉帳備註碼的長度。
#:
#: **只用數字**：有些銀行 App 或 ATM 的備註欄只能輸入數字。
#: 英數混合雖然組合更多，但團員遇到不能輸入字母的備註欄時就沒辦法用了。
#: 6 位數字是 100 萬種組合，資料庫有唯一約束，重複時重新產生一個即可
TRANSFER_CODE_LENGTH = 6

#: 收款資訊的長度上限。夠寫「國泰世華 013 帳號 1234-5678-9012 王小明」
MAX_PAYMENT_ACCOUNT_LENGTH = 100


def generate_transfer_code() -> str:
    """產生一組轉帳備註碼（例如 `482913`）。

    用 `secrets` 而不是 `random`：備註碼雖然不是密碼，但可以被猜中的話，
    有心人可以用別人的備註碼轉一小筆錢來混淆團長的對帳。
    """
    return "".join(secrets.choice("0123456789") for _ in range(TRANSFER_CODE_LENGTH))


def validate_payment_account(raw: str) -> str:
    """整理並檢查團長填的收款資訊。回傳去掉前後空白的版本。"""
    text = raw.strip()
    if not text:
        raise ValueError("請填收款資訊，例如銀行代碼與帳號")
    if len(text) > MAX_PAYMENT_ACCOUNT_LENGTH:
        raise ValueError(f"收款資訊最多 {MAX_PAYMENT_ACCOUNT_LENGTH} 個字")
    return text


def validate_account_last5(raw: str) -> str:
    """檢查團員回報的轉出帳號末五碼（FR-22b）。

    ⚠️ 先把全形轉成半形。中文輸入法開在全形模式時會打出「１２３４５」，
    而 Python 的 `isdecimal()` 會把全形數字也當成數字放行——存進資料庫後，
    團長拿「１２３４５」去對銀行 App 上的「12345」就對不上。
    """
    text = unicodedata.normalize("NFKC", raw).strip()
    if len(text) != 5 or not (text.isascii() and text.isdigit()):
        raise ValueError("請填轉出帳號的最後 5 碼數字")
    return text


def ensure_can_mark_paid(status: PaymentStatus) -> None:
    """團長標記已收款（FR-21）。已經標過就擋下——重複按通常是按鈕沒停用。"""
    if status is PaymentStatus.PAID:
        raise ValueError("這筆已經標記為已收款了")


def ensure_can_unmark(status: PaymentStatus) -> None:
    """團長取消已收款的標記（2026-09-29 決定：結案前可以取消，標錯人很常見）。"""
    if status is PaymentStatus.UNPAID:
        raise ValueError("這筆還沒標記為已收款")


def ensure_can_report(status: PaymentStatus) -> None:
    """團員回報已轉帳（FR-22b）。團長已經確認收到了，就不用再回報。"""
    if status is PaymentStatus.PAID:
        raise ValueError("團長已經確認收到你的款項了，不用再回報")


def is_acted_on(status: PaymentStatus, reported_account_last5: str | None) -> bool:
    """這筆收款是不是已經有人動作過了（團長標記收到，或團員回報轉帳）。

    ⚠️ 用來決定「還能不能重算拆帳」。有人動作過就不能重算：
    重算會改變金額，而團員可能已經照舊金額轉帳、團長可能已經照舊金額收款。
    還沒有人動作之前，收款紀錄可以跟著拆帳一起刪掉重建。
    """
    return status is PaymentStatus.PAID or reported_account_last5 is not None


@dataclass(frozen=True)
class PaymentLine:
    """計算彙總用的一筆收款：要收多少、收到了沒、團員回報了沒。"""

    amount_int: int
    status: PaymentStatus
    reported: bool


@dataclass(frozen=True)
class PaymentSummary:
    """收款進度（畫面 8 最上面那一塊）。"""

    expected_int: int  # 總共要收多少（不含團長自己那份）
    collected_int: int  # 已標記收到的
    pending_int: int  # 還沒收到的
    paid_count: int
    unpaid_count: int
    #: 團員說已轉帳、但團長還沒確認的筆數。團長最該先處理的就是這些：
    #: 錢可能已經在帳戶裡了，只差他去銀行 App 對一下
    reported_unpaid_count: int


def summarize(lines: list[PaymentLine]) -> PaymentSummary:
    """算出收款進度。"""
    paid = [line for line in lines if line.status is PaymentStatus.PAID]
    unpaid = [line for line in lines if line.status is PaymentStatus.UNPAID]
    collected = sum(line.amount_int for line in paid)
    expected = sum(line.amount_int for line in lines)
    return PaymentSummary(
        expected_int=expected,
        collected_int=collected,
        pending_int=expected - collected,
        paid_count=len(paid),
        unpaid_count=len(unpaid),
        reported_unpaid_count=sum(1 for line in unpaid if line.reported),
    )
