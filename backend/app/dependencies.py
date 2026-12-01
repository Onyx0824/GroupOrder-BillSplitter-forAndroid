"""FastAPI 的依賴注入：每一支端點用來問「現在是誰在操作」的共同入口。

對應 `docs/adr/0007-authentication-mechanism.md` 與架構設計 3.1。

**為什麼要集中在這裡**：權限檢查只要有一處漏掉，整個系統的防線就等於不存在。
如果每個 router 各自寫一段「從 cookie 撈 session、查資料庫、判斷過期」，
五個人會寫出五個版本，而漏掉「檢查過期」的那一個不會有任何測試發現——
它平常看起來完全正常。

用法：

    @router.post("/groups")
    def create_group(leader: User = Depends(require_user)) -> GroupRead:
        # 能走到這一行，就代表已登入。不必自己檢查
        ...
"""

from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.core import Group, GroupMember, RoleEnum, User, UserSession
from app.models.order import Order, OrderStatus
from app.schemas.auth import ActorRead
from app.services import auth_service, group_service

#: 團長 session 存在哪個 cookie。集中成常數，
#: 讓登入端點寫入與這裡讀取不會因為改名而對不上
SESSION_COOKIE_NAME = "session_id"

#: 團員 token 走的 HTTP header 名稱（ADR-0007 2.1）
MEMBER_TOKEN_HEADER = "X-Member-Token"

DbSession = Annotated[Session, Depends(get_db)]


def _unauthorized(detail: str) -> HTTPException:
    """組一個 401。

    ⚠️ 訊息刻意模糊（統一說「未登入或憑證已失效」），不區分
    「沒有 cookie」「session 不存在」「session 過期」——
    細分會讓攻擊者能用回應內容判斷猜中了什麼。
    """
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


def get_current_user(
    db: DbSession,
    session_id: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None,
) -> User | None:
    """從 cookie 取得已登入的使用者（團長）。沒登入就回 None，不丟例外。

    回 None 而不是丟 401，是因為有些端點「登入與否都能用，但登入了會多顯示東西」
    （例如首頁）。要強制登入的端點用 `require_user`。

    順便做惰性清理：查到過期的 session 就當場刪掉。ADR-0007 第 5 節決定
    不做排程清理——多一個背景排程要管，而過期資料的唯一成本是佔一點空間。
    """
    if session_id is None:
        return None

    # 資料庫存的是 session id 的 SHA-256，不是 cookie 裡的原值（ADR-0011）。
    # 資料庫外洩時，攻擊者拿到的雜湊不能直接塞進 cookie 冒名登入
    user_session = db.get(UserSession, auth_service.digest_token(session_id))
    if user_session is None:
        return None

    if auth_service.is_session_expired(user_session.expires_at, auth_service.utc_now()):
        db.delete(user_session)  # 惰性清理：查到才刪
        db.commit()
        return None

    return db.get(User, user_session.user_id)


def get_current_member(
    db: DbSession,
    member_token: Annotated[str | None, Header(alias=MEMBER_TOKEN_HEADER)] = None,
) -> GroupMember | None:
    """從 header 取得團員身分。沒帶 token 或 token 不對就回 None。

    ## 2026-09-27 改版（ADR-0011）

    原本資料庫存的是 token 的 **Argon2 雜湊**。Argon2 每次加不同的鹽，
    同一個 token 每次算出來都不一樣，所以沒辦法「拿 token 直接查是哪一列」，
    只能把所有團員撈出來逐一比對。一次比對約 110 ms——
    **12 個團員時認一次身分最壞要 795 ms**（實測），而且會隨資料累積一直變慢。

    原本的註解寫著「課程專案規模（幾十個團員）完全沒問題」，量了才知道
    30 人就要好幾秒。那是一句沒被驗證過的假設。

    現在改存 SHA-256（`auth_service.digest_token`），**用雜湊值直接查一次**，
    不管有多少團員都一樣快。為什麼 token 不需要慢雜湊，見 `digest_token` 的說明。

    ## 過渡期：舊格式自動升級

    改版前發出去的 token 還存在團員瀏覽器裡，雜湊是舊的 Argon2 格式。
    新格式查不到時，才退回去逐一比對**舊格式的那幾列**；比對成功就當場
    改存新格式，那個團員下一次請求就走快速路徑了。

    ⚠️ 已知代價：拿著「根本不存在的 token」來的請求，仍然要比對完所有
    舊格式的列才能確定查無此人。這個成本只會越來越小（舊格式的列只減不增），
    全部升級完就歸零。要確認還剩幾列：
    `SELECT count(*) FROM group_member WHERE member_token_hash LIKE '$argon2%'`
    """
    if not member_token:
        return None

    digest = auth_service.digest_token(member_token)

    # ① 快速路徑：新格式，一次查到（member_token_hash 有唯一索引）
    member = db.scalar(
        select(GroupMember).where(GroupMember.member_token_hash == digest)
    )
    if member is not None:
        return member

    # ② 過渡路徑：只看舊格式的列，而不是所有團員
    legacy = db.scalars(
        select(GroupMember).where(GroupMember.member_token_hash.like("$argon2%"))
    ).all()
    for candidate in legacy:
        # mypy：上面的 where 已經濾掉 None，但型別系統看不出來
        assert candidate.member_token_hash is not None
        if auth_service.verify_legacy_token(member_token, candidate.member_token_hash):
            # 升級成新格式。之後這個團員就走 ① 了
            candidate.member_token_hash = digest
            db.commit()
            return candidate
    return None


