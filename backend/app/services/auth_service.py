"""認證相關的純邏輯：密碼雜湊、隨機 token 產生、session 到期判斷。

設計依據見 `docs/adr/0007-authentication-mechanism.md`；
**token 的雜湊方式由 `docs/adr/0011-hash-tokens-with-sha256.md` 修正**（2026-09-27）。

這一層刻意**不碰資料庫、不碰 HTTP**（AGENTS.md 3.4）——
所有函式都是「給定輸入、算出輸出」，可以直接單元測試，
不必啟動 web server 也不必開 Postgres 容器。
資料庫查詢與 cookie 設定由 `app/routers/auth.py` 負責。
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

# ---------------------------------------------------------------------------
# 設定值。這些是「設定」不是「魔術數字」，集中在這裡才改得動（AGENTS.md 第 5 節）
# ---------------------------------------------------------------------------

#: 密碼最短長度。ADR-0007 第 5 節列為待確認事項，暫定 8 碼
MIN_PASSWORD_LENGTH = 8

#: 團長 session 存活天數，對應 NFR-07
SESSION_LIFETIME_DAYS = 7

#: 隨機 token 的位元組數。32 bytes = 256 bits，
#: 用 URL-safe base64 編碼後約 43 個字元，暴力猜中的機率可以忽略
TOKEN_BYTES = 32

#: Argon2 雜湊器。用預設參數（約 64 MB 記憶體、50 毫秒），
#: 刻意慢，讓攻擊者就算拿到整個資料庫也無法暴力破解。
#:
#: ⚠️ **只用在密碼**（以及過渡期間驗證舊格式的團員 token）。
#: 系統產生的隨機 token 不需要慢雜湊，理由見 `digest_token` 與 ADR-0011
_hasher = PasswordHasher()

#: Argon2 雜湊字串的開頭。用來辨認「這是改版前存的舊格式 token 雜湊」
_ARGON2_PREFIX = "$argon2"


class AuthError(Exception):
    """認證失敗。

    刻意不細分「帳號不存在」與「密碼錯誤」——對外訊息要一致，
    否則攻擊者可以拿登入表單當作「這個 email 有沒有註冊」的查詢工具。
    """


# ---------------------------------------------------------------------------
# 密碼
# ---------------------------------------------------------------------------


def validate_password_strength(password: str) -> None:
    """檢查密碼是否符合規則，不符合就丟 ValueError。

    只檢查長度，不強制大小寫／符號混合——那類規則實證上會讓人改用
    `Password1!` 這種可預測的寫法，安全性反而下降。
    """
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"密碼至少需要 {MIN_PASSWORD_LENGTH} 個字元")


def hash_password(password: str) -> str:
    """把明文密碼變成可以存進資料庫的雜湊字串。

    回傳值包含演算法、參數與 salt（例如 `$argon2id$v=19$m=65536,...`），
    所以驗證時不需要另外存 salt——它已經在字串裡了。
    """
    validate_password_strength(password)
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """驗證明文密碼跟資料庫裡的雜湊是否相符。

    回傳布林值而不是丟例外，讓呼叫端自己決定怎麼處理失敗
    （例如記錄失敗次數）。雜湊字串本身壞掉（被手動改過、欄位是空字串）
    也一律視為驗證失敗，不讓例外冒到 API 層變成 500。
    """
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """判斷這筆雜湊是不是用過時的參數算的。

    Argon2 的建議參數會隨硬體進步調整。使用者下次成功登入時，
    我們手上剛好有明文密碼，是唯一能重算雜湊的時機——
    錯過就只能等他改密碼。
    """
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        # 壞掉的雜湊當然需要重算，但實際上 verify_password 會先擋下來
        return True


# ---------------------------------------------------------------------------
# Token：團員 token、session id、邀請碼共用同一套產生方式
# ---------------------------------------------------------------------------


def generate_token() -> str:
    """產生一組密碼學安全的隨機字串。

    ⚠️ 一定要用 `secrets` 而不是 `random`——`random` 是為了「看起來隨機」
    設計的，種子被猜到就能預測後續所有輸出；`secrets` 取的是作業系統的
    密碼學亂數源。這個差別在猜中別人的 session id 時就是全部。
    """
    return secrets.token_urlsafe(TOKEN_BYTES)


def generate_invite_token() -> str:
    """產生團的邀請碼。

    長度壓在 32 字元以內，因為 `group_.invite_token` 欄位是 `String(32)`，
    而且它會出現在 QR Code 裡——越短越容易掃。
    24 bytes 編碼後正好 32 字元。
    """
    return secrets.token_urlsafe(24)


def digest_token(token: str) -> str:
    """把系統產生的隨機 token 變成可以存進資料庫、也可以拿來**直接查詢**的雜湊。

    團員 token 與團長的 session id 都用這個（ADR-0011，2026-09-27）。
    回傳 64 個十六進位字元（SHA-256）。

    ## 為什麼不用跟密碼一樣的 Argon2

    慢雜湊是為了保護**猜得到的東西**。密碼是人取的，可能只是 `abc12345`——
    攻擊者拿到資料庫後可以一個一個試，所以要讓每試一次都很貴。

    但 token 是 `generate_token()` 用 32 bytes 密碼學亂數產生的，有 256 bits
    的隨機性。就算雜湊快到一秒算一兆次，把全世界的電腦加起來猜到宇宙毀滅
    也猜不中。**對它用慢雜湊沒有任何安全效益，只有成本**：

    - Argon2 每次加了不同的鹽（salt），同一個 token 每次算出來都不一樣，
      所以**沒辦法拿雜湊去資料庫查**，只能把所有人撈出來逐一比對
    - 一次比對約 110 ms。12 個團員時認一次身分最壞要 795 ms（實測），
      而且會隨著資料累積一直變慢

    SHA-256 沒有鹽、算得很快，同一個 token 永遠得到同一個結果，
    所以可以建索引、一次查到。資料庫外洩時攻擊者拿到的仍然是算不回去的雜湊——
    這一點跟 Argon2 一樣，也是當初存雜湊而不存明文的唯一目的（ADR-0007 3.3）。

    ⚠️ **這個函式絕對不能拿去雜湊密碼**。密碼要用 `hash_password`。
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_legacy_token_hash(token_hash: str) -> bool:
    """這筆團員 token 雜湊是不是改版前用 Argon2 存的舊格式（ADR-0011 過渡期）。"""
    return token_hash.startswith(_ARGON2_PREFIX)


