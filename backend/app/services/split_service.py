"""拆帳計算：把一次團購的帳單，算成每位團員應付多少。

這是整個系統的核心價值——問題定義的第一句話就是「做一次沒人說得清楚規則的分帳」。

規格來源：`docs/02-requirements/02_軟體需求規格.md` 的 BR-05、BR-06、BR-07，
規則本身來自 2026-09-17 的實際訪談（見 `03_待確認事項訪談清單.md`）。

⚠️ 本模組刻意寫成純函式，不碰資料庫、不 import SQLAlchemy 的 Session：
   AGENTS.md 3.4 要求商業邏輯可以在不啟動 web server、不連資料庫的情況下測試。
   資料的讀寫由呼叫端（router 或更上層的服務）負責。
"""

from dataclasses import dataclass

from app.models.core import RemainderStrategy, SplitMethod


@dataclass(frozen=True)
class MemberMealTotal:
    """一位團員的餐點小計（由他確認的訂單品項加總而來）。"""

    group_member_id: int
    meal_amount_int: int  # 元，禁止 float（AGENTS.md 3.2）
    is_leader: bool  # 團長要承接尾差，所以要分辨（BR-07）


@dataclass(frozen=True)
class InvoiceCharges:
    """帳單上「要被分攤」的部分。餐點費用不在這裡——那個由各人的訂單決定。"""

    total_amount_int: int  # 實付給店家的總額，不變式的右邊就是它
    delivery_fee_int: int  # 外送費總額
    service_fee_int: int  # 服務費總額
    discount_int: int  # 折抵總額，負值（例如折價券記作 -50）


@dataclass(frozen=True)
class SplitResult:
    """一位團員的拆帳結果，四段金額分開存（EB-4 要求金額可展開）。"""

    group_member_id: int
    meal_amount_int: int
    delivery_share_int: int
    service_fee_share_int: int
    discount_share_int: int
    remainder_adjustment_int: int  # 只有團長會是非 0（BR-07）
    final_amount_int: int


class SplitInvariantError(Exception):
    """拆帳結果違反核心不變式時拋出。

    不變式：Σ 所有團員的 final_amount_int ≡ invoice.total_amount_int
    這條不成立就代表算錯了，寧可整筆拒絕也不能寫進資料庫——
    金額算錯而且沒人發現，比直接報錯嚴重得多。
    """


def _split_evenly_favoring_leader(
    total_int: int,
    member_count: int,
    round_up_for_members: bool,
) -> int:
    """算出「每位團員」分攤到的金額（團長的部分由呼叫端用減法算）。

    BR-06 第 3 步：團員的金額一律往「對團長有利」的方向取整。

    - 要付的費用（外送費、服務費）→ 團員往上**進位**，團長因此付得少
    - 要退的折抵（折價券）→ 團員往下**捨去**，團長因此折得多

    參數：
        total_int: 要分攤的總額（折抵是負值）
        member_count: 總人數，含團長
        round_up_for_members: True 代表團員往「絕對值變大」的方向取整

    回傳：
        每位團員分攤到的金額
    """
    if member_count <= 0:
        raise ValueError("人數必須大於 0")

    # Python 的 // 是「往負無窮取整」，對負數的行為跟直覺不同，
    # 所以這裡一律用絕對值計算，最後再把正負號放回去，避免踩到那個陷阱。
    sign = -1 if total_int < 0 else 1
    magnitude = abs(total_int)

    quotient, remainder = divmod(magnitude, member_count)
    if round_up_for_members and remainder:
        quotient += 1  # 除不盡就進位，多出來的部分由團長吸收

    return sign * quotient


