"""菜單規則的純邏輯測試（FR-06、BR-08、UC-04）。

不需要資料庫，Docker 沒開也跑得動（NFR-03）。
"""

import pytest
from pydantic import ValidationError

from app.models.menu import MenuStatus
from app.schemas import menu as menu_schema
from app.services import menu_service as ms

# ---------------------------------------------------------------------------
# 品項名稱
# ---------------------------------------------------------------------------


def test_item_name_is_trimmed() -> None:
    """「珍奶」與「珍奶 」在畫面上一模一樣，不去空白會變成兩個品項。"""
    assert ms.validate_item_name("  珍珠奶茶  ") == "珍珠奶茶"


def test_rejects_blank_item_name() -> None:
    with pytest.raises(ValueError, match="不能是空白"):
        ms.validate_item_name("   ")


def test_rejects_overlong_item_name() -> None:
    with pytest.raises(ValueError, match="不能超過"):
        ms.validate_item_name("珍" * (ms.MAX_ITEM_NAME_LENGTH + 1))


def test_accepts_name_at_exactly_max_length() -> None:
    """邊界值：剛好等於上限要通過，不能差一個字就擋掉。"""
    name = "珍" * ms.MAX_ITEM_NAME_LENGTH
    assert ms.validate_item_name(name) == name


# ---------------------------------------------------------------------------
# 品項價格
# ---------------------------------------------------------------------------


def test_accepts_zero_price() -> None:
    """0 元要放行——招待小菜、活動贈品確實存在。

    擋掉的話團長只能填假價格繞過，反而讓拆帳算錯。
    """
    ms.validate_item_price(0)


def test_rejects_negative_price() -> None:
    with pytest.raises(ValueError, match="不能是負數"):
        ms.validate_item_price(-1)


def test_rejects_absurd_price() -> None:
    """擋掉打錯小數點的情況。

    一份便當不會是十萬元，而那種錯誤會一路傳到拆帳，
    讓某個人收到天文數字的帳單——到那時候才發現，錢已經收過一輪了。
    """
    with pytest.raises(ValueError, match="不合理"):
        ms.validate_item_price(ms.MAX_ITEM_PRICE + 1)


def test_accepts_price_at_exactly_max() -> None:
    ms.validate_item_price(ms.MAX_ITEM_PRICE)


# ---------------------------------------------------------------------------
# 可否編輯（BR-08 的「校正 → 確認」界線）
# ---------------------------------------------------------------------------


def test_draft_menu_is_editable() -> None:
    ms.ensure_menu_is_editable(MenuStatus.DRAFT)


def test_confirmed_menu_is_not_editable() -> None:
    """確認後開放點餐，中途改價格會讓先點的人跟後點的人金額不同。

    📌 注意這**不是**怕弄壞既有訂單——`order_item.subtotal_int` 是
    下單當下的金額快照，改菜單不會動到它。真正的問題是公平性。
    """
    with pytest.raises(ValueError, match="已經確認"):
        ms.ensure_menu_is_editable(MenuStatus.CONFIRMED)


# ---------------------------------------------------------------------------
# 確認菜單
# ---------------------------------------------------------------------------


def test_can_confirm_draft_with_items() -> None:
    ms.ensure_menu_can_be_confirmed(MenuStatus.DRAFT, item_count=1)


def test_cannot_confirm_twice() -> None:
    """重複點確認按鈕不該有副作用。"""
    with pytest.raises(ValueError, match="已經確認過"):
        ms.ensure_menu_can_be_confirmed(MenuStatus.CONFIRMED, item_count=3)


def test_cannot_confirm_empty_menu() -> None:
    """空菜單確認了也沒用——團員打開只會看到空白，
    而且無從判斷是「團長還沒建好」還是「系統壞了」。
    """
    with pytest.raises(ValueError, match="至少要有一個品項"):
        ms.ensure_menu_can_be_confirmed(MenuStatus.DRAFT, item_count=0)


# ---------------------------------------------------------------------------
# 退回草稿（確認後發現打錯字的逃生門）
# ---------------------------------------------------------------------------


