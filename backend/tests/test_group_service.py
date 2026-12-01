"""建團規則的純邏輯測試（BR-01、BR-03、UC-03、UC-05）。

這一層不需要資料庫，Docker 沒開也跑得動（NFR-03）。
"""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.models.core import RemainderStrategy, SplitMethod
from app.services import group_service as gs

NOW = datetime(2026, 9, 23, 12, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# 截止時間
# ---------------------------------------------------------------------------


def test_accepts_cutoff_in_the_future() -> None:
    gs.validate_cutoff(NOW + timedelta(hours=6), NOW)  # 不該丟例外


def test_rejects_cutoff_in_the_past() -> None:
    """截止時間設在過去，等於建了一個誰都不能點餐的團（BR-03）。"""
    with pytest.raises(ValueError, match="晚於現在"):
        gs.validate_cutoff(NOW - timedelta(minutes=1), NOW)


def test_rejects_cutoff_exactly_now() -> None:
    """邊界值：剛好等於現在也要拒絕。

    因為 `is_past_cutoff` 用的是 `>=`，設成「現在」的團在下一毫秒就截止了。
    """
    with pytest.raises(ValueError, match="晚於現在"):
        gs.validate_cutoff(NOW, NOW)


def test_is_past_cutoff_boundary() -> None:
    """截止判斷的邊界要跟 validate_cutoff 用同一套標準（都是 >=）。

    兩邊不一致的話會出現「建得起來但馬上不能用」這種矛盾狀態。
    """
    cutoff = NOW + timedelta(hours=1)

    assert gs.is_past_cutoff(cutoff, NOW, None) is False
    assert gs.is_past_cutoff(cutoff, cutoff - timedelta(seconds=1), None) is False
    assert gs.is_past_cutoff(cutoff, cutoff, None) is True  # 剛好到就算截止
    assert gs.is_past_cutoff(cutoff, cutoff + timedelta(seconds=1), None) is True


def test_same_instant_across_timezones_agrees() -> None:
    """UTC+8 的晚上 8 點跟 UTC 的中午 12 點是同一瞬間，判斷必須一致。

    這是 Postgres 容器（UTC）與筆電（UTC+8）之間的真實落差——
    算錯的話截單時間會差 8 小時，BR-03 直接失效。
    """
    taipei = timezone(timedelta(hours=8))
    cutoff = datetime(2026, 9, 23, 13, 0, tzinfo=UTC)

    in_utc = datetime(2026, 9, 23, 12, 0, tzinfo=UTC)
    in_taipei = datetime(2026, 9, 23, 20, 0, tzinfo=taipei)  # 同一瞬間

    assert gs.is_past_cutoff(cutoff, in_utc, None) == gs.is_past_cutoff(
        cutoff, in_taipei, None
    )


def test_rejects_naive_datetime() -> None:
    """不帶時區的時間要明確報錯，不能默默算出差 8 小時的答案。"""
    naive = datetime(2026, 9, 23, 12, 0)

    with pytest.raises(ValueError, match="時區"):
        gs.validate_cutoff(naive, NOW)
    with pytest.raises(ValueError, match="時區"):
        gs.validate_cutoff(NOW + timedelta(hours=1), naive)
    with pytest.raises(ValueError, match="時區"):
        gs.is_past_cutoff(naive, NOW, None)
    with pytest.raises(ValueError, match="時區"):
        gs.is_past_cutoff(NOW, naive, None)


# ---------------------------------------------------------------------------
# 分攤規則
# ---------------------------------------------------------------------------


def test_accepts_supported_split_rules() -> None:
    gs.validate_split_rules(SplitMethod.EQUAL, RemainderStrategy.LEADER_ABSORBS)


def test_rejects_unimplemented_split_method() -> None:
    """PROPORTIONAL 在列舉裡，但 split_service 沒實作——要在建團時就擋下。

    不擋的話，使用者會順利建完團、收完單，等到要拆帳才發現算不出來。
    那時候資料都已經進去了，補救成本高得多。
    """
    with pytest.raises(ValueError, match="尚未支援的分攤方法"):
        gs.validate_split_rules(
            SplitMethod.PROPORTIONAL, RemainderStrategy.LEADER_ABSORBS
        )


def test_rejects_unimplemented_remainder_strategy() -> None:
    """目前只有一個合法值，用假值觸發防呆分支。

    這個防呆的意義在未來：之後若有人新增第二種尾差規則卻忘了實作，
    這裡會擋下來，而不是默默用錯規則算錢。
    """
    with pytest.raises(ValueError, match="尚未支援的尾差規則"):
        gs.validate_split_rules(SplitMethod.EQUAL, "NOT_A_STRATEGY")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 顯示名稱
# ---------------------------------------------------------------------------


def test_display_name_is_trimmed() -> None:
    """前後空白要去掉——顯示名稱是團員唯一的識別依據（他們沒有帳號）。

    「小明」與「小明 」在畫面上看起來一模一樣，
    卻會在團長的收款清單上變成兩個人。
    """
    assert gs.validate_display_name("  小明  ") == "小明"


def test_rejects_blank_display_name() -> None:
    """只有空白的名稱等於沒填。"""
    with pytest.raises(ValueError, match="不能是空白"):
        gs.validate_display_name("   ")


# ---------------------------------------------------------------------------
# 提前結束收單（FR-11a、BR-03a）
# ---------------------------------------------------------------------------


def test_manual_close_overrides_the_scheduled_time() -> None:
    """團長提前結束之後，即使還沒到原訂時間也算截止（FR-11a）。"""
    cutoff = NOW + timedelta(hours=1)  # 還有一小時才到
    closed = NOW - timedelta(minutes=5)  # 但團長五分鐘前結束了

    assert gs.is_past_cutoff(cutoff, NOW, None) is False  # 沒提前 → 還能點
    assert gs.is_past_cutoff(cutoff, NOW, closed) is True  # 提前了 → 不能點


def test_manual_close_is_one_way() -> None:
    """⚠️ 一旦有 closed_at 就永遠算截止，不管時間怎麼走（BR-03a）。

    這條是「團長不能反悔」的程式層保證。如果哪天有人加了「解除截單」的端點，
    只要它是把 closed_at 設回 None，這個測試不會擋住——但把規則寫在這裡，
    至少讓那個人知道自己在推翻什麼。
    """
    cutoff = NOW + timedelta(days=1)
    closed = NOW

    # 往前往後看都一樣是截止
    assert gs.is_past_cutoff(cutoff, NOW - timedelta(hours=5), closed) is True
    assert gs.is_past_cutoff(cutoff, NOW + timedelta(hours=5), closed) is True


def test_close_does_not_need_to_beat_the_deadline() -> None:
    """原訂時間已經過了，closed_at 是不是 None 都一樣截止。

    這確認兩個條件是 OR 不是 AND——寫成 AND 的話，沒提前截單的團
    就永遠不會截止，BR-03 整條失效。
    """
    cutoff = NOW - timedelta(hours=1)  # 一小時前就該截止了

    assert gs.is_past_cutoff(cutoff, NOW, None) is True


def test_closed_at_must_be_timezone_aware() -> None:
    """naive datetime 要被擋下，理由同 cutoff_at 與 now。

    少了時區資訊的時間沒有明確意義——`2026-09-27 12:00` 是台北的中午
    還是 UTC 的中午？比較兩個 naive 時間會安靜地得到錯的答案。
    """
    naive = datetime(2026, 9, 27, 12, 0)  # 這裡就是要測沒時區的情況

    with pytest.raises(ValueError):
        gs.is_past_cutoff(NOW + timedelta(hours=1), NOW, naive)
