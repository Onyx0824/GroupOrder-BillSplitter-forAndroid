"""收款規則（UC-11、BR-11、BR-13）。純邏輯，不需要資料庫。"""

import pytest

from app.models.billing import PaymentStatus
from app.services import payment_service as ps


def test_transfer_code_is_six_digits() -> None:
    """只用數字：有些銀行 App 或 ATM 的備註欄只能輸入數字。"""
    for _ in range(50):
        code = ps.generate_transfer_code()
        assert len(code) == 6 and code.isascii() and code.isdigit()


def test_transfer_codes_vary() -> None:
    # 不是測「絕對不重複」（那靠資料庫的唯一約束），而是確認不是固定值
    assert len({ps.generate_transfer_code() for _ in range(50)}) > 40


def test_payment_account_is_trimmed_and_required() -> None:
    assert ps.validate_payment_account("  國泰 013-123456789 ") == "國泰 013-123456789"
    with pytest.raises(ValueError, match="請填收款資訊"):
        ps.validate_payment_account("   ")
    with pytest.raises(ValueError, match="最多"):
        ps.validate_payment_account("x" * (ps.MAX_PAYMENT_ACCOUNT_LENGTH + 1))


@pytest.mark.parametrize("raw", ["12345", " 12345 ", "１２３４５"])
def test_account_last5_accepts_five_digits(raw: str) -> None:
    """⚠️ 全形數字要轉成半形——中文輸入法全形模式會打出「１２３４５」，
    存成全形的話，團長拿去對銀行 App 上的 12345 就對不上。"""
    assert ps.validate_account_last5(raw) == "12345"


@pytest.mark.parametrize("raw", ["1234", "123456", "12a45", "", "12 45"])
def test_account_last5_rejects_others(raw: str) -> None:
    with pytest.raises(ValueError, match="最後 5 碼"):
        ps.validate_account_last5(raw)


def test_mark_and_unmark_transitions() -> None:
    ps.ensure_can_mark_paid(PaymentStatus.UNPAID)
    with pytest.raises(ValueError, match="已經標記"):
        ps.ensure_can_mark_paid(PaymentStatus.PAID)

    ps.ensure_can_unmark(PaymentStatus.PAID)
    with pytest.raises(ValueError, match="還沒標記"):
        ps.ensure_can_unmark(PaymentStatus.UNPAID)


def test_member_cannot_report_after_leader_confirmed() -> None:
    ps.ensure_can_report(PaymentStatus.UNPAID)
    with pytest.raises(ValueError, match="不用再回報"):
        ps.ensure_can_report(PaymentStatus.PAID)


def test_acted_on_means_paid_or_reported() -> None:
    """決定能不能重算拆帳：任何一方動作過就不行。"""
    assert ps.is_acted_on(PaymentStatus.UNPAID, None) is False
    assert ps.is_acted_on(PaymentStatus.UNPAID, "12345") is True
    assert ps.is_acted_on(PaymentStatus.PAID, None) is True


def test_summary() -> None:
    line = ps.PaymentLine
    s = ps.summarize(
        [
            line(91, PaymentStatus.PAID, reported=True),
            line(231, PaymentStatus.UNPAID, reported=True),
            line(50, PaymentStatus.UNPAID, reported=False),
        ]
    )
    assert (s.expected_int, s.collected_int, s.pending_int) == (372, 91, 281)
    assert (s.paid_count, s.unpaid_count) == (1, 2)
    # 回報過但團長還沒確認的——團長最該先處理的
    assert s.reported_unpaid_count == 1