def test_can_reopen_confirmed_menu_before_anyone_orders() -> None:
    """還沒有人點餐就可以退回草稿修正。"""
    ms.ensure_menu_can_reopen(MenuStatus.CONFIRMED, order_item_count=0)


def test_cannot_reopen_after_someone_ordered() -> None:
    """已經有人點餐就不能退回——團員會看到自己點的東西改名或消失。"""
    with pytest.raises(ValueError, match="已經有人點餐"):
        ms.ensure_menu_can_reopen(MenuStatus.CONFIRMED, order_item_count=1)


def test_cannot_reopen_a_draft() -> None:
    """本來就是草稿，退回沒有意義，要明確告知而不是默默成功。"""
    with pytest.raises(ValueError, match="本來就是草稿"):
        ms.ensure_menu_can_reopen(MenuStatus.DRAFT, order_item_count=0)


# ---------------------------------------------------------------------------
# can_reopen：給畫面用的布林版本
# ---------------------------------------------------------------------------


def test_can_reopen_mirrors_ensure_exactly() -> None:
    """`can_reopen()` 必須跟 `ensure_menu_can_reopen()` 給出一致的答案。

    ⚠️ 這條在防止兩份規則漂移。如果畫面顯示「可以退回」但按下去被拒絕，
    使用者會完全不知道發生了什麼事——而那種不一致沒有任何訊號會提醒我們。
    """
    cases = [
        (MenuStatus.CONFIRMED, 0),
        (MenuStatus.CONFIRMED, 1),
        (MenuStatus.CONFIRMED, 99),
        (MenuStatus.DRAFT, 0),
        (MenuStatus.DRAFT, 5),
    ]
    for status, count in cases:
        allowed_by_ensure = True
        try:
            ms.ensure_menu_can_reopen(status, count)
        except ValueError:
            allowed_by_ensure = False

        assert ms.can_reopen(status, count) is allowed_by_ensure, (
            f"{status} / {count} 筆訂單品項，兩個函式答案不一致"
        )


def test_can_reopen_is_true_only_for_confirmed_without_orders() -> None:
    """只有「已確認 ＋ 沒人點餐」這一種組合是 True。"""
    assert ms.can_reopen(MenuStatus.CONFIRMED, 0) is True
    assert ms.can_reopen(MenuStatus.CONFIRMED, 1) is False
    assert ms.can_reopen(MenuStatus.DRAFT, 0) is False


# ---------------------------------------------------------------------------
# Vision / confirm API contracts
# ---------------------------------------------------------------------------


def test_recognized_item_allows_an_uncertain_price() -> None:
    item = menu_schema.RecognizedMenuItem(
        name="雞腿便當",
        price_int=None,
        source_text="雞腿便當 價格模糊",
    )

    assert item.price_int is None


def test_photo_confirm_accepts_integer_prices_including_zero() -> None:
    request = menu_schema.MenuConfirmRequest(
        source="PHOTO",
        items=[{"name": "招待小菜", "price_int": 0}],
    )

    assert request.items[0].price_int == 0


@pytest.mark.parametrize("price", [None, -1])
def test_photo_confirm_rejects_missing_or_negative_prices(price: int | None) -> None:
    with pytest.raises(ValidationError):
        menu_schema.MenuConfirmRequest(
            source="PHOTO",
            items=[{"name": "雞腿便當", "price_int": price}],
        )


def test_photo_confirm_rejects_an_empty_item_list() -> None:
    with pytest.raises(ValidationError):
        menu_schema.MenuConfirmRequest(source="PHOTO", items=[])


@pytest.mark.parametrize(
    "items",
    [
        [("雞腿便當", 120), ("雞腿便當", 130)],
        [(" 招牌   雞腿 ", 120), ("招牌 雞腿", 120)],
        [("Cola", 30), ("  cola  ", 30)],
    ],
)
def test_photo_confirm_rejects_normalized_duplicate_names(
    items: list[tuple[str, int]],
) -> None:
    with pytest.raises(ValueError):
        ms.validate_unique_menu_items(items)


def test_photo_confirm_allows_distinct_flattened_size_names() -> None:
    ms.validate_unique_menu_items([("珍珠奶茶（中杯）", 50), ("珍珠奶茶（大杯）", 60)])
