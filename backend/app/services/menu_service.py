"""菜單的規則（FR-04~06、BR-08、BR-09、UC-04）。

純邏輯層，不碰資料庫也不碰 HTTP（AGENTS.md 3.4、NFR-03）。

**這一層真正在守的是 BR-08**：AI 的產出一律先進草稿，未經團長確認不得成為正式
資料。目前只做手動輸入這條路徑，但規則寫在這裡的意義是——之後補上「貼文字解析」
與「拍照辨識」時，那兩條路徑產出的草稿會走同一套確認規則，不必也不該各寫一份
（問題定義 5.5 解法零：三條路徑匯入同一條下游管線）。
"""

from collections.abc import Sequence

from app.models.menu import MenuStatus

#: 品項名稱的長度上限。跟 `GroupCreate.name` 一樣訂 50，
#: 因為菜單品項名稱（「珍珠奶茶大杯少冰」）通常比團名長不到哪去
MAX_ITEM_NAME_LENGTH = 50

#: 單一品項的價格上限（元）。訂這個數字不是因為技術限制，
#: 而是為了擋住打錯小數點的情況——一份便當不會是 100000 元，
#: 而那種錯誤會一路傳到拆帳，讓某個人收到天文數字的帳單
MAX_ITEM_PRICE = 100_000


def validate_unique_menu_items(items: Sequence[tuple[str, int]]) -> None:
    """Reject duplicate display names after whitespace/case normalization."""

    seen_names: set[str] = set()
    for name, _price_int in items:
        normalized_name = " ".join(name.split()).casefold()
        if normalized_name in seen_names:
            raise ValueError("菜單品項名稱不可重複")
        seen_names.add(normalized_name)


def validate_item_name(name: str) -> str:
    """檢查並整理品項名稱，回傳去掉前後空白的版本。

    為什麼要去空白：「珍奶」與「珍奶 」在畫面上看起來一模一樣，
    但會被當成兩個不同的品項——團員點餐時看到兩個「珍奶」會不知道差在哪，
    團長對帳時也會發現數量對不起來。
    """
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("品項名稱不能是空白")
    if len(cleaned) > MAX_ITEM_NAME_LENGTH:
        raise ValueError(f"品項名稱不能超過 {MAX_ITEM_NAME_LENGTH} 個字")
    return cleaned


def validate_item_price(price_int: int) -> None:
    """檢查品項價格（AGENTS.md 3.2：金額一律用整數，以「元」為單位）。

    允許 0 元——有些品項確實是免費的（招待小菜、加購活動的贈品），
    擋掉的話團長就得用假價格繞過，反而讓拆帳算錯。
    """
    if price_int < 0:
        raise ValueError("價格不能是負數")
    if price_int > MAX_ITEM_PRICE:
        raise ValueError(
            f"價格看起來不合理（超過 {MAX_ITEM_PRICE} 元），請確認是否打錯"
        )


def ensure_menu_is_editable(status: MenuStatus) -> None:
    """只有草稿狀態的菜單可以改品項（UC-04 的「校正 → 確認」流程）。

    📌 **先澄清一個想當然耳的理由**：確認後禁止修改**不是**因為會弄壞既有訂單。
    `order_item.subtotal_int` 是下單當下**複製**進去的金額快照，
    之後改菜單價格不會動到已經送出的訂單。

    真正的理由是**公平性與可解釋性**：菜單確認後就開放點餐，中途改價格會讓
    先點的人 60 元、後點的人 70 元，而團長要對全團解釋為什麼。
    UC-04 的流程也是「校正 → 確認 → 開放點餐」三段，確認就是那條界線。

    ⚠️ 真的改錯了怎麼辦：用 `ensure_menu_can_reopen()` 退回草稿，
    但前提是還沒有人點餐（見該函式）。
    """
    if status is not MenuStatus.DRAFT:
        raise ValueError("菜單已經確認，不能直接修改。請先退回草稿")


def ensure_menu_can_be_confirmed(status: MenuStatus, item_count: int) -> None:
    """確認菜單之前要檢查的事（UC-04 第 5 步、BR-09）。

    兩個條件：
    1. 還是草稿——已經確認過的不能再確認一次（重複點按鈕不該有副作用）
    2. 至少有一個品項——空菜單確認了也沒用，團員打開只會看到空白畫面，
       而且他無從判斷是「團長還沒建好」還是「系統壞了」
    """
    if status is not MenuStatus.DRAFT:
        raise ValueError("這份菜單已經確認過了")
    if item_count < 1:
        raise ValueError("菜單至少要有一個品項才能確認")


def can_reopen(status: MenuStatus, order_item_count: int) -> bool:
    """現在能不能退回草稿？給畫面決定要不要顯示按鈕用。

    ⚠️ 刻意用 `ensure_menu_can_reopen()` 實作，而不是把條件再寫一次——
    兩份規則遲早會漂移，然後畫面顯示「可以退回」但按下去被拒絕，
    使用者完全不知道發生什麼事。
    """
    try:
        ensure_menu_can_reopen(status, order_item_count)
    except ValueError:
        return False
    return True


def ensure_menu_can_reopen(status: MenuStatus, order_item_count: int) -> None:
    """把已確認的菜單退回草稿（確認後發現打錯字的逃生門）。

    ⚠️ **這條規則是實作時補上的判斷，規格沒有明文要求**。加它的理由：
    沒有逃生門的話，團長把「60」打成「600」並按下確認之後就無法挽回——
    只能開一個新的團重來，而那會讓已經加入的團員全部要重新加入。

    只有「還沒有任何人點餐」時才允許，因為：
    - 已有訂單卻改菜單，就是上面 `ensure_menu_is_editable()` 說的公平性問題
    - 而且團員會看到自己點的東西在菜單上消失或改名，無法解釋

    📌 為什麼用「訂單品項數」而不是「訂單數」判斷：團員可能建了空的訂單草稿
    （進了點餐畫面但還沒挑東西），那種狀態下退回草稿沒有任何損害。
    真正會受影響的是已經挑了品項的人。
    """
    if status is not MenuStatus.DRAFT and order_item_count > 0:
        raise ValueError("已經有人點餐了，不能退回草稿。請直接聯繫團員說明")
    if status is MenuStatus.DRAFT:
        raise ValueError("這份菜單本來就是草稿")
