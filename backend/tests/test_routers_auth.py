"""註冊／登入／登出／查身分的 API 測試（UC-01）。

這一層測的是**只存在於 HTTP 層的東西**：狀態碼、cookie 屬性、
回應裡有沒有不該出現的欄位。密碼雜湊本身的性質在
`tests/test_auth_service.py` 測過了，這裡不重複。
"""

from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.dependencies import MEMBER_TOKEN_HEADER, SESSION_COOKIE_NAME
from app.models.core import GroupMember, RoleEnum, User, UserSession
from app.services import auth_service
from tests.factories import make_group

VALID_PASSWORD = "a-good-password"


def _register(client: TestClient, email: str = "leader@example.com") -> dict[str, Any]:
    """註冊一個帳號，回傳 API 的回應內容。"""
    response = client.post(
        "/api/auth/register", json={"email": email, "password": VALID_PASSWORD}
    )
    assert response.status_code == 201, response.text
    return response.json()


# ---------------------------------------------------------------------------
# 註冊
# ---------------------------------------------------------------------------


def test_register_creates_user_and_logs_in(client: TestClient) -> None:
    """註冊成功後直接就是登入狀態，不必再手動登入一次。"""
    response = client.post(
        "/api/auth/register",
        json={"email": "leader@example.com", "password": VALID_PASSWORD},
    )

    assert response.status_code == 201
    assert response.json()["email"] == "leader@example.com"
    # cookie 有發出來，代表已經是登入狀態
    assert SESSION_COOKIE_NAME in response.cookies


def test_register_response_never_leaks_password_hash(client: TestClient) -> None:
    """回應裡絕對不能出現密碼雜湊。

    這是分開 model 與 schema 最直接的理由——如果直接回傳 SQLAlchemy 物件，
    `password_hash` 就會跟著出去。
    """
    body = _register(client)

    assert "password_hash" not in body
    assert "password" not in body


def test_session_cookie_is_httponly(client: TestClient) -> None:
    """session cookie 必須是 httpOnly，否則 JavaScript 讀得到就失去意義。

    ⚠️ 這條規則只存在於 HTTP 回應的標頭裡，直接呼叫 Python 函式驗證不到——
    這就是 API 層需要獨立測試的原因（ADR-0007 2.3）。
    """
    response = client.post(
        "/api/auth/register",
        json={"email": "leader@example.com", "password": VALID_PASSWORD},
    )

    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie


def test_register_rejects_duplicate_email(client: TestClient) -> None:
    """同一個 email 不能註冊兩次，回 409 Conflict。"""
    _register(client)

    response = client.post(
        "/api/auth/register",
        json={"email": "leader@example.com", "password": "another-password"},
    )
    assert response.status_code == 409


def test_register_rejects_short_password(client: TestClient) -> None:
    """密碼太短要在進到 service 之前就被 Pydantic 擋下來（422）。"""
    response = client.post(
        "/api/auth/register", json={"email": "leader@example.com", "password": "short"}
    )
    assert response.status_code == 422


def test_register_rejects_malformed_email(client: TestClient) -> None:
    """email 格式錯誤要被擋下來，不能寫進資料庫變成髒資料。"""
    response = client.post(
        "/api/auth/register", json={"email": "not-an-email", "password": VALID_PASSWORD}
    )
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# 登入
# ---------------------------------------------------------------------------


def test_login_with_correct_password(client: TestClient) -> None:
    _register(client)
    client.cookies.clear()  # 先清掉註冊時拿到的 cookie，確保真的是登入拿到的

    response = client.post(
        "/api/auth/login",
        json={"email": "leader@example.com", "password": VALID_PASSWORD},
    )

    assert response.status_code == 200
    assert SESSION_COOKIE_NAME in response.cookies


def test_wrong_password_and_unknown_email_give_identical_errors(
    client: TestClient,
) -> None:
    """密碼錯與帳號不存在必須回一模一樣的訊息。

    訊息不同的話，登入表單就變成「查這個 email 有沒有註冊」的查詢工具——
    攻擊者能藉此蒐集有效帳號清單。
    """
    _register(client)

    wrong_password = client.post(
        "/api/auth/login",
        json={"email": "leader@example.com", "password": "definitely-wrong"},
    )
    unknown_email = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": VALID_PASSWORD},
    )

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


# ---------------------------------------------------------------------------
# /me：身分判定
# ---------------------------------------------------------------------------


def test_me_returns_user_when_logged_in(client: TestClient) -> None:
    _register(client)

    response = client.get("/api/auth/me")

    assert response.status_code == 200
    assert response.json()["kind"] == "USER"
    assert response.json()["display"] == "leader@example.com"