def require_user(
    user: Annotated[User | None, Depends(get_current_user)],
) -> User:
    """強制要求已登入的使用者（團長）。沒登入直接 401。

    給「一定要有帳號才能做」的操作用：建團、確認發票、標記收款。
    """
    if user is None:
        raise _unauthorized("未登入或憑證已失效")
    return user


def get_current_actor(
    user: Annotated[User | None, Depends(get_current_user)],
    member: Annotated[GroupMember | None, Depends(get_current_member)],
) -> ActorRead:
    """回答「現在是誰在操作」，兩種身分都接受（ADR-0007 3.1）。

    團長優先：同一個瀏覽器可能既是某團的團長（有 cookie）、
    又用團員身分加入了另一個團（有 token）。這種情況下以帳號身分為準，
    因為帳號是比較強的憑證——它經過密碼驗證，而團員 token 只要拿到連結就有。
    """
    if user is not None:
        return ActorRead(kind="USER", id=user.id, display=user.email)

    if member is not None:
        return ActorRead(
            kind="MEMBER",
            id=member.id,
            display=member.display_name,
            group_id=member.group_id,
            role=member.role,
        )

    raise _unauthorized("未登入或憑證已失效")


# ---------------------------------------------------------------------------
# 團層級的授權（A 菜單／B 訂單／C 對帳拆帳／D 收款 都會用到）
# ---------------------------------------------------------------------------


def get_group_or_404(group_id: int, db: DbSession) -> Group:
    """取出這個團，找不到就 404。

    ⚠️ 404 而不是 403：不該讓人用「試探 id 看回什麼錯誤」的方式
    判斷某個團存不存在。對沒有權限的人來說，「不存在」跟「你看不到」
    應該是同一個答案。
    """
    group = db.get(Group, group_id)
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="找不到這個團"
        )
    return group


def require_group_leader(
    db: DbSession,
    group: Annotated[Group, Depends(get_group_or_404)],
    user: Annotated[User, Depends(require_user)],
) -> Group:
    """確認目前登入的人是這個團的團長，回傳那個團（BR-01、BR-09）。

    **建菜單、確認發票、標記收款這些「只有團長能做」的操作一律用這個依賴**，
    不要各自寫一段查詢——權限檢查只要有一處漏掉，整個防線就等於不存在
    （同 `get_current_actor()` 的理由，見 ADR-0007 3.1）。

    ⚠️ 回 404 而不是 403，理由同 `get_group_or_404`：
    不是團長的人，得到的答案應該跟「這個團不存在」一模一樣。
    回 403 等於告訴對方「這個團存在，只是你沒權限」——
    那是他不該知道的資訊。
    """
    membership = db.scalar(
        select(GroupMember).where(
            GroupMember.group_id == group.id,
            GroupMember.user_id == user.id,
            GroupMember.role == RoleEnum.LEADER,
        )
    )
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="找不到這個團"
        )
    return group


def ensure_not_settled(group: Group) -> None:
    """這一團已經結案就擋下（UC-13）。給不走 `require_unsettled_group_leader` 的端點用。"""
    if group.settled_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="這個團已經結案了，不能再變更",
        )


def require_unsettled_group_leader(
    group: Annotated[Group, Depends(require_group_leader)],
) -> Group:
    """是這團的團長，**而且這團還沒結案**（D-2，2026-09-29）。

    **會改資料的團長端點一律用這個**（帳單、拆帳、收款、菜單）；
    只讀的端點（看拆帳結果、看收款進度）照舊用 `require_group_leader`——
    結案後團長還是要能回頭查帳。

    做成依賴而不是在每支端點裡判斷，理由同 `get_group_with_cutoff_enforced`：
    端點簽章寫了 `Depends(...)` 就一定會先跑，**結構上漏不掉**。
    """
    ensure_not_settled(group)
    return group


