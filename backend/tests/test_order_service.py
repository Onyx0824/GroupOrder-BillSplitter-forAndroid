"""訂單狀態機與點餐規則的測試（BR-03、BR-04、UC-06、UC-07）。

不需要資料庫，Docker 沒開也跑得動（NFR-03）。
"""

import pytest

from app.models.order import OrderStatus
from app.services import order_service as os_

# ---------------------------------------------------------------------------
# 狀態機（BR-04）
#
# 這一節用「窮舉所有組合」的方式測，而不是挑幾個案例。
# 理由：狀態機的錯誤通常不是「寫錯某一條」，而是「漏了某一條沒想到」——
# 挑案例只會測到想得到的那些。
# ---------------------------------------------------------------------------

#: BR-04 明文允許的四條轉換，從規格逐字抄過來當作獨立的事實來源。
#: ⚠️ 刻意不 import ALLOWED_TRANSITIONS——那樣等於拿程式碼驗證自己，
#: 程式碼寫錯的話測試會跟著錯
ALLOWED_BY_SPEC = {
    (OrderStatus.DRAFT, OrderStatus.CONFIRMED),
    (OrderStatus.CONFIRMED, OrderStatus.DRAFT),
    (OrderStatus.CONFIRMED, OrderStatus.CANCELLED),
    (OrderStatus.CONFIRMED, OrderStatus.LOCKED),
}


def test_every_transition_matches_the_spec() -> None:
    """窮舉 4×4 = 16 種組合，逐一對照 BR-04。

    這條測試的價值在於**它會抓到「多開放了一條」**——
    那種錯誤比「少開放一條」危險得多：少開放會有人抱怨，
    多開放則是默默讓不該發生的事發生（例如把 LOCKED 改回 DRAFT，
    等於繞過 BR-03 的截單強制執行）。
    """
    for current in OrderStatus:
        for target in OrderStatus:
            should_allow = (current, target) in ALLOWED_BY_SPEC
            try:
                os_.ensure_transition_allowed(current, target)
                actually_allowed = True
            except ValueError:
                actually_allowed = False

            assert actually_allowed is should_allow, (
                f"{current.value} → {target.value}："
                f"規格說{'可以' if should_allow else '不可以'}，"
                f"程式卻{'放行' if actually_allowed else '擋下'}"
            )


def test_locked_is_terminal_even_for_the_leader() -> None:
    """LOCKED 不能轉去任何狀態——BR-03 明文規定團長也無權解鎖。

    這是整個截單機制的意義所在：規則由系統執行，不是由人判斷。
    """
    for target in OrderStatus:
        with pytest.raises(ValueError, match="最終狀態"):
            os_.ensure_transition_allowed(OrderStatus.LOCKED, target)


def test_cancelled_is_terminal() -> None:
    """已取消的訂單不能復活——要重點就建一張新的。"""
    for target in OrderStatus:
        with pytest.raises(ValueError, match="最終狀態"):
            os_.ensure_transition_allowed(OrderStatus.CANCELLED, target)


def test_transition_to_self_is_rejected() -> None:
    """重複送出同一個動作不該有副作用。

    而且那通常代表前端的按鈕沒有在送出後停用，值得當場發現。
    """
    for status in OrderStatus:
        with pytest.raises(ValueError):
            os_.ensure_transition_allowed(status, status)


# ---------------------------------------------------------------------------
# 能不能點餐（UC-06 前置條件）
# ---------------------------------------------------------------------------


def test_can_order_when_menu_confirmed_and_before_cutoff() -> None:
    os_.ensure_can_order(menu_is_confirmed=True, is_past_cutoff=False)


def test_cannot_order_before_menu_is_confirmed() -> None:
    os_.ensure_can_order  # noqa: B018  （讓讀者看到測的是哪個函式）
    with pytest.raises(ValueError, match="還沒確認菜單"):
        os_.ensure_can_order(menu_is_confirmed=False, is_past_cutoff=False)


def test_cannot_order_after_cutoff() -> None:
    with pytest.raises(ValueError, match="收單已經結束"):
        os_.ensure_can_order(menu_is_confirmed=True, is_past_cutoff=True)


def test_menu_problem_is_reported_before_cutoff_problem() -> None:
    """兩個條件都不滿足時，先講「菜單還沒好」。

    因為那是團長的問題，不是團員太晚——訊息要讓人知道該找誰。
    """
    with pytest.raises(ValueError, match="還沒確認菜單"):
        os_.ensure_can_order(menu_is_confirmed=False, is_past_cutoff=True)


# ---------------------------------------------------------------------------
# 能不能改單（UC-07、BR-03）
# ---------------------------------------------------------------------------


def test_can_modify_confirmed_order_before_cutoff() -> None:
    os_.ensure_can_modify(OrderStatus.CONFIRMED, is_past_cutoff=False)


