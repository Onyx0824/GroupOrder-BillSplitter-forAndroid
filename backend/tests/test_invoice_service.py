"""帳單驗證與差異偵測的測試（UC-08、FR-13、BR-12、EB-5）。

純邏輯測試，**不需要資料庫也不需要啟動 web server**（AGENTS.md 3.4）。

這裡測的重點不是「會不會擋下負數」這種表面行為，而是兩件真正會出事的事：

1. **折抵的正負號約定**——填錯號會讓團員多付錢，而且金額看起來很正常
2. **差額不能擋流程**——UC-08 的例外明寫「提示團長，但不阻擋後續流程」，
   寫成擋下來的話，店家算錯一次整團就卡死了
"""

import pytest

from app.services import invoice_service
from app.services.invoice_service import MAX_INVOICE_AMOUNT_INT
from app.services.split_service import InvoiceCharges


def _charges(
    total: int, delivery: int = 0, service: int = 0, discount: int = 0
) -> InvoiceCharges:
    """組一張帳單。只有總額是必填，對應 BR-12「只填總額也能跑完」。"""
    return InvoiceCharges(
        total_amount_int=total,
        delivery_fee_int=delivery,
        service_fee_int=service,
        discount_int=discount,
    )


# ---------------------------------------------------------------------------
# validate_charges：金額本身合不合法
# ---------------------------------------------------------------------------


def test_minimal_invoice_is_valid() -> None:
    """只填實付總額就該通過（BR-12：明細與費用都是選配）。

    這是台灣最常見的場景：便當店只給一張手寫金額，沒有外送費也沒有明細。
    """
    invoice_service.validate_charges(_charges(1200))  # 不該拋任何例外


def test_full_invoice_is_valid() -> None:
    """四項都填也要通過，折抵是負數。"""
    invoice_service.validate_charges(
        _charges(1200, delivery=60, service=30, discount=-50)
    )


@pytest.mark.parametrize("total", [0, -1])
def test_total_must_be_positive(total: int) -> None:
    """實付 0 元不是「免費」，是還沒填。"""
    with pytest.raises(ValueError, match="實付總額必須大於 0"):
        invoice_service.validate_charges(_charges(total))


def test_total_has_a_typo_guard() -> None:
    """多打幾個零要擋下來。

    這不是業務規則，是手滑防呆：一次團購付超過一百萬幾乎一定是打錯，
    而那個錯誤會一路傳到每個人的帳單上。
    """
    with pytest.raises(ValueError, match="多打了零"):
        invoice_service.validate_charges(_charges(MAX_INVOICE_AMOUNT_INT + 1))


def test_discount_must_be_negative() -> None:
    """⚠️ 折抵填正數要當場擋下，不可以偷偷幫使用者取負值。

    這是整個模組最重要的一條。折抵若以正數進到分攤邏輯，四項是直接相加的，
    團員會變成「付得更多」——而且金額長得很正常，沒有人會發現。

    後端不自動取負值，是因為靜默改寫送進來的數字，
    會讓「前端送錯」這個真正的 bug 永遠不會被發現。
    """
    with pytest.raises(ValueError, match="折抵要填負數"):
        invoice_service.validate_charges(_charges(1200, discount=50))


def test_zero_discount_is_fine() -> None:
    """沒有折價券就是 0，不該被「必須是負數」誤擋。"""
    invoice_service.validate_charges(_charges(1200, discount=0))


