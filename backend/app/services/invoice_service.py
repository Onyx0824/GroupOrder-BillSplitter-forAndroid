"""發票（帳單）輸入與差異偵測（UC-08、FR-13、FR-13a、BR-12）。

⚠️ **這一層不做比對演算法**。FR-14 的品項比對（相似度、差異原因）擋在 TBD-03，
而 BR-12 已經把品項明細降為**選配**——只輸入實付總額就能跑完拆帳、收款、結案。
所以這個模組只處理「必要輸入」那條路徑：驗證金額、算出跟訂單的差額。

純邏輯層，不碰資料庫也不碰 HTTP（AGENTS.md 3.4、NFR-03）。

## 這個模組要回答的問題

團長付完錢，手上有一張收據。他打進系統的數字**沒有任何外部來源可以核對**——
系統只能拿它跟「訂單加總起來應該是多少」比。兩者不一樣是**正常的**
（外送費、服務費、折價券、店家算錯、少拿一份），所以差額不能當錯誤擋下來，
但**一定要算出來給團長看**：那個差額最後會整包落在團長頭上（BR-06 第 4 步），
他有權在按下去之前知道自己要吸收多少。
"""

from dataclasses import dataclass

from app.services.split_service import InvoiceCharges

#: 單筆帳單金額的上限（元）。純粹是**手滑防呆**，不是業務規則——
#: 一次團購付超過一百萬幾乎一定是多打了幾個零，而那個錯誤會讓某個人
#: 收到天文數字的帳單（同 `order_service.MAX_ITEM_QTY` 的理由）。
#:
#: 📌 這不牴觸 AGENTS.md 第 5 節「不要寫死金額」——那條講的是
#: 稅率、分攤比例、尾差規則這類**每一團可能不同的設定**。
#: 輸入合理範圍的上限不會因團而異，寫成設定只是多一個沒人會改的旋鈕
MAX_INVOICE_AMOUNT_INT = 1_000_000


@dataclass(frozen=True)
class InvoiceDiscrepancy:
    """帳單金額與訂單加總對不上的差額（EB-5、UC-08 例外）。

    ⚠️ 這是**提示，不是錯誤**。差額有很多正當原因，系統不該替團長判斷
    是哪一種——它只負責把數字攤開來，讓團長自己決定要不要回頭改。
    """

    #: 依訂單推算「應該」是多少：已送出訂單的餐點總額 ＋ 外送費 ＋ 服務費 ＋ 折抵
    expected_total_int: int
    #: 團長實際輸入的實付總額
    actual_total_int: int
    #: 實付 − 應該。正值＝付得比預期多，負值＝付得比預期少
    difference_int: int
    #: 給團長看的中文說明，直接顯示在畫面上
    message: str


def validate_charges(charges: InvoiceCharges) -> None:
    """檢查帳單各項金額本身合不合法（BR-05）。

    ⚠️ **折抵一律是負數**（折價券 50 元記作 `-50`）。這個約定來自資料表
    （`invoice.discount_int` 的註解）與 `split_service` 的分攤邏輯——
    分攤時三項費用是直接相加的，折抵若記成正數，團員會變成「付得更多」。

    這裡擋下正數而不是自動取負值，是刻意的：靜默改寫使用者送來的數字，
    會讓「前端送錯」這個真正的 bug 永遠不會被發現。

    例外：
        ValueError: 任一項金額不合法，訊息可直接顯示給團長看
    """
    if charges.total_amount_int <= 0:
        raise ValueError("實付總額必須大於 0 元")
    if charges.total_amount_int > MAX_INVOICE_AMOUNT_INT:
        raise ValueError(
            f"實付總額超過 {MAX_INVOICE_AMOUNT_INT} 元，請確認是不是多打了零"
        )
    if charges.delivery_fee_int < 0:
        raise ValueError("外送費不能是負數")
    if charges.service_fee_int < 0:
        raise ValueError("服務費不能是負數")
    if charges.discount_int > 0:
        raise ValueError("折抵要填負數（折價券 50 元請填 -50）")

    # 費用與折抵不能自己就超過實付總額——那代表其中一個數字打錯了。
    # 例：實付 500、外送費 800，無論怎麼分攤都會有人收到負數帳單
    addons = charges.delivery_fee_int + charges.service_fee_int + charges.discount_int
    if addons > charges.total_amount_int:
        raise ValueError(
            f"外送費＋服務費＋折抵合計 {addons} 元，"
            f"比實付總額 {charges.total_amount_int} 元還多，請確認金額"
        )


