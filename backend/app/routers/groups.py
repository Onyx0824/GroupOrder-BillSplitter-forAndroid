"""建團、看我的團、加入團（UC-02、UC-03、UC-05）。

⚠️ 這一層只做參數驗證、呼叫 service、組回應（AGENTS.md 3.4）。
「截止時間能不能設在過去」「哪些分攤規則算得出來」這些判斷在
`app/services/group_service.py`，不要搬進來。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from app.dependencies import (
    DbSession,
    enforce_cutoff,
    get_current_actor,
    get_current_user,
    get_group_with_cutoff_enforced,
    require_group_leader,
    require_membership,
    require_unsettled_group_leader,
    require_user,
)
from app.models.billing import Payment, PaymentStatus, Split
from app.models.core import Group, GroupMember, RoleEnum, User
from app.schemas.auth import ActorRead
from app.schemas.group import (
    GroupCreate,
    GroupJoin,
    GroupPreview,
    GroupRead,
    MemberCredential,
    SettleRequest,
)
from app.services import auth_service, group_service

router = APIRouter(prefix="/api/groups", tags=["groups"])

#: 422 = 語法正確但語意不合法（例如截止時間設在過去）。
#: ⚠️ 刻意寫數字而不用 `status.HTTP_422_...` 常數：Starlette 正在把這個常數
#: 從 `_UNPROCESSABLE_ENTITY` 改名為 `_UNPROCESSABLE_CONTENT`，
#: 用常數會因為隊友的套件版本不同而壞掉，或一直噴棄用警告。數字永遠不變
HTTP_422_UNPROCESSABLE = 422

CurrentUser = Annotated[User, Depends(require_user)]


def _to_group_read(group: Group) -> GroupRead:
    """把 model 轉成回應。

    `is_past_cutoff` 是算出來的，不是資料庫欄位——所以不能直接用
    `GroupRead.model_validate(group)` 一行帶過。由後端算好再送，
    是因為前端的時鐘是使用者的電腦時鐘，調錯了就會判斷錯截單狀態。
    """
    return GroupRead(
        id=group.id,
        name=group.name,
        store_name=group.store_name,
        cutoff_at=group.cutoff_at,
        split_method=group.split_method,
        remainder_strategy=group.remainder_strategy,
        invite_token=group.invite_token,
        created_at=group.created_at,
        is_past_cutoff=group_service.is_past_cutoff(
            group.cutoff_at, auth_service.utc_now(), group.closed_at
        ),
        closed_at=group.closed_at,
        settled_at=group.settled_at,
    )


@router.post("", response_model=GroupRead, status_code=status.HTTP_201_CREATED)
def create_group(payload: GroupCreate, db: DbSession, user: CurrentUser) -> GroupRead:
    """建團，建立者自動成為該團團長（UC-03、BR-01）。"""
    try:
        group_service.validate_cutoff(payload.cutoff_at, auth_service.utc_now())
        group_service.validate_split_rules(
            payload.split_method, payload.remainder_strategy
        )
    except ValueError as exc:
        # 422 而不是 400：語法正確但語意不合法，跟 Pydantic 的驗證錯誤同一類，
        # 前端可以用同一套邏輯處理
        raise HTTPException(
            status_code=HTTP_422_UNPROCESSABLE, detail=str(exc)
        ) from exc

    group = Group(
        name=payload.name,
        store_name=payload.store_name,
        cutoff_at=payload.cutoff_at,
        split_method=payload.split_method,
        remainder_strategy=payload.remainder_strategy,
        invite_token=auth_service.generate_invite_token(),
    )
    db.add(group)
    db.flush()  # 先取得 group.id，下面的 GroupMember 要用

    # BR-01：一個團必須有且只有一位團長，建立團的人即為團長。
    # 角色記在 group_member 而不是 user——同一個人在不同團可以有不同角色
    db.add(
        GroupMember(
            group_id=group.id,
            user_id=user.id,
            role=RoleEnum.LEADER,
            # 團長沒有 member_token：他靠帳號 session 認身分（ADR-0007 2.2）
            member_token_hash=None,
            display_name=user.email,
        )
    )
    db.commit()

    return _to_group_read(group)


@router.get("", response_model=list[GroupRead])
def list_my_groups(db: DbSession, user: CurrentUser) -> list[GroupRead]:
    """列出我當團長的所有團（UC-02、FR-03）。

    ⚠️ 查詢一定要從 `group_member` 出發並綁上 `user_id`，
    不能直接 `select(Group)` 再過濾——後者只要哪天忘了加 where，
    就會把全站所有團都送出去，而且測試不一定抓得到（本機資料庫通常只有自己的團）。
    """
    groups = db.scalars(
        select(Group)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(
            GroupMember.user_id == user.id,
            GroupMember.role == RoleEnum.LEADER,
        )
        # 最新的團排前面。⚠️ 一定要有第二排序鍵：`created_at` 的預設值是
        # Postgres 的 now()，而 now() 回傳的是**交易開始時間**——
        # 同一筆交易裡建立的多個團，created_at 會完全一樣，
        # 只用它排序的話順序是不確定的（每次查可能不同）。
        # id 是遞增的，拿來打平手最可靠
        .order_by(Group.created_at.desc(), Group.id.desc())
    ).all()
    return [_to_group_read(g) for g in groups]


@router.get("/invite/{invite_token}", response_model=GroupPreview)
def preview_group(invite_token: str, db: DbSession) -> GroupPreview:
    """拿著邀請連結先看看這是哪一團（UC-05 第一步）。

    **這是全系統唯一不需要任何身分就能呼叫的業務端點。**
    所以回傳的欄位刻意很少：只有團名、店家、截止時間，
    看不到成員名單、訂單內容或任何金額。
    """
    group = db.scalar(select(Group).where(Group.invite_token == invite_token))
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="邀請連結無效"
        )

    return GroupPreview(
        name=group.name,
        store_name=group.store_name,
        cutoff_at=group.cutoff_at,
        is_past_cutoff=group_service.is_past_cutoff(
            group.cutoff_at, auth_service.utc_now(), group.closed_at
        ),
        closed_at=group.closed_at,
        settled_at=group.settled_at,
    )


@router.post(
    "/invite/{invite_token}/join",
    response_model=MemberCredential,
    status_code=status.HTTP_201_CREATED,
)
def join_group(
    invite_token: str,
    payload: GroupJoin,
    db: DbSession,
    # 允許沒登入（團員的正常情況），但登入了就要用來擋重複加入
    current_user: Annotated[User | None, Depends(get_current_user)] = None,
) -> MemberCredential:
    """用邀請碼加入團，只要填顯示名稱（UC-05、FR-07、NFR-01）。

    ⚠️ 回應裡的 `member_token` 是**明文，而且只出現這一次**——
    資料庫只存雜湊（SHA-256，ADR-0011），之後查不回來（ADR-0007 3.3）。
    前端必須當場存進 localStorage。
    """
    group = db.scalar(select(Group).where(Group.invite_token == invite_token))
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="邀請連結無效"
        )

    # UC-05 例外流程：團已截單就拒絕加入並說明原因。
    # 409 Conflict——請求本身沒問題，是團的狀態不允許
    if group_service.is_past_cutoff(
        group.cutoff_at, auth_service.utc_now(), group.closed_at
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="這個團已經截止收單，無法加入",
        )

    # 已登入的人不能再用團員身分加入同一個團（2026-09-23 修正）。
    # 最常見的情境就是團長點了自己的邀請連結——他會變成「團長 ＋ 團員」兩筆資料，
    # 拆帳按人頭平均分時就被算了兩次。
    # ⚠️ 而且他自己看不出來：get_current_actor() 以帳號身分優先，
    # 畫面上仍然顯示團長，那個幽靈團員只會在金額算錯時才浮現
    if current_user is not None:
        already = db.scalar(
            select(GroupMember).where(
                GroupMember.group_id == group.id,
                GroupMember.user_id == current_user.id,
            )
        )
        if already is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "你已經是這個團的成員了"
                    if already.role is RoleEnum.MEMBER
                    else "你是這個團的團長，不需要再加入一次"
                ),
            )

    try:
        display_name = group_service.validate_display_name(payload.display_name)
    except ValueError as exc:
        raise HTTPException(
            status_code=HTTP_422_UNPROCESSABLE, detail=str(exc)
        ) from exc

    # 同團同名會讓團長的收款清單上出現兩個「小明」，分不出誰是誰；
    # 拆帳也會多算一份沒有人要付的帳單。
    # 資料庫有唯一約束當最後防線，但在這裡先擋是為了給出人看得懂的訊息——
    # 否則使用者只會看到一個 500
    duplicate_name = db.scalar(
        select(GroupMember).where(
            GroupMember.group_id == group.id,
            GroupMember.display_name == display_name,
        )
    )
    if duplicate_name is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"這個團裡已經有人叫「{display_name}」了，請換一個名字",
        )

    token = auth_service.generate_token()
    member = GroupMember(
        group_id=group.id,
        user_id=None,  # 團員不綁帳號（NFR-01）
        # SHA-256，不是 Argon2：隨機 token 不需要慢雜湊（ADR-0011）
        member_token_hash=auth_service.digest_token(token),
        role=RoleEnum.MEMBER,
        display_name=display_name,
    )
    db.add(member)
    db.commit()

    return MemberCredential(
        member_token=token,  # 明文只在這裡出現一次
        group_id=group.id,
        member_id=member.id,
        display_name=member.display_name,
        role=member.role,
    )


@router.post("/{group_id}/close", response_model=GroupRead)
def close_group(
    db: DbSession,
    group: Annotated[Group, Depends(require_group_leader)],
) -> GroupRead:
    """團長提前結束收單（FR-11a、BR-03a）。

    ## 為什麼需要這支

    原本只有「時間到自動截單」（FR-11）。但實際節奏是團長 11:45 看到訂單看板
    上寫著「目前確定要訂的：1200 元」，人都到齊了，他想現在就去跟店家訂——
    卻只能等到 12:00，或是乾等的同時擔心有人又改單。

    ## ⚠️ 這個操作不可復原

    按下去之後不能反悔（BR-03a）。這不是實作偷懶，是 BR-03「團長無權在截止後
    解鎖」的直接延伸——兩者是同一條規則的兩面。若允許解除，團長就能在看完
    所有人點了什麼之後重開收單，而那正是 BR-03 要防止的人工介入。

    前端必須在按下去之前明確警告，不能只放一個按鈕。

    ## 為什麼不是把 cutoff_at 改成現在

    那樣「原訂幾點」就消失了。11:50 才來點餐被擋的團員會看到「截止時間 11:45」，
    完全看不出團長提前改過，只會覺得自己記錯。所以寫的是獨立的 `closed_at`，
    兩個時間都留著（BR-03a）。

    ## 副作用

    `enforce_cutoff` 會把該團所有 `CONFIRMED` 訂單轉成 `LOCKED`（ADR-0009）。
    ⚠️ 草稿**不會**被鎖、也不會自動送出——那些人從頭到尾沒有成立過訂單，
    拆帳也不會算他們（同 `routers/billing.py` 的 `_participants`）。
    """
    if group.closed_at is not None:
        # 已經提前截過了。回 409 而不是默默成功——重複按通常代表前端的按鈕
        # 沒有在送出後停用，值得當場發現
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="這個團已經結束收單了，不能再按一次",
        )

    now = auth_service.utc_now()
    if group_service.is_past_cutoff(group.cutoff_at, now, group.closed_at):
        # 已經自然到期，不需要也不應該再記一次「提前結束」——
        # 那會讓紀錄顯示團長在截止後還做了動作，不是事實
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="已經過了原訂的截止時間，收單本來就結束了",
        )

    group.closed_at = now
    db.flush()
    # ⚠️ 一定要呼叫 enforce_cutoff 把訂單鎖起來。少了這行，`closed_at` 有值
    # 但訂單還停在 CONFIRMED，狀態會不一致（ADR-0009 點名的最大風險）
    enforce_cutoff(db, group)
    db.commit()

    return _to_group_read(group)


@router.get("/{group_id}/summary", response_model=GroupPreview)
def read_group_summary(
    db: DbSession,
    group: Annotated[Group, Depends(get_group_with_cutoff_enforced)],
    actor: Annotated[ActorRead, Depends(get_current_actor)],
) -> GroupPreview:
    """團的名稱與收單狀態，給**已加入的成員**看（2026-09-27 新增）。

    ## 為什麼需要這支

    團員的點餐頁原本只抓「菜單」和「我的訂單」，**完全不知道團有沒有截單**。
    結果是團長 19:05 按了結束收單，團員要等到自己選完品項按送出、
    被擋下來那一刻才知道——實測時被使用者抓到的。

    ## 為什麼回傳 GroupPreview 而不是新寫一個 schema

    `GroupPreview` 是**已經被審過「不洩漏敏感欄位」的那一組**（見
    `test_preview_does_not_leak_sensitive_fields`）：團名、店名、截止時間、
    收單狀態。團員需要的剛好就是這些，看不到邀請碼、分攤規則、其他成員。
    新寫一個的話，就得再審一次「會不會多露了什麼」。

    ⚠️ 用 `get_group_with_cutoff_enforced` 取團：團員的點餐頁會定時問這支，
    順手把過期的訂單鎖起來（ADR-0009），不必等有人去點餐才觸發。
    """
    require_membership(db, actor, group)
    return GroupPreview(
        name=group.name,
        store_name=group.store_name,
        cutoff_at=group.cutoff_at,
        is_past_cutoff=group_service.is_past_cutoff(
            group.cutoff_at, auth_service.utc_now(), group.closed_at
        ),
        closed_at=group.closed_at,
        settled_at=group.settled_at,
    )


@router.post("/{group_id}/settle", response_model=GroupRead)
def settle_group(
    payload: SettleRequest,
    db: DbSession,
    group: Annotated[Group, Depends(require_unsettled_group_leader)],
) -> GroupRead:
    """結案（UC-13；TBD-05 於 2026-09-29 決定：隨時可結，但有人未付要先確認）。

    - 還沒結束收單 → 422
    - 還有人未付款、`force=false` → **409**，訊息講明幾人、多少錢。
      前端收到 409 就顯示未付名單請團長確認，確認後帶 `force=true` 再送一次
    - 已經結案 → 409（由 `require_unsettled_group_leader` 擋）

    結案之後帳單、拆帳、收款、菜單都不能再改；結案當下還沒付的收款紀錄保持「未付」，
    那就是「結案時誰沒付」的紀錄。
    """
    unpaid = (
        db.execute(
            select(Split.final_amount_int)
            .join(Payment, Payment.split_id == Split.id)
            .join(GroupMember, GroupMember.id == Split.group_member_id)
            .where(
                GroupMember.group_id == group.id,
                Payment.status == PaymentStatus.UNPAID,
            )
        )
        .scalars()
        .all()
    )

    now = auth_service.utc_now()
    try:
        group_service.ensure_can_settle(
            is_past_cutoff=group_service.is_past_cutoff(
                group.cutoff_at, now, group.closed_at
            ),
            unpaid_count=len(unpaid),
            unpaid_total_int=sum(unpaid),
            force=payload.force,
        )
    except group_service.UnpaidRemainError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=HTTP_422_UNPROCESSABLE, detail=str(exc)
        ) from exc

    group.settled_at = now
    db.commit()
    return _to_group_read(group)