@pytest.mark.parametrize(
    ("field", "message"),
    [("delivery", "外送費不能是負數"), ("service", "服務費不能是負數")],
)
def test_fees_cannot_be_negative(field: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        invoice_service.validate_charges(_charges(1200, **{field: -1}))


def test_addons_cannot_exceed_total() -> None:
    """費用自己就超過實付總額，代表有數字打錯了。

    例：實付 500、外送費 800。無論怎麼分攤都會有人收到負數帳單——
    那時候才發現就太晚了，錯誤訊息也會變成看不懂的不變式失敗。
    """
    with pytest.raises(ValueError, match="比實付總額"):
        invoice_service.validate_charges(_charges(500, delivery=800))


# ---------------------------------------------------------------------------
# compare_with_orders：差額偵測（EB-5、UC-08 例外）
# ---------------------------------------------------------------------------


def test_no_discrepancy_when_numbers_match() -> None:
    """訂單加總 ＋ 費用 ＝ 實付 → 沒有差額。"""
    result = invoice_service.compare_with_orders(
        _charges(total=1200, delivery=60, discount=-50),
        submitted_meal_total_int=1190,  # 1190 + 60 - 50 = 1200
    )
    assert result is None


def test_discrepancy_reports_the_gap_and_who_absorbs_it() -> None:
    """付得比訂單多 → 要算出差額，並且講明是團長吸收。

    ⚠️ 「誰吸收」比數字本身更重要。BR-06 第 4 步是「團長 ＝ 實付 − Σ 團員」，
    所以任何對不上的金額最後都整包落在團長頭上。
    他有權在按下拆帳之前知道自己要吃下多少。
    """
    result = invoice_service.compare_with_orders(
        _charges(total=1250, delivery=60), submitted_meal_total_int=1150
    )

    assert result is not None
    assert result.expected_total_int == 1210  # 1150 + 60
    assert result.actual_total_int == 1250
    assert result.difference_int == 40
    assert "40" in result.message
    assert "團長" in result.message


def test_discrepancy_works_in_the_other_direction() -> None:
    """付得比訂單少也是差額（例如店家漏算一份）。"""
    result = invoice_service.compare_with_orders(
        _charges(total=1000), submitted_meal_total_int=1150
    )

    assert result is not None
    assert result.difference_int == -150
    # 訊息要講「從團長的應付金額扣掉」，不是丟一個負數給使用者自己解讀
    assert "扣掉" in result.message


def test_discrepancy_is_not_an_exception() -> None:
    """⚠️ 差額回傳值，不丟例外——UC-08 例外明寫「不阻擋後續流程」。

    寫成擋下來的話，店家算錯一次整團就卡死，而系統根本無從判斷
    「多出來的 40 元」是店家算錯還是有個沒登記的費用。
    """
    # 差很多也一樣只是回傳，不 raise
    result = invoice_service.compare_with_orders(
        _charges(total=99999), submitted_meal_total_int=100
    )
    assert result is not None


# ---------------------------------------------------------------------------
# 前置條件（UC-08、UC-09）
# ---------------------------------------------------------------------------


def test_invoice_requires_cutoff() -> None:
    """截單前不能填帳單（UC-08 前置條件）。

    截單前訂單還會變動，先填帳單再改單，兩邊就對不起來了——
    而且不會有任何錯誤，只會讓差額默默變大，最後由團長吸收。
    """
    with pytest.raises(ValueError, match="還沒結束收單"):
        invoice_service.ensure_can_enter_invoice(is_past_cutoff=False)

    invoice_service.ensure_can_enter_invoice(is_past_cutoff=True)


def test_split_preconditions_are_checked_in_order() -> None:
    """拆帳的三個前置條件，錯誤訊息要直接就是「下一步做什麼」。"""
    with pytest.raises(ValueError, match="還沒結束收單"):
        invoice_service.ensure_can_split(False, has_invoice=True, participant_count=2)

    with pytest.raises(ValueError, match="還沒輸入帳單"):
        invoice_service.ensure_can_split(True, has_invoice=False, participant_count=2)

    with pytest.raises(ValueError, match="沒有任何參與拆帳的成員"):
        invoice_service.ensure_can_split(True, has_invoice=True, participant_count=0)

    # 三個條件都成立就安靜通過
    invoice_service.ensure_can_split(True, has_invoice=True, participant_count=2)