def require_membership(db: Session, actor: ActorRead, group: Group) -> GroupMember:
    """取得這個人在這個團裡的成員資料，不是成員就 404。

    團員與團長都會走到這裡：**團長也是 `group_member` 的一列**（建團時自動建），
    所以他一樣可以點餐、一樣會出現在拆帳名單裡。

    ⚠️ 回 404 而不是 403，理由同 `get_group_or_404`：
    不讓人用錯誤碼分辨「團不存在」與「你沒權限」。

    📌 這個函式原本抄在 `routers/orders.py` 裡（2026-09-26 搬來這裡）。
    C 階段的拆帳端點需要同一段判斷，而授權邏輯只要有第二份拷貝，
    就會有一份先被改到、另一份沒有——那正是 `dependencies.py` 存在的理由。
    """
    if actor.kind == "MEMBER":
        member = db.get(GroupMember, actor.id)
        if member is not None and member.group_id == group.id:
            return member
    else:  # kind == "USER"：團長也有自己的成員列
        member = db.scalar(
            select(GroupMember).where(
                GroupMember.group_id == group.id,
                GroupMember.user_id == actor.id,
            )
        )
        if member is not None:
            return member

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到這個團")


def enforce_cutoff(db: Session, group: Group) -> bool:
    """收單結束了就把該團的訂單鎖起來（ADR-0009、BR-03、FR-11、FR-11a）。

    「收單結束」有兩種：時間到了，或團長按了提前結束（`closed_at` 有值）。
    判斷細節在 `group_service.is_past_cutoff`，這裡只負責執行。

    回傳「這個團是否已經結束收單」，讓呼叫端不必再算一次。

    **為什麼放在 dependencies.py 而不是 order_service.py**
    （ADR-0009 第 5 節留下的待決事項，2026-09-25 定案）：

    這個函式需要 `Session`（它要 UPDATE 訂單狀態），而 service 層的慣例是
    純函式、不碰資料庫（AGENTS.md 3.4、NFR-03）。三個選項各有問題：

    | 放哪 | 問題 |
    |---|---|
    | `order_service.py` | 破壞「service 不碰資料庫」，NFR-03 要求商業邏輯能不連 DB 測試 |
    | `routers/orders.py` | 每支端點都要記得呼叫，⚠️ **漏一次就繞過 BR-03** |
    | `dependencies.py`（採用） | 能用依賴注入強制執行，結構上漏不掉 |

    ADR-0009 自己標出的最大風險就是「漏叫一次」，而依賴注入是唯一能從
    結構上防止遺漏的做法——端點的函式簽章寫了 `Depends(...)`，
    FastAPI 就一定會先跑它。

    ⚠️ 代價是 `dependencies.py` 從「只判斷身分」擴張成「也會改資料」。
    這個擴張是刻意的，但要守住界線：**這裡只做「規則的強制執行」，
    不做業務操作**。判斷邏輯（`is_past_cutoff`）仍然留在 service 層。
    """
    is_past = group_service.is_past_cutoff(
        group.cutoff_at, auth_service.utc_now(), group.closed_at
    )
    if not is_past:
        return False

    # 只鎖 CONFIRMED 的。DRAFT 代表團員進了點餐畫面但沒送出，
    # 那種訂單不該被鎖定成「已截單」——它從來沒有成立過，
    # 鎖起來反而會讓拆帳把一張空訂單算進去
    stale = db.scalars(
        select(Order)
        .join(GroupMember, GroupMember.id == Order.group_member_id)
        .where(
            GroupMember.group_id == group.id,
            Order.status == OrderStatus.CONFIRMED,
        )
    ).all()

    for order in stale:
        order.status = OrderStatus.LOCKED
    if stale:
        db.commit()

    return True


def get_group_with_cutoff_enforced(
    db: DbSession,
    group: Annotated[Group, Depends(get_group_or_404)],
) -> Group:
    """取出團，並且**先把過期的訂單鎖起來**再回傳（ADR-0009）。

    ⚠️ **所有會讀到或寫到訂單的端點都要用這個依賴取團**，不要用
    `get_group_or_404`。差別就是這裡會先跑 `enforce_cutoff()`——
    漏掉的話那條路徑就繞過了 BR-03 的截單強制執行。

    為什麼做成依賴而不是在端點裡呼叫：函式簽章寫了 `Depends(...)`，
    FastAPI 就一定會先跑它，**結構上漏不掉**。靠人記得呼叫是遲早會出事的。
    """
    enforce_cutoff(db, group)
    return group
