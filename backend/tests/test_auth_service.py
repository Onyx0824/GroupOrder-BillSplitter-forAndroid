"""認證邏輯的測試。

重點不在「函式會不會回傳東西」，而在驗證 ADR-0007 的每一個安全決策
真的成立：雜湊不可逆、token 不可預測、時區不會算錯。
"""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services import auth_service as auth

# ---------------------------------------------------------------------------
# 密碼雜湊
# ---------------------------------------------------------------------------


def test_hash_is_not_the_plaintext() -> None:
    """最基本但最重要的一條：資料庫裡不能出現明文密碼。"""
    password = "correct-horse-battery"
    hashed = auth.hash_password(password)

    assert password not in hashed
    assert hashed.startswith("$argon2")  # 確認真的用了 Argon2，不是別的東西


def test_same_password_hashes_differently_every_time() -> None:
    """同一個密碼雜湊兩次結果必須不同（salt 生效）。

    如果兩次相同，代表沒有 salt——攻擊者就能用預先算好的彩虹表
    一次破解所有用同樣密碼的帳號。
    """
    a = auth.hash_password("same-password-here")
    b = auth.hash_password("same-password-here")

    assert a != b
    # 但兩個雜湊都要驗得過原密碼
    assert auth.verify_password("same-password-here", a)
    assert auth.verify_password("same-password-here", b)


def test_wrong_password_fails_verification() -> None:
    hashed = auth.hash_password("the-real-password")

    assert auth.verify_password("the-real-password", hashed) is True
    assert auth.verify_password("the-wrong-password", hashed) is False


def test_verify_rejects_garbage_hash_instead_of_crashing() -> None:
    """雜湊欄位壞掉時要回 False，不能讓例外冒到 API 層變成 500。

    這種情況真的會發生：手動改過資料庫、migration 途中留下空字串。
    """
    assert auth.verify_password("anything", "not-a-valid-hash") is False
    assert auth.verify_password("anything", "") is False


def test_rejects_password_shorter_than_minimum() -> None:
    too_short = "a" * (auth.MIN_PASSWORD_LENGTH - 1)
    with pytest.raises(ValueError, match="至少需要"):
        auth.hash_password(too_short)


def test_accepts_password_at_exactly_minimum_length() -> None:
    """邊界值：剛好等於最短長度要通過，不能差一個字元就擋掉。"""
    exactly_min = "a" * auth.MIN_PASSWORD_LENGTH
    assert auth.hash_password(exactly_min)


def test_needs_rehash_is_false_for_fresh_hash() -> None:
    """剛算出來的雜湊用的就是現行參數，不需要重算。"""
    assert auth.needs_rehash(auth.hash_password("fresh-password")) is False


def test_needs_rehash_is_true_for_broken_hash() -> None:
    assert auth.needs_rehash("not-a-valid-hash") is True


@settings(max_examples=10, deadline=None)
@given(password=st.text(min_size=auth.MIN_PASSWORD_LENGTH, max_size=100))
def test_any_valid_password_can_be_verified_back(password: str) -> None:
    """不管密碼裡有什麼字元（中文、emoji、空白），雜湊後都要驗得回來。

    這條在防止「只測了英數字」——真實使用者會打中文密碼。

    ⚠️ 這裡刻意把 hypothesis 的預設值調小：
    - `max_examples=10`（預設 100）——Argon2 每次雜湊要燒掉 64 MB 記憶體、
      約 0.3 秒，跑 100 次就是 60 秒以上，會讓每次 CI 都變慢
    - `deadline=None`——hypothesis 預設要求每個案例 200 毫秒內跑完，
      而 Argon2「慢」正是它的安全性來源，這個檢查在這裡沒有意義

    10 個隨機案例仍足以涵蓋中文、emoji、控制字元等類別。
    """
    hashed = auth.hash_password(password)
    assert auth.verify_password(password, hashed) is True


# ---------------------------------------------------------------------------
# Token
# ---------------------------------------------------------------------------


def test_tokens_are_unique() -> None:
    """連續產生的 token 不能重複——重複代表亂數源有問題。"""
    tokens = {auth.generate_token() for _ in range(200)}
    assert len(tokens) == 200


def test_token_is_long_enough_to_resist_guessing() -> None:
    """32 bytes 用 URL-safe base64 編碼後至少 40 個字元。"""
    assert len(auth.generate_token()) >= 40


def test_token_is_url_safe() -> None:
    """token 會出現在 HTTP header 與網址裡，不能有需要跳脫的字元。"""
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
    assert set(auth.generate_token()) <= allowed


def test_invite_token_fits_the_database_column() -> None:
    """邀請碼欄位是 String(32)，超過就會在寫入時爆炸。"""
    for _ in range(50):
        assert len(auth.generate_invite_token()) <= 32


# ---------------------------------------------------------------------------
# Token 雜湊（ADR-0011：隨機 token 用 SHA-256，不用 Argon2）
# ---------------------------------------------------------------------------