def compare_with_orders(
    charges: InvoiceCharges, submitted_meal_total_int: int
) -> InvoiceDiscrepancy | None:
    """比對帳單總額與訂單加總，算出差額（UC-08 例外、EB-5）。

    參數：
        charges: 團長輸入的帳單
        submitted_meal_total_int: **已送出訂單**的餐點總額。
            ⚠️ 必須跟訂單看板的 `submitted_total_int` 用同一組過濾條件
            （`order_service.SUBMITTED_STATUSES`），否則兩個畫面的數字會對不上

    回傳：
        沒有差額就回 None；有差額回 `InvoiceDiscrepancy`，呼叫端**照樣往下走**
    """
    expected = (
        submitted_meal_total_int
        + charges.delivery_fee_int
        + charges.service_fee_int
        + charges.discount_int
    )
    difference = charges.total_amount_int - expected
    if difference == 0:
        return None

    # 訊息要講「這筆錢最後會怎麼樣」，不是只報一個數字。
    # 團長真正要知道的是「這差額誰吸收」——答案永遠是他自己（BR-06 第 4 步）
    if difference > 0:
        detail = f"實付比訂單加總多 {difference} 元，這筆差額會算在你（團長）身上"
    else:
        detail = (
            f"實付比訂單加總少 {-difference} 元，這筆差額會從你（團長）的應付金額扣掉"
        )

    return InvoiceDiscrepancy(
        expected_total_int=expected,
        actual_total_int=charges.total_amount_int,
        difference_int=difference,
        message=(
            f"訂單加總推算應該是 {expected} 元"
            f"（餐點 {submitted_meal_total_int}＋外送 {charges.delivery_fee_int}"
            f"＋服務費 {charges.service_fee_int}＋折抵 {charges.discount_int}），"
            f"{detail}。"
        ),
    )


def ensure_can_enter_invoice(is_past_cutoff: bool) -> None:
    """檢查現在能不能輸入帳單（UC-08 前置條件：該團已截單）。

    **為什麼要擋在截單後**：截單前訂單還會變動，而帳單是「照著訂單去店家付的錢」。
    先填帳單、團員再改單，兩邊就對不起來了——而且不會有任何錯誤訊息，
    只會讓差額默默變大，最後由團長吸收。

    例外：
        ValueError: 還沒截單
    """
    if not is_past_cutoff:
        raise ValueError(
            "還沒結束收單，訂單可能還會變動。"
            "人都點好了的話，可以到訂單看板按「結束收單」"
        )


def ensure_can_split(
    is_past_cutoff: bool, has_invoice: bool, participant_count: int
) -> None:
    """檢查現在能不能算拆帳（UC-09 前置條件）。

    三個條件的順序是照「團長該先做哪件事」排的，讓錯誤訊息直接就是下一步指示。

    例外：
        ValueError: 條件不成立，訊息可直接顯示給團長看
    """
    if not is_past_cutoff:
        raise ValueError(
            "還沒結束收單，訂單可能還會變動，現在不能拆帳。"
            "人都點好了的話，可以到訂單看板按「結束收單」"
        )
    if not has_invoice:
        raise ValueError("還沒輸入帳單的實付總額，先填了才能拆帳")
    if participant_count <= 0:
        # 連團長自己都不在名單裡才會發生（理論上不可能，因為團長一定是成員）
        raise ValueError("這個團沒有任何參與拆帳的成員")