def test_me_rejects_anonymous_request(client: TestClient) -> None:
    """沒有任何憑證就該 401，不能默默回一個空的身分。"""
    assert client.get("/api/auth/me").status_code == 401


def test_me_rejects_forged_session_cookie(client: TestClient) -> None:
    """隨便捏一個 session id 不能通過——資料庫裡查不到就是無效。"""
    client.cookies.set(SESSION_COOKIE_NAME, "i-made-this-up")
    assert client.get("/api/auth/me").status_code == 401


def test_me_identifies_member_by_token(client: TestClient, db_session: Session) -> None:
    """沒有帳號的團員，靠 X-Member-Token 也要能被認出來（FR-07、NFR-01）。"""
    group = make_group(db_session)
    token = auth_service.generate_token()
    member = GroupMember(
        group_id=group.id,
        user_id=None,  # 團員不綁帳號
        member_token_hash=auth_service.digest_token(token),
        role=RoleEnum.MEMBER,
        display_name="小明",
    )
    db_session.add(member)
    db_session.flush()

    response = client.get("/api/auth/me", headers={MEMBER_TOKEN_HEADER: token})

    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "MEMBER"
    assert body["display"] == "小明"
    assert body["group_id"] == group.id
    assert body["role"] == "MEMBER"


def test_me_rejects_forged_member_token(
    client: TestClient, db_session: Session
) -> None:
    """亂編的團員 token 不能通過。"""
    group = make_group(db_session)
    db_session.add(
        GroupMember(
            group_id=group.id,
            member_token_hash=auth_service.digest_token(auth_service.generate_token()),
            role=RoleEnum.MEMBER,
            display_name="小明",
        )
    )
    db_session.flush()

    response = client.get(
        "/api/auth/me", headers={MEMBER_TOKEN_HEADER: "not-the-real-token"}
    )
    assert response.status_code == 401


def test_user_identity_wins_over_member_token(
    client: TestClient, db_session: Session
) -> None:
    """同時有帳號 cookie 與團員 token 時，以帳號為準（ADR-0007 3.1）。

    這是真實會發生的情況：我是 A 團的團長（有登入），
    同時用連結加入了 B 團當團員。帳號是比較強的憑證——它經過密碼驗證，
    團員 token 只要拿到連結就有。
    """
    _register(client)
    group = make_group(db_session)
    token = auth_service.generate_token()
    db_session.add(
        GroupMember(
            group_id=group.id,
            member_token_hash=auth_service.digest_token(token),
            role=RoleEnum.MEMBER,
            display_name="我的團員身分",
        )
    )
    db_session.flush()

    response = client.get("/api/auth/me", headers={MEMBER_TOKEN_HEADER: token})

    assert response.json()["kind"] == "USER"


# ---------------------------------------------------------------------------
# 登出
# ---------------------------------------------------------------------------


def test_logout_invalidates_the_session(client: TestClient) -> None:
    """登出後原本的 cookie 就失效了，不能再通過 /me。

    這正是用資料庫 session 換來的能力——JWT 做不到這件事（ADR-0007 3.2）。
    """
    _register(client)
    session_value = client.cookies[SESSION_COOKIE_NAME]

    assert client.post("/api/auth/logout").status_code == 204

    # 把舊的 cookie 值硬塞回去，模擬「有人偷走了登出前的 cookie」
    client.cookies.set(SESSION_COOKIE_NAME, session_value)
    assert client.get("/api/auth/me").status_code == 401


def test_logout_requires_login(client: TestClient) -> None:
    """沒登入就登出要 401，而不是默默成功。"""
    assert client.post("/api/auth/logout").status_code == 401


# ---------------------------------------------------------------------------
# 兩條平常跑不到、但出事時很重要的分支
# ---------------------------------------------------------------------------


def test_expired_session_is_rejected_and_cleaned_up(
    client: TestClient, db_session: Session
) -> None:
    """過期的 session 要被拒絕，而且那一列會當場被刪掉（惰性清理）。

    ADR-0007 第 5 節決定不做排程清理——多一個背景排程要管，
    而過期資料的唯一成本是佔一點空間。代價是這個刪除動作藏在查詢路徑裡，
    所以特別需要測試證明它真的有執行。
    """
    _register(client)
    # 資料庫裡的主鍵是 cookie 值的雜湊，不是原值（ADR-0011）
    session_id = auth_service.digest_token(client.cookies[SESSION_COOKIE_NAME])

    # 把到期時間改成昨天，模擬「這個 session 放了 8 天」
    user_session = db_session.get(UserSession, session_id)
    assert user_session is not None
    user_session.expires_at = auth_service.utc_now() - timedelta(days=1)
    db_session.flush()

    assert client.get("/api/auth/me").status_code == 401
    # 不只是被拒絕，那一列應該已經不在資料庫裡了
    assert db_session.get(UserSession, session_id) is None