def test_token_digest_is_deterministic() -> None:
    """⚠️ 同一個 token 永遠得到同一個雜湊——這是能「直接查詢」的前提。

    Argon2 每次加不同的鹽，同一個 token 每次算出來都不一樣，
    所以只能把所有人撈出來逐一比對（12 人時最壞 795 ms）。
    這條測試守的就是改版的核心：可以拿雜湊去資料庫查一次。
    """
    token = auth.generate_token()

    assert auth.digest_token(token) == auth.digest_token(token)


def test_token_digest_does_not_leak_the_token() -> None:
    """資料庫裡不能有原值——外洩時攻擊者拿到的雜湊不能直接拿去冒名。"""
    token = auth.generate_token()
    digest = auth.digest_token(token)

    assert token not in digest
    assert auth.digest_token(auth.generate_token()) != digest


def test_token_digest_fits_the_session_primary_key() -> None:
    """user_session.id 是 String(64)，SHA-256 十六進位剛好 64 字元。

    ⚠️ 而且必須是**小寫**十六進位：migration 用 Postgres 的
    `encode(sha256(...), 'hex')` 換算既有 session，那個函式輸出小寫。
    這邊改成大寫的話，所有已登入的團長都會被登出
    """
    digest = auth.digest_token(auth.generate_token())

    assert len(digest) == 64
    assert digest == digest.lower()
    assert all(c in "0123456789abcdef" for c in digest)


def test_legacy_argon2_hash_is_recognized_and_verified() -> None:
    """改版前發出的團員 token（Argon2 格式）還要認得（過渡期）。

    不認得的話，那些團員會「進不了自己的團、又因為名字重複而加不回去」。
    """
    token = auth.generate_token()
    legacy_hash = auth._hasher.hash(token)  # 模擬改版前存進去的值

    assert auth.is_legacy_token_hash(legacy_hash) is True
    assert auth.is_legacy_token_hash(auth.digest_token(token)) is False
    assert auth.verify_legacy_token(token, legacy_hash) is True
    assert auth.verify_legacy_token(auth.generate_token(), legacy_hash) is False


# ---------------------------------------------------------------------------
# Session 到期：時區是這裡最容易出錯的地方
# ---------------------------------------------------------------------------


def test_session_expires_after_configured_days() -> None:
    now = datetime(2026, 9, 22, 10, 0, tzinfo=UTC)
    expiry = auth.session_expiry_from(now)

    assert expiry == now + timedelta(days=auth.SESSION_LIFETIME_DAYS)


def test_session_is_valid_before_expiry_and_invalid_after() -> None:
    now = datetime(2026, 9, 22, 10, 0, tzinfo=UTC)
    expiry = auth.session_expiry_from(now)

    assert auth.is_session_expired(expiry, now) is False
    assert auth.is_session_expired(expiry, expiry - timedelta(seconds=1)) is False
    # 剛好到期的瞬間就算過期（用 >=，不是 >）
    assert auth.is_session_expired(expiry, expiry) is True
    assert auth.is_session_expired(expiry, expiry + timedelta(seconds=1)) is True


def test_same_instant_in_different_timezones_gives_same_answer() -> None:
    """UTC+8 的下午 6 點跟 UTC 的上午 10 點是同一個瞬間，判斷結果必須一致。

    這正是 Postgres 容器（UTC）與筆電（UTC+8）之間的實際落差——
    如果這裡算錯，截單時間會差 8 小時，BR-03 直接失效。
    """
    taipei = timezone(timedelta(hours=8))
    expiry = datetime(2026, 9, 29, 10, 0, tzinfo=UTC)

    in_utc = datetime(2026, 9, 29, 9, 0, tzinfo=UTC)
    in_taipei = datetime(2026, 9, 29, 17, 0, tzinfo=taipei)  # 同一瞬間

    assert auth.is_session_expired(expiry, in_utc) == auth.is_session_expired(
        expiry, in_taipei
    )


def test_rejects_naive_datetime() -> None:
    """不帶時區的 datetime 要明確報錯，不能默默算出差 8 小時的答案。"""
    # 行尾那個抑制指令是刻意的：ruff 的 DTZ001 規則專門擋「忘了加時區」的寫法，
    # 但這個測試存在的目的就是要餵一個沒有時區的值，確認程式會擋下來
    naive = datetime(2026, 9, 22, 10, 0)
    aware = datetime(2026, 9, 22, 10, 0, tzinfo=UTC)

    with pytest.raises(ValueError, match="時區"):
        auth.session_expiry_from(naive)
    with pytest.raises(ValueError, match="時區"):
        auth.is_session_expired(naive, aware)
    with pytest.raises(ValueError, match="時區"):
        auth.is_session_expired(aware, naive)


def test_utc_now_is_timezone_aware() -> None:
    """utc_now() 的產物必須能直接餵給上面那些函式，不會被時區檢查擋下來。"""
    now = auth.utc_now()
    assert now.tzinfo is not None
    assert auth.is_session_expired(auth.session_expiry_from(now), now) is False
