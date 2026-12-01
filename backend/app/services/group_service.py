"""建團與加入團的規則（BR-01、BR-02、UC-03、UC-05）。

跟 `auth_service` 一樣是純邏輯層：不碰資料庫、不碰 HTTP（AGENTS.md 3.4、NFR-03）。
資料庫寫入由 `app/routers/groups.py` 負責。

這一層看起來很薄，但薄得有意義——它把「什麼樣的團是合法的」這個判斷
從 HTTP 處理裡抽出來，讓它能被單獨測試，也能被別的呼叫端重複使用
（例如之後的「修改截止時間」功能，會用到同一條「不能設在過去」的規則）。
"""

from datetime import datetime

from app.models.core import RemainderStrategy, SplitMethod

#: v1 實際支援的分攤方法。`SplitMethod` 列舉裡有 PROPORTIONAL，
#: 但 `split_service` 只實作了 EQUAL——這裡明確擋住，
#: 比讓使用者建了團、等到拆帳才發現算不出來好得多
SUPPORTED_SPLIT_METHODS = frozenset({SplitMethod.EQUAL})

#: v1 實際支援的尾差規則（BR-07）
SUPPORTED_REMAINDER_STRATEGIES = frozenset({RemainderStrategy.LEADER_ABSORBS})


def validate_cutoff(cutoff_at: datetime, now: datetime) -> None:
    """截止時間不能設在過去（UC-03 例外流程）。

    為什麼要擋：截止時間一過，BR-03 規定該團所有訂單轉為鎖定、團長也無權解鎖。
    所以建一個截止時間在過去的團，等於建了一個**誰都不能點餐的團**，
    而且沒有任何辦法補救。這種輸入要在建立的當下就拒絕。
    """
    _require_aware(cutoff_at, "cutoff_at")
    _require_aware(now, "now")
    if cutoff_at <= now:
        raise ValueError("截止時間必須晚於現在")


def is_past_cutoff(
    cutoff_at: datetime, now: datetime, closed_at: datetime | None
) -> bool:
    """這個團是否已經結束收單（BR-03、BR-03a）。

    加入團（UC-05）與點餐（UC-06）之前都要問這個問題。
    集中成一個函式，是為了確保「截止」在系統各處的定義完全一致——
    如果一處寫 `>`、另一處寫 `>=`，就會出現「能加入但不能點餐」這種
    沒人想得到、但使用者一定會遇到的狀態。

    兩種結束方式，任一成立就算截止：

    1. **時間到**：`now >= cutoff_at`（FR-11，自動）
    2. **團長提前結束**：`closed_at` 有值（FR-11a，手動）

    參數：
        cutoff_at: **原訂**截止時間
        now: 現在時間
        closed_at: 團長提前結束的時間，沒提前就是 None

    ⚠️ `closed_at` **刻意不給預設值**。給了 `= None` 之後，忘記傳的呼叫端
    會安靜地沿用舊行為——也就是「提前截單對這條路徑無效」，而那正是
    BR-03 最怕的繞過，而且不會有任何錯誤訊息。沒有預設值的話，
    mypy 與 Python 都會當場擋下漏改的呼叫端（同 ADR-0009 的思路：
    **結構上漏不掉，才算真的解決**）。
    """
    _require_aware(cutoff_at, "cutoff_at")
    _require_aware(now, "now")
    if closed_at is not None:
        _require_aware(closed_at, "closed_at")
        return True  # 提前結束是單向的，一旦有值就永遠算截止（BR-03a）
    return now >= cutoff_at


def ensure_can_settle(
    is_past_cutoff: bool, unpaid_count: int, unpaid_total_int: int, force: bool
) -> None:
    """檢查現在能不能結案（UC-13；TBD-05 於 2026-09-29 決定）。

    規則：**團長隨時可以結案，但還有人沒付時要先確認**。
    只允許全部付清的話，只要一個人拖著不付，這個團就永遠關不掉；
    但也不能一按就結——團長要先看到「誰還沒付、共多少」，確定要自己吸收或放棄。

    例外：
        ValueError: 還沒結束收單
        UnpaidRemainError: 還有人沒付而且沒有確認（force=False）
    """
    if not is_past_cutoff:
        raise ValueError("還沒結束收單，不能結案")
    if unpaid_count > 0 and not force:
        raise UnpaidRemainError(
            f"還有 {unpaid_count} 人未付款（共 {unpaid_total_int} 元）。"
            "確定要結案的話，這些款項就不再追蹤"
        )


class UnpaidRemainError(Exception):
    """還有人沒付款、團長也還沒確認就要結案。

    跟一般的 ValueError 分開，是因為前端要用不同的方式處理：
    不是顯示錯誤，而是跳出「未付名單＋確定結案嗎」的確認框。
    """


def validate_split_rules(
    split_method: SplitMethod, remainder_strategy: RemainderStrategy
) -> None:
    """確認選的分攤規則是 v1 真的算得出來的（BR-06、BR-07）。

    ⚠️ 這裡擋的是「列舉值合法、但實作還沒跟上」的情況。
    Pydantic 只會檢查值在不在列舉裡，檢查不到「這個值有沒有被實作」——
    那是商業規則，屬於 service 層。
    """
    if split_method not in SUPPORTED_SPLIT_METHODS:
        raise ValueError(f"v1 尚未支援的分攤方法：{_label(split_method)}")
    if remainder_strategy not in SUPPORTED_REMAINDER_STRATEGIES:
        raise ValueError(f"v1 尚未支援的尾差規則：{_label(remainder_strategy)}")


def _label(value: object) -> str:
    """取出列舉值的文字表示，拿到不是列舉的東西也不會炸。

    ⚠️ 這個小工具是測試逼出來的：原本直接寫 `value.value`，
    餵進一個普通字串時會噴 `AttributeError` 而不是 `ValueError`——
    呼叫端 `except ValueError` 接不到，錯誤會變成 API 的 500。
    防呆函式自己因為防呆而爆炸，是最不該發生的事。
    """
    return str(getattr(value, "value", value))


def validate_display_name(display_name: str) -> str:
    """檢查並整理團員的顯示名稱（UC-05）。

    回傳去掉前後空白的版本——因為顯示名稱是團員唯一的識別依據
    （他們沒有帳號），「小明」與「小明 」看起來一模一樣，
    卻會在團長的收款清單上變成兩個人。
    """
    cleaned = display_name.strip()
    if not cleaned:
        raise ValueError("顯示名稱不能是空白")
    return cleaned


def _require_aware(value: datetime, name: str) -> None:
    """確保 datetime 帶時區。

    理由同 `auth_service._require_aware`：Postgres 容器跑 UTC、
    筆電是 UTC+8，naive datetime 會讓比較結果差 8 小時，
    直接破壞 BR-03 的截單判斷。
    """
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} 必須帶時區資訊（timezone-aware）")