def test_login_upgrades_outdated_password_hash(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """雜湊參數過時的話，登入成功時要順便重算一次。

    Argon2 的建議參數會隨硬體進步調高。登入是唯一同時握有「明文密碼」與
    「舊雜湊」的時機，錯過就只能等使用者自己改密碼。

    現行參數當然不會過時，所以用 monkeypatch 假裝 needs_rehash 回 True——
    這是測「平常永遠不會發生、但發生時必須正確」的分支的標準做法。
    """
    body = _register(client)
    original_hash = db_session.get(User, body["id"]).password_hash  # type: ignore[union-attr]
    client.cookies.clear()

    monkeypatch.setattr(auth_service, "needs_rehash", lambda _hash: True)
    response = client.post(
        "/api/auth/login",
        json={"email": "leader@example.com", "password": VALID_PASSWORD},
    )

    assert response.status_code == 200
    updated = db_session.get(User, body["id"])
    assert updated is not None
    assert updated.password_hash != original_hash  # 真的重算了
    # 重算後仍然驗得過原本的密碼——不能把使用者鎖在門外
    assert auth_service.verify_password(VALID_PASSWORD, updated.password_hash)


# ---------------------------------------------------------------------------
# ADR-0011：token 改用 SHA-256，資料庫不存原值
# ---------------------------------------------------------------------------


def test_session_is_stored_as_a_hash_not_the_cookie_value(
    client: TestClient, db_session: Session
) -> None:
    """⚠️ 資料庫裡的 session 主鍵是 cookie 的雜湊，不是 cookie 本身。

    改版前存的是原值：資料庫外洩時，攻擊者可以直接把它塞進 cookie 冒名登入——
    而團長的權限比團員大，當時團員 token 反而有雜湊保護。
    """
    _register(client)
    cookie_value = client.cookies[SESSION_COOKIE_NAME]

    assert db_session.get(UserSession, cookie_value) is None  # 原值查不到
    assert db_session.get(UserSession, auth_service.digest_token(cookie_value))


def test_legacy_member_token_still_works_and_is_upgraded(
    client: TestClient, db_session: Session
) -> None:
    """⚠️ 改版前發出去的團員 token（Argon2 格式）還能用，而且用過一次就升級。

    不能讓它們一夕失效：那些團員會「進不了自己的團、又因為名字重複
    而加不回去」。升級之後，這個團員下一次請求就走一次查詢的快速路徑。
    """
    group = make_group(db_session)
    token = auth_service.generate_token()
    member = GroupMember(
        group_id=group.id,
        # 模擬改版前存進去的舊格式
        member_token_hash=auth_service._hasher.hash(token),
        role=RoleEnum.MEMBER,
        display_name="舊團員",
    )
    db_session.add(member)
    db_session.flush()
    assert auth_service.is_legacy_token_hash(member.member_token_hash or "")

    response = client.get("/api/auth/me", headers={MEMBER_TOKEN_HEADER: token})

    assert response.status_code == 200
    assert response.json()["display"] == "舊團員"
    db_session.refresh(member)
    assert member.member_token_hash == auth_service.digest_token(token)  # 已升級

    # 升級後再來一次，走的是新格式的快速路徑，一樣認得
    again = client.get("/api/auth/me", headers={MEMBER_TOKEN_HEADER: token})
    assert again.json()["display"] == "舊團員"


def test_forged_token_is_rejected_even_with_legacy_rows_present(
    client: TestClient, db_session: Session
) -> None:
    """過渡期間，亂編的 token 走完兩條路徑都查不到，一樣要被拒絕。

    這條防的是「過渡路徑寫錯、變成誰都放行」——例如 for 迴圈裡
    忘了判斷比對結果就 return。那種錯誤平常測不到，因為正常 token 都會通過。
    """
    group = make_group(db_session)
    db_session.add(
        GroupMember(
            group_id=group.id,
            member_token_hash=auth_service._hasher.hash(auth_service.generate_token()),
            role=RoleEnum.MEMBER,
            display_name="舊團員",
        )
    )
    db_session.flush()

    response = client.get(
        "/api/auth/me", headers={MEMBER_TOKEN_HEADER: auth_service.generate_token()}
    )

    assert response.status_code == 401
