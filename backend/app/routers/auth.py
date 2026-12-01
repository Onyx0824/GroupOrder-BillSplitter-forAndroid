"""註冊、登入、登出、查目前身分（UC-01）。

⚠️ 這一層只做三件事：驗證輸入、呼叫 service、組回應（AGENTS.md 3.4）。
密碼怎麼雜湊、session 多久過期，那些規則在 `app/services/auth_service.py`，
不要搬到這裡——搬過來就沒辦法在不啟動 web server 的情況下測試。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select

from app.dependencies import (
    SESSION_COOKIE_NAME,
    DbSession,
    get_current_actor,
    require_user,
)
from app.models.core import User, UserSession
from app.schemas.auth import ActorRead, UserCreate, UserLogin, UserRead
from app.services import auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _issue_session(db: DbSession, response: Response, user: User) -> None:
    """建立 session 並寫進 cookie。註冊與登入都要做，所以抽出來。"""
    now = auth_service.utc_now()
    # ⚠️ cookie 放原值、資料庫存雜湊（ADR-0011）。兩者不能搞混：
    # 把雜湊放進 cookie 的話，查詢時會再雜湊一次而永遠對不上；
    # 把原值存進資料庫的話，資料庫外洩時攻擊者可以直接拿去冒名
    session_token = auth_service.generate_token()
    user_session = UserSession(
        id=auth_service.digest_token(session_token),
        user_id=user.id,
        expires_at=auth_service.session_expiry_from(now),
    )
    db.add(user_session)
    db.commit()

    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        # httponly：JavaScript 讀不到這個 cookie。被注入的惡意腳本
        # 因此偷不走登入狀態，這正是團長不用 localStorage 的原因（ADR-0007 2.3）
        httponly=True,
        # samesite="lax"：別的網站發出的請求不會自動帶上這個 cookie，
        # 擋掉 CSRF（誘導你點一個連結、以你的身分送出請求）
        samesite="lax",
        # secure=False：本機開發沒有 HTTPS，設 True 的話 cookie 根本不會被送出。
        # ⚠️ 部署到有 HTTPS 的環境時必須改成 True，否則 cookie 會在網路上裸奔。
        # 這件事要在部署的 ADR 裡處理，現在先明確標註而不是假裝不存在
        secure=False,
        max_age=auth_service.SESSION_LIFETIME_DAYS * 24 * 60 * 60,
    )


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def register(payload: UserCreate, response: Response, db: DbSession) -> User:
    """註冊並直接登入（UC-01）。

    註冊完自動發 session，使用者不必再手動登入一次——
    多一個步驟沒有任何安全上的好處，只是多一次操作。
    """
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        # 409 Conflict 而不是 400：資源狀態衝突，不是請求格式錯誤。
        # ⚠️ 這裡確實洩漏了「這個 email 已註冊」，是刻意的取捨——
        # 不講的話使用者會卡在「為什麼註冊失敗」而完全無法排除
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="這個 email 已經註冊過了"
        )

    user = User(
        email=payload.email,
        password_hash=auth_service.hash_password(payload.password),
    )
    db.add(user)
    db.commit()

    _issue_session(db, response, user)
    return user


@router.post("/login", response_model=UserRead)
def login(payload: UserLogin, response: Response, db: DbSession) -> User:
    """登入（UC-01）。"""
    user = db.scalar(select(User).where(User.email == payload.email))

    # ⚠️ 「帳號不存在」與「密碼錯誤」回同一個訊息，這是刻意的：
    # 分開講的話，登入表單就變成「查這個 email 有沒有註冊」的工具
    if user is None or not auth_service.verify_password(
        payload.password, user.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="email 或密碼錯誤"
        )

    # 登入是唯一手上同時有「明文密碼」與「舊雜湊」的時機，
    # 所以也是唯一能把過時參數的雜湊升級掉的時機
    if auth_service.needs_rehash(user.password_hash):
        user.password_hash = auth_service.hash_password(payload.password)
        db.commit()

    _issue_session(db, response, user)
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    db: DbSession,
    user: Annotated[User, Depends(require_user)],
) -> None:
    """登出：刪掉這個使用者的所有 session。

    刪「所有」而不只是這一個，是因為使用者按登出時的心智模型是
    「把我登出」，而不是「把這個瀏覽分頁登出」。密碼可能外洩時，
    登出一次就能把所有裝置踢掉——這正是用資料庫 session 而不是 JWT
    換來的能力（ADR-0007 3.2）。
    """
    sessions = db.scalars(
        select(UserSession).where(UserSession.user_id == user.id)
    ).all()
    for s in sessions:
        db.delete(s)
    db.commit()

    # 同時叫瀏覽器丟掉 cookie，否則它會一直送一個已經無效的值過來
    response.delete_cookie(key=SESSION_COOKIE_NAME, httponly=True, samesite="lax")


@router.get("/me", response_model=ActorRead)
def me(actor: Annotated[ActorRead, Depends(get_current_actor)]) -> ActorRead:
    """回答「我是誰」，團長與團員都能問（ADR-0007 3.1）。

    前端開頁面時呼叫這一支，就能決定要顯示團長介面還是團員介面，
    不必先猜自己是哪種身分。
    """
    return actor