def calculate_split(
    members: list[MemberMealTotal],
    charges: InvoiceCharges,
    split_method: SplitMethod,
    remainder_strategy: RemainderStrategy,
) -> list[SplitResult]:
    """計算一次團購中每位團員的應付金額。

    演算法完全照 BR-06 的六個步驟，每一步在下面都有對應註解。

    參數：
        members: 所有團員的餐點小計，必須剛好有一位 is_leader=True
        charges: 帳單上要分攤的費用與實付總額
        split_method: 分攤方法，v1 只支援 EQUAL（平均分）
        remainder_strategy: 尾差歸屬，v1 只支援 LEADER_ABSORBS（團長承接）

    回傳：
        每位團員一筆 SplitResult，順序與輸入相同

    例外：
        ValueError: 輸入不合法（沒有團長、人數為 0、不支援的方法）
        SplitInvariantError: 算出來的金額總和對不上實付總額
    """
    # ---- 前置檢查：輸入不合法就直接擋下，不要算出一個錯的結果 ----
    if not members:
        raise ValueError("至少要有一位團員才能拆帳")

    leaders = [m for m in members if m.is_leader]
    if len(leaders) != 1:
        # BR-01：一個團有且只有一位團長
        raise ValueError(f"必須剛好有一位團長，目前有 {len(leaders)} 位")

    if split_method is not SplitMethod.EQUAL:
        # v1 只實作平均分。之後要支援依比例分攤時，在這裡加分支即可，
        # 不要改動上面的取整邏輯（那是獨立的一層）
        raise ValueError(f"v1 尚未支援的分攤方法：{split_method}")

    if remainder_strategy is not RemainderStrategy.LEADER_ABSORBS:
        raise ValueError(f"v1 尚未支援的尾差規則：{remainder_strategy}")

    member_count = len(members)
    leader = leaders[0]

    # ---- 第 2、3 步：分攤附加費用與折抵，團員的金額往對團長有利的方向取整 ----
    # 費用是要付的錢 → 團員進位（付多一點）
    delivery_per_member = _split_evenly_favoring_leader(
        charges.delivery_fee_int, member_count, round_up_for_members=True
    )
    service_per_member = _split_evenly_favoring_leader(
        charges.service_fee_int, member_count, round_up_for_members=True
    )
    # 折抵是要退的錢（負值）→ 團員捨去（少折一點），團長因此折得多
    discount_per_member = _split_evenly_favoring_leader(
        charges.discount_int, member_count, round_up_for_members=False
    )

    results: list[SplitResult] = []
    non_leader_total = 0  # 累計非團長團員的應付金額，第 4 步要用

    for member in members:
        if member.is_leader:
            continue  # 團長最後才算，因為他的金額要用減法反推

        final = (
            member.meal_amount_int
            + delivery_per_member
            + service_per_member
            + discount_per_member
        )
        non_leader_total += final
        results.append(
            SplitResult(
                group_member_id=member.group_member_id,
                meal_amount_int=member.meal_amount_int,
                delivery_share_int=delivery_per_member,
                service_fee_share_int=service_per_member,
                discount_share_int=discount_per_member,
                remainder_adjustment_int=0,  # 只有團長會有尾差調整
                final_amount_int=final,
            )
        )

    # ---- 第 4 步：團長的金額 = 實付總額 − Σ（所有團員取整後金額）----
    # 用減法而不是各自計算，是為了讓不變式「結構上必然成立」，
    # 而不是「算完再祈禱它剛好對」
    leader_final = charges.total_amount_int - non_leader_total

    # ---- 第 5 步：團長與「平均值」的差額就是尾差，要記錄下來且顯示出來 ----
    # 平均值 = 團長如果照一般團員的方式算，應該要付多少
    leader_if_treated_as_member = (
        leader.meal_amount_int
        + delivery_per_member
        + service_per_member
        + discount_per_member
    )
    # 負值代表團長少付（多拿），正值代表團長多付
    remainder_adjustment = leader_final - leader_if_treated_as_member

    results.append(
        SplitResult(
            group_member_id=leader.group_member_id,
            meal_amount_int=leader.meal_amount_int,
            delivery_share_int=delivery_per_member,
            service_fee_share_int=service_per_member,
            discount_share_int=discount_per_member,
            remainder_adjustment_int=remainder_adjustment,
            final_amount_int=leader_final,
        )
    )

    # ---- 第 6 步：驗證不變式，不成立就拒絕 ----
    verify_invariant(results, charges.total_amount_int)

    # 輸出順序對齊輸入順序（團長上面是最後才 append 的，這裡排回去）
    order = {m.group_member_id: i for i, m in enumerate(members)}
    results.sort(key=lambda r: order[r.group_member_id])
    return results


def verify_invariant(results: list[SplitResult], total_amount_int: int) -> None:
    """驗證核心不變式：Σ 每位團員應付 ≡ 實付總額。

    這個函式是公開的，因為團長手動調整拆帳結果之後（UC-09 第 4 步）
    也必須重新驗證一次，不能只在自動計算時檢查。

    例外：
        SplitInvariantError: 總和對不上，附上差額方便除錯
    """
    actual = sum(r.final_amount_int for r in results)
    if actual != total_amount_int:
        raise SplitInvariantError(
            f"拆帳總和與實付總額不符：Σ 團員應付 = {actual}，"
            f"實付總額 = {total_amount_int}，差額 = {actual - total_amount_int}"
        )


def verify_amount_breakdown(result: SplitResult) -> None:
    """驗證單筆拆帳的四段金額加總等於應付金額（EB-4 金額可追溯性）。

    例外：
        SplitInvariantError: 四段加總對不上 final_amount_int
    """
    parts = (
        result.meal_amount_int
        + result.delivery_share_int
        + result.service_fee_share_int
        + result.discount_share_int
        + result.remainder_adjustment_int
    )
    if parts != result.final_amount_int:
        raise SplitInvariantError(
            f"團員 {result.group_member_id} 的金額組成對不上："
            f"各段相加 = {parts}，應付金額 = {result.final_amount_int}"
        )