def test_cannot_modify_after_cutoff_even_if_status_is_stale() -> None:
    """過了截止時間就不能改，**即使狀態還是 CONFIRMED**。

    ⚠️ 這是惰性轉換的必要防線（ADR-0009 2.2）：資料庫裡的狀態可能還沒
    被更新成 LOCKED，如果只看狀態就會放行一個早該被鎖住的修改。
    先看時間才對。
    """
    with pytest.raises(ValueError, match="收單已經結束"):
        os_.ensure_can_modify(OrderStatus.CONFIRMED, is_past_cutoff=True)


def test_cannot_modify_locked_or_cancelled() -> None:
    with pytest.raises(ValueError, match="已鎖定"):
        os_.ensure_can_modify(OrderStatus.LOCKED, is_past_cutoff=False)
    with pytest.raises(ValueError, match="已取消"):
        os_.ensure_can_modify(OrderStatus.CANCELLED, is_past_cutoff=False)


# ---------------------------------------------------------------------------
# 數量與備註
# ---------------------------------------------------------------------------


def test_qty_must_be_at_least_one() -> None:
    """點 0 份的意思是「不要」，那該用刪除表達。

    留一筆數量 0 的資料會讓訂單看板出現「小明 珍奶 x0」這種雜訊。
    """
    with pytest.raises(ValueError, match="至少要 1"):
        os_.validate_qty(0)
    with pytest.raises(ValueError, match="至少要 1"):
        os_.validate_qty(-1)


def test_qty_upper_bound_catches_typos() -> None:
    os_.validate_qty(os_.MAX_ITEM_QTY)  # 邊界值要通過
    with pytest.raises(ValueError, match="不合理"):
        os_.validate_qty(os_.MAX_ITEM_QTY + 1)


def test_blank_note_becomes_none() -> None:
    """空字串與 None 統一成 None。

    資料庫裡同時存在 NULL 與 '' 兩種「沒有」，會讓之後每個查詢都要寫
    兩個條件，而漏掉一個就查錯。
    """
    assert os_.validate_options_note(None) is None
    assert os_.validate_options_note("") is None
    assert os_.validate_options_note("   ") is None


def test_note_is_trimmed() -> None:
    assert os_.validate_options_note("  少冰半糖  ") == "少冰半糖"


def test_note_length_limit() -> None:
    with pytest.raises(ValueError, match="不能超過"):
        os_.validate_options_note("冰" * (os_.MAX_OPTIONS_NOTE_LENGTH + 1))


def test_blank_recipient_name_means_the_orderer() -> None:
    """代訂名稱空白就是「自己」，統一存 None——LINE 加點要靠它找到自己那一筆。"""
    assert os_.validate_recipient_name(None) is None
    assert os_.validate_recipient_name("") is None
    assert os_.validate_recipient_name("   ") is None


def test_recipient_name_is_trimmed_and_limited() -> None:
    assert os_.validate_recipient_name("  小明  ") == "小明"
    os_.validate_recipient_name("名" * os_.MAX_RECIPIENT_NAME_LENGTH)  # 邊界值要通過
    with pytest.raises(ValueError, match="不能超過"):
        os_.validate_recipient_name("名" * (os_.MAX_RECIPIENT_NAME_LENGTH + 1))


# ---------------------------------------------------------------------------
# 小計
# ---------------------------------------------------------------------------


def test_subtotal_is_price_times_qty() -> None:
    assert os_.calculate_subtotal(unit_price_int=60, qty=3) == 180


def test_subtotal_allows_zero_price() -> None:
    """0 元品項（招待小菜）也要算得出來，結果是 0。"""
    assert os_.calculate_subtotal(unit_price_int=0, qty=2) == 0


def test_subtotal_rejects_negative_price() -> None:
    with pytest.raises(ValueError, match="單價不能是負數"):
        os_.calculate_subtotal(unit_price_int=-1, qty=1)


def test_subtotal_validates_qty_too() -> None:
    """小計函式自己也會檢查數量，不依賴呼叫端先檢查過。

    防呆重複一次的成本很低，而漏掉的代價是金額算錯。
    """
    with pytest.raises(ValueError, match="至少要 1"):
        os_.calculate_subtotal(unit_price_int=60, qty=0)


def test_subtotal_is_always_an_integer() -> None:
    """AGENTS.md 3.2：金額一律整數，禁止 float。

    這條看起來多餘，但它防的是「哪天有人為了折扣改成乘以 0.9」——
    那會讓型別默默變成 float，而浮點誤差會讓拆帳的核心不變式隨機失敗。
    """
    result = os_.calculate_subtotal(unit_price_int=33, qty=3)
    assert isinstance(result, int)
    assert not isinstance(result, bool)  # bool 是 int 的子類別，明確排除