def verify_legacy_token(token: str, token_hash: str) -> bool:
    """驗證舊格式（Argon2）的團員 token。

    ⚠️ **只在過渡期使用**。舊的團員 token 已經發出去、存在團員瀏覽器的
    localStorage 裡了，不能讓它們一夕失效——那些團員會變成「進不了自己的團、
    又因為名字重複而加不回去」。所以舊格式還認得，但驗證成功的那一刻
    就會被升級成新格式（見 `dependencies.get_current_member`）。
    """
    return verify_password(token, token_hash)


# ---------------------------------------------------------------------------
# Session 到期
# ---------------------------------------------------------------------------


def session_expiry_from(now: datetime) -> datetime:
    """算出 session 的到期時刻。

    `now` 由呼叫端傳入而不是在函式裡呼叫 `datetime.now()`——
    這樣測試才能指定任意時間點，不必真的等 7 天。
    """
    _require_aware(now, "now")
    return now + timedelta(days=SESSION_LIFETIME_DAYS)


def is_session_expired(expires_at: datetime, now: datetime) -> bool:
    """判斷 session 是否已過期。

    兩個參數都必須帶時區。naive datetime（不帶時區）在這裡特別危險：
    Postgres 容器跑 UTC、筆電是 UTC+8，混用會讓比較結果差 8 小時——
    可能讓已過期的 session 繼續有效，或把剛登入的人踢出去。
    """
    _require_aware(expires_at, "expires_at")
    _require_aware(now, "now")
    return now >= expires_at


def _require_aware(value: datetime, name: str) -> None:
    """確保 datetime 帶有時區資訊，否則明確報錯。

    寧可在這裡炸掉，也不要讓一個差 8 小時的比較默默算出錯誤答案。
    """
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} 必須帶時區資訊（timezone-aware）")


def utc_now() -> datetime:
    """目前時刻，帶 UTC 時區。

    包成函式是為了讓測試能整包換掉，也避免有人手滑寫成
    `datetime.now()`（不帶時區）或 `datetime.utcnow()`（Python 3.12 已棄用）。
    """
    return datetime.now(UTC)
