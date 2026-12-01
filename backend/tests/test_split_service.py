"""拆帳邏輯的測試。

這份測試的重點不是「跑得動」，而是驗證 BR-06／BR-07 的每一條規則都真的成立，
特別是那條核心不變式——它是整個系統存在的理由。
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.models.core import RemainderStrategy, SplitMethod
from app.services.split_service import (
    InvoiceCharges,
    MemberMealTotal,
    SplitInvariantError,
    SplitResult,
    calculate_split,
    verify_amount_breakdown,
    verify_invariant,
)


def _charges(
    total: int, delivery: int = 0, service: int = 0, discount: int = 0
) -> InvoiceCharges:
    """組一筆帳單，預設只有餐點費用。"""
    return InvoiceCharges(
        total_amount_int=total,
        delivery_fee_int=delivery,
        service_fee_int=service,
        discount_int=discount,
    )


def _split(
    members: list[MemberMealTotal], charges: InvoiceCharges
) -> list[SplitResult]:
    """用 v1 的規則跑一次拆帳。"""
    return calculate_split(
        members,
        charges,
        split_method=SplitMethod.EQUAL,
        remainder_strategy=RemainderStrategy.LEADER_ABSORBS,
    )


# ---------------------------------------------------------------------------
# 訪談情境：這兩個案例直接來自 2026-09-17 的實際訪談回答，
# 是整份規格的來源。如果這兩個測試壞了，代表規則被改動了
# ---------------------------------------------------------------------------


def test_interview_case_delivery_fee_members_round_up() -> None:
    """訪談 A1：3 個人分 100 元外送費，團員各付 34（進位），團長吃差額。

    100 ÷ 3 = 33.33 → 團員進位成 34
    團長 = 100 − 34 − 34 = 32（比平均少付 2 元，就是「訂餐辛苦多拿一點」）
    """
    members = [
        MemberMealTotal(group_member_id=1, meal_amount_int=0, is_leader=True),
        MemberMealTotal(group_member_id=2, meal_amount_int=0, is_leader=False),
        MemberMealTotal(group_member_id=3, meal_amount_int=0, is_leader=False),
    ]
    results = _split(members, _charges(total=100, delivery=100))

    by_id = {r.group_member_id: r for r in results}
    assert by_id[2].final_amount_int == 34  # 團員進位
    assert by_id[3].final_amount_int == 34
    assert by_id[1].final_amount_int == 32  # 團長承接差額，少付 2 元
    assert by_id[1].remainder_adjustment_int == -2  # 而且這 2 元有被記錄下來


def test_interview_case_coupon_members_round_down() -> None:
    """訪談 A3：3 個人分 50 元折價券，團員各折 16（捨去），團長折 18。

    50 ÷ 3 = 16.67 → 團員捨去成 16（少折一點）
    團長 = 50 − 16 − 16 = 18（多折 2 元，方向跟 A1 一致：對團長有利）
    """
    members = [
        MemberMealTotal(group_member_id=1, meal_amount_int=100, is_leader=True),
        MemberMealTotal(group_member_id=2, meal_amount_int=100, is_leader=False),
        MemberMealTotal(group_member_id=3, meal_amount_int=100, is_leader=False),
    ]
    # 餐點共 300，折抵 50，所以實付 250
    results = _split(members, _charges(total=250, discount=-50))

    by_id = {r.group_member_id: r for r in results}
    assert by_id[2].discount_share_int == -16  # 團員只折 16
    assert by_id[3].discount_share_int == -16
    assert by_id[2].final_amount_int == 84  # 100 − 16
    assert by_id[1].final_amount_int == 82  # 團長實際折了 18
    assert by_id[1].remainder_adjustment_int == -2  # 團長多折的 2 元有記錄


# ---------------------------------------------------------------------------
# 核心不變式：用 property-based test 隨機產生大量組合，
# 這是問題定義 EB-2 指定的驗證方式
# ---------------------------------------------------------------------------


@given(
    meal_amounts=st.lists(
        st.integers(min_value=0, max_value=5000), min_size=1, max_size=12
    ),
    delivery=st.integers(min_value=0, max_value=500),
    service=st.integers(min_value=0, max_value=300),
    discount=st.integers(min_value=-500, max_value=0),
)
def test_invariant_holds_for_any_combination(
    meal_amounts: list[int], delivery: int, service: int, discount: int
) -> None:
    """不管餐點金額、費用、折抵怎麼組合，Σ 團員應付必須等於實付總額。

    這是 BR-06 第 6 步、也是整個系統最重要的一條規則（EB-2）。
    隨機測試比手寫幾個案例可靠得多——人想得到的邊界情況有限。
    """
    members = [
        MemberMealTotal(group_member_id=i, meal_amount_int=amount, is_leader=(i == 0))
        for i, amount in enumerate(meal_amounts)
    ]
    total = sum(meal_amounts) + delivery + service + discount

    results = _split(members, _charges(total, delivery, service, discount))

    # 不變式本身
    assert sum(r.final_amount_int for r in results) == total
    # 每個人的四段金額也要能加回自己的應付金額（EB-4）
    for r in results:
        verify_amount_breakdown(r)


@given(
    member_count=st.integers(min_value=1, max_value=10),
    delivery=st.integers(min_value=0, max_value=1000),
)
def test_only_leader_carries_remainder(member_count: int, delivery: int) -> None:
    """尾差只會落在團長身上，其他團員的 remainder_adjustment 一律是 0（BR-07）。"""
    members = [
        MemberMealTotal(group_member_id=i, meal_amount_int=0, is_leader=(i == 0))
        for i in range(member_count)
    ]
    results = _split(members, _charges(total=delivery, delivery=delivery))

    for r in results:
        if r.group_member_id == 0:
            continue
        assert r.remainder_adjustment_int == 0, "非團長不該有尾差調整"


@given(
    member_count=st.integers(min_value=2, max_value=10),
    delivery=st.integers(min_value=1, max_value=1000),
)
def test_leader_never_pays_more_than_members_on_fees(
    member_count: int, delivery: int
) -> None:
    """只分攤費用時，團長付的絕不會比團員多（訪談結論的方向性）。

    這條是在防止「取整方向寫反」——寫反的話系統會變成團長吃虧，
    正好是問題定義想解決卻搞錯方向的那個痛點。
    """
    members = [
        MemberMealTotal(group_member_id=i, meal_amount_int=0, is_leader=(i == 0))
        for i in range(member_count)
    ]
    results = _split(members, _charges(total=delivery, delivery=delivery))

    by_id = {r.group_member_id: r for r in results}
    leader_pays = by_id[0].final_amount_int
    member_pays = by_id[1].final_amount_int
    assert leader_pays <= member_pays


# ---------------------------------------------------------------------------
# 邊界與錯誤處理
# ---------------------------------------------------------------------------


def test_divides_evenly_leaves_no_remainder() -> None:
    """整除的情況不該產生任何尾差。"""
    members = [
        MemberMealTotal(group_member_id=i, meal_amount_int=0, is_leader=(i == 0))
        for i in range(4)
    ]
    results = _split(members, _charges(total=100, delivery=100))

    assert all(r.final_amount_int == 25 for r in results)
    assert all(r.remainder_adjustment_int == 0 for r in results)


def test_single_member_group_pays_everything() -> None:
    """只有團長一個人的團，他要付全部。"""
    members = [MemberMealTotal(group_member_id=1, meal_amount_int=60, is_leader=True)]
    results = _split(members, _charges(total=95, delivery=35))

    assert len(results) == 1
    assert results[0].final_amount_int == 95


def test_rejects_group_without_leader() -> None:
    """沒有團長就不能拆帳——尾差沒有歸屬對象（BR-01、BR-07）。"""
    members = [
        MemberMealTotal(group_member_id=1, meal_amount_int=60, is_leader=False),
        MemberMealTotal(group_member_id=2, meal_amount_int=60, is_leader=False),
    ]
    with pytest.raises(ValueError, match="團長"):
        _split(members, _charges(total=120))


def test_rejects_two_leaders() -> None:
    """一個團只能有一位團長（BR-01）。"""
    members = [
        MemberMealTotal(group_member_id=1, meal_amount_int=60, is_leader=True),
        MemberMealTotal(group_member_id=2, meal_amount_int=60, is_leader=True),
    ]
    with pytest.raises(ValueError, match="團長"):
        _split(members, _charges(total=120))


def test_rejects_unsupported_split_method() -> None:
    """v1 只支援平均分，用其他方法要明確拒絕而不是默默算錯。"""
    members = [MemberMealTotal(group_member_id=1, meal_amount_int=60, is_leader=True)]
    with pytest.raises(ValueError, match="分攤方法"):
        calculate_split(
            members,
            _charges(total=60),
            split_method=SplitMethod.PROPORTIONAL,
            remainder_strategy=RemainderStrategy.LEADER_ABSORBS,
        )


def test_verify_invariant_catches_tampering() -> None:
    """團長手動調整金額後若破壞不變式，必須被擋下來（UC-09 例外流程）。"""
    results = [
        SplitResult(
            group_member_id=1,
            meal_amount_int=60,
            delivery_share_int=0,
            service_fee_share_int=0,
            discount_share_int=0,
            remainder_adjustment_int=0,
            final_amount_int=60,
        )
    ]
    # 實付是 100，但拆帳只算了 60 —— 差 40 元沒有歸屬
    with pytest.raises(SplitInvariantError, match="差額"):
        verify_invariant(results, total_amount_int=100)


def test_rejects_empty_member_list() -> None:
    """沒有任何團員就不能拆帳。"""
    with pytest.raises(ValueError, match="至少要有一位團員"):
        _split([], _charges(total=100))


def test_rejects_zero_member_count_in_helper() -> None:
    """分攤函式收到 0 人要明確報錯，不能讓除以零的例外冒出去。"""
    from app.services.split_service import _split_evenly_favoring_leader

    with pytest.raises(ValueError, match="人數必須大於 0"):
        _split_evenly_favoring_leader(100, 0, round_up_for_members=True)


def test_verify_amount_breakdown_catches_inconsistency() -> None:
    """四段金額加起來對不上應付金額時要擋下來（EB-4 金額可追溯性）。

    這種情況代表某段被改過但總額沒跟著改——團員展開明細時會看到
    「60 + 34 = 100」這種算不通的畫面，比直接報錯更糟。
    """
    tampered = SplitResult(
        group_member_id=1,
        meal_amount_int=60,
        delivery_share_int=34,
        service_fee_share_int=0,
        discount_share_int=0,
        remainder_adjustment_int=0,
        final_amount_int=100,  # 實際上 60+34=94，不是 100
    )
    with pytest.raises(SplitInvariantError, match="金額組成對不上"):
        verify_amount_breakdown(tampered)


def test_rejects_unsupported_remainder_strategy() -> None:
    """不支援的尾差規則要明確拒絕。

    目前 RemainderStrategy 只有一個值，所以這個防呆分支用正常型別觸發不到，
    要塞一個假值才測得到。但這個防呆有意義——之後若有人新增第二種策略
    （例如「指定某人吃尾差」）卻忘了實作，這裡會擋下來，
    而不是默默用錯規則算錢。
    """
    members = [MemberMealTotal(group_member_id=1, meal_amount_int=60, is_leader=True)]
    with pytest.raises(ValueError, match="尾差規則"):
        calculate_split(
            members,
            _charges(total=60),
            split_method=SplitMethod.EQUAL,
            remainder_strategy="NOT_A_STRATEGY",  # type: ignore[arg-type]
        )
