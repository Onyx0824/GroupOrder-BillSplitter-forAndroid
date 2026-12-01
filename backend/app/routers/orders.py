"""點餐、改單、取消、訂單看板（UC-06、UC-07、FR-08~12）。

⚠️ **這個檔案裡每一支端點都用 `get_group_with_cutoff_enforced` 取團**，
不用 `get_group_or_404`。差別是前者會先把過期的訂單鎖起來（ADR-0009）——
用錯的話那條路徑就繞過了 BR-03 的截單強制執行。

這一層只做參數驗證、呼叫 service、組回應（AGENTS.md 3.4）。
狀態轉換合不合法、能不能點餐，都在 `app/services/order_service.py`。
"""

import logging
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select

from app.application import order_drafts
from app.application.order_drafts import (
    OrderDraftError,
    find_active_order,
    lock_member_for_order_mutation,
)
from app.dependencies import (
    DbSession,
    enforce_cutoff,
    get_current_actor,
    get_group_with_cutoff_enforced,
    require_group_leader,
    require_membership,
    require_user,
)
from app.models.core import Group, GroupMember, RoleEnum, User
from app.models.menu import Menu, MenuItem, MenuStatus
from app.models.order import Order, OrderItem, OrderStatus
from app.schemas.auth import ActorRead
from app.schemas.order import (
    OrderBoardRead,
    OrderDraftBatchSubmitRead,
    OrderDraftSummaryRead,
    OrderItemDetailEntryRead,
    OrderItemDetailsRead,
    OrderItemLeaderUpdate,
    OrderItemRead,
    OrderRead,
    OrderUpsert,
)
from app.services import auth_service, group_service, order_service

router = APIRouter(prefix="/api/groups/{group_id}/orders", tags=["orders"])
logger = logging.getLogger(__name__)

#: 422 = 語法正確但語意不合法。理由同其他 router：
#: Starlette 正在改這個常數的名字，寫數字才不會因套件版本而壞
HTTP_422_UNPROCESSABLE = 422

CutoffGroup = Annotated[Group, Depends(get_group_with_cutoff_enforced)]
LeaderGroup = Annotated[Group, Depends(require_group_leader)]


def _reject(message: str) -> HTTPException:
    return HTTPException(status_code=HTTP_422_UNPROCESSABLE, detail=message)


def _raise_draft_error(db: DbSession, error: OrderDraftError) -> None:
    db.rollback()
    if error.code in {"order_item_not_found", "menu_item_not_found"}:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到品項")
    messages = {
        "group_settled": "這個團已經結案了，不能再變更",
        "group_closed": "收單已經結束，不能再變更草稿",
        "order_not_editable": "這筆訂單目前不能修改",
        "no_drafts": "目前沒有可送出的草稿",
        "empty_draft": "空白草稿不能送出",
        "invalid_quantity": "數量不符合規則",
        "invalid_options_note": "備註不符合規則",
        "item_note_conflict": "同一品項已有不同備註",
    }
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=messages.get(error.code, "無法變更草稿"),
    )


def _audit_leader_mutation(
    *,
    actor_user_id: int,
    group_id: int,
    order_item_id: int,
    action: str,
    occurred_at: datetime,
) -> None:
    logger.info(
        "leader order mutation",
        extra={
            "audit_event": "leader_order_mutation",
            "actor_user_id": actor_user_id,
            "group_id": group_id,
            "order_item_id": order_item_id,
            "action": action,
            "occurred_at": occurred_at.isoformat(),
        },
    )


# ---------------------------------------------------------------------------
# 取資料的小工具
# ---------------------------------------------------------------------------


def _load_items(db: DbSession, order_id: int) -> list[tuple[OrderItem, str]]:
    """取出訂單品項，連同菜單上的名稱。

    ⚠️ 用 `join` 一次取回，不要先查品項再逐筆查名稱——
    後者在 N 個品項時會發 N+1 個查詢。訂單看板一次顯示十幾張訂單，
    那個差別會很明顯。
    """
    rows = db.execute(
        select(OrderItem, MenuItem.name)
        .join(MenuItem, MenuItem.id == OrderItem.menu_item_id)
        .where(OrderItem.order_id == order_id)
        .order_by(OrderItem.id)
    ).all()
    return [(item, name) for item, name in rows]


def _to_order_read(
    order: Order,
    member: GroupMember,
    items: list[tuple[OrderItem, str]],
    is_past_cutoff: bool,
) -> OrderRead:
    """組回應。

    `total_int` 與 `can_modify` 都由後端算好再送——前端算一次、
    後端算一次，兩邊遲早會不一致（架構設計第 2 節分層鐵律）。
    """
    can_modify = True
    try:
        order_service.ensure_can_modify(order.status, is_past_cutoff)
    except ValueError:
        can_modify = False

    return OrderRead(
        id=order.id,
        group_member_id=order.group_member_id,
        display_name=member.display_name,
        is_leader=member.role is RoleEnum.LEADER,
        status=order.status,
        items=[
            OrderItemRead(
                id=item.id,
                menu_item_id=item.menu_item_id,
                name=name,
                qty=item.qty,
                subtotal_int=item.subtotal_int,
                options_note=item.options_note,
                recipient_name=item.recipient_name,
            )
            for item, name in items
        ],
        total_int=sum(item.subtotal_int for item, _ in items),
        can_modify=can_modify,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


def _order_response(
    db: DbSession, order: Order, member: GroupMember, group: Group
) -> OrderRead:
    """把一張訂單組成完整回應。抽出來避免各端點各自組漏欄位。"""
    return _to_order_read(
        order,
        member,
        _load_items(db, order.id),
        group_service.is_past_cutoff(
            group.cutoff_at, auth_service.utc_now(), group.closed_at
        ),
    )


def _get_confirmed_menu(db: DbSession, group_id: int) -> Menu:
    """取這個團的菜單，並確認它已經確認過（UC-06 前置條件）。"""
    menu = db.scalar(select(Menu).where(Menu.group_id == group_id))
    if menu is None:
        raise _reject("團長還沒建立菜單，還不能點餐")
    return menu


# ---------------------------------------------------------------------------
# 團員：點餐、看自己的單、改單、取消（UC-06、UC-07）
# ---------------------------------------------------------------------------


@router.put("/mine", response_model=OrderRead)
def upsert_my_order(
    payload: OrderUpsert,
    db: DbSession,
    group: CutoffGroup,
    actor: Annotated[ActorRead, Depends(get_current_actor)],
) -> OrderRead:
    """建立或整份更新我的訂單草稿（UC-06）。

    用 PUT 而不是 POST，因為它是**冪等**的——同樣的內容送兩次，
    結果一樣是那一張訂單，不會變成兩張。這對手機網路特別重要：
    訊號不穩時使用者常常會重複按送出。

    整份取代而不是逐項增刪的理由見 `OrderUpsert` 的說明。
    """
    member = require_membership(db, actor, group)
    member = lock_member_for_order_mutation(db, group, member)
    menu = _get_confirmed_menu(db, group.id)

    try:
        order_service.ensure_can_order(
            menu_is_confirmed=menu.status is MenuStatus.CONFIRMED,
            is_past_cutoff=group_service.is_past_cutoff(
                group.cutoff_at, auth_service.utc_now(), group.closed_at
            ),
        )
    except ValueError as exc:
        raise _reject(str(exc)) from exc

    order = find_active_order(db, member.id)
    if order is None:
        order = Order(group_member_id=member.id, status=OrderStatus.DRAFT)
        db.add(order)
        db.flush()
    else:
        try:
            order_service.ensure_can_modify(order.status, is_past_cutoff=False)
        except ValueError as exc:
            raise _reject(str(exc)) from exc
        # 已送出的訂單改內容 → 退回草稿（UC-07：編輯讓訂單回到 DRAFT）
        if order.status is OrderStatus.CONFIRMED:
            order_service.ensure_transition_allowed(order.status, OrderStatus.DRAFT)
            order.status = OrderStatus.DRAFT
        # 整份取代：先清掉舊品項
        for old_item, _ in _load_items(db, order.id):
            db.delete(old_item)
        db.flush()

    _add_items(db, order, menu, payload)
    order.updated_at = auth_service.utc_now()
    db.commit()

    return _order_response(db, order, member, group)


def _add_items(db: DbSession, order: Order, menu: Menu, payload: OrderUpsert) -> None:
    """把請求的品項寫進訂單，順便算小計。

    ⚠️ 單價是**現在從菜單讀出來的值**，寫進 `subtotal_int` 當金額快照。
    之後菜單改價不會影響這張訂單（order_service.calculate_subtotal）。
    """
    prices = {
        item.id: item.price_int
        for item in db.scalars(
            select(MenuItem).where(MenuItem.menu_id == menu.id)
        ).all()
    }

    for line in payload.items:
        if line.menu_item_id not in prices:
            # ⚠️ 一定要比對「這個品項屬不屬於這個團的菜單」。
            # 只檢查 menu_item_id 存不存在的話，別團的品項編號也會通過
            raise _reject("有品項不在這個團的菜單裡，請重新整理後再試")
        try:
            note = order_service.validate_options_note(line.options_note)
            recipient = order_service.validate_recipient_name(line.recipient_name)
            subtotal = order_service.calculate_subtotal(
                prices[line.menu_item_id], line.qty
            )
        except ValueError as exc:
            raise _reject(str(exc)) from exc

        db.add(
            OrderItem(
                order_id=order.id,
                menu_item_id=line.menu_item_id,
                qty=line.qty,
                subtotal_int=subtotal,
                options_note=note,
                recipient_name=recipient,
            )
        )


@router.get("/mine", response_model=OrderRead)
def read_my_order(
    db: DbSession,
    group: CutoffGroup,
    actor: Annotated[ActorRead, Depends(get_current_actor)],
) -> OrderRead:
    """看我自己的訂單。還沒點過就 404。"""
    member = require_membership(db, actor, group)
    order = find_active_order(db, member.id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="你還沒有訂單"
        )
    return _order_response(db, order, member, group)


@router.post("/mine/submit", response_model=OrderRead)
def submit_my_order(
    db: DbSession,
    group: CutoffGroup,
    actor: Annotated[ActorRead, Depends(get_current_actor)],
) -> OrderRead:
    """送出訂單（UC-06 第 5 步：DRAFT → CONFIRMED）。"""
    member = require_membership(db, actor, group)
    member = lock_member_for_order_mutation(db, group, member)
    order = find_active_order(db, member.id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="你還沒有訂單"
        )

    is_past = group_service.is_past_cutoff(
        group.cutoff_at, auth_service.utc_now(), group.closed_at
    )
    try:
        order_service.ensure_can_modify(order.status, is_past)
        order_service.ensure_transition_allowed(order.status, OrderStatus.CONFIRMED)
    except ValueError as exc:
        raise _reject(str(exc)) from exc

    order.status = OrderStatus.CONFIRMED
    order.updated_at = auth_service.utc_now()
    db.commit()
    return _order_response(db, order, member, group)


@router.post("/mine/cancel", response_model=OrderRead)
def cancel_my_order(
    db: DbSession,
    group: CutoffGroup,
    actor: Annotated[ActorRead, Depends(get_current_actor)],
) -> OrderRead:
    """取消訂單（UC-07：CONFIRMED → CANCELLED，終態）。"""
    member = require_membership(db, actor, group)
    member = lock_member_for_order_mutation(db, group, member)
    order = find_active_order(db, member.id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="你還沒有訂單"
        )

    is_past = group_service.is_past_cutoff(
        group.cutoff_at, auth_service.utc_now(), group.closed_at
    )
    try:
        order_service.ensure_can_modify(order.status, is_past)
        order_service.ensure_transition_allowed(order.status, OrderStatus.CANCELLED)
    except ValueError as exc:
        raise _reject(str(exc)) from exc

    order.status = OrderStatus.CANCELLED
    order.updated_at = auth_service.utc_now()
    db.commit()
    return _order_response(db, order, member, group)


# ---------------------------------------------------------------------------
# 團長：草稿彙總、明細與批次管理
# ---------------------------------------------------------------------------


@router.get("/item-summary", response_model=OrderDraftSummaryRead)
def read_item_summary(db: DbSession, group: LeaderGroup) -> OrderDraftSummaryRead:
    result = order_drafts.get_menu_item_draft_summary(db, group)
    return OrderDraftSummaryRead.model_validate(result)


@router.get(
    "/items/{menu_item_id}/details",
    response_model=OrderItemDetailsRead,
)
def read_item_details(
    menu_item_id: int,
    db: DbSession,
    group: LeaderGroup,
) -> OrderItemDetailsRead:
    try:
        result = order_drafts.get_menu_item_order_details(
            db, group, menu_item_id, auth_service.utc_now()
        )
    except OrderDraftError as error:
        _raise_draft_error(db, error)
    return OrderItemDetailsRead.model_validate(result)


@router.patch(
    "/items/{order_item_id}",
    response_model=OrderItemDetailEntryRead,
)
def update_leader_order_item(
    order_item_id: int,
    payload: OrderItemLeaderUpdate,
    db: DbSession,
    group: LeaderGroup,
    user: Annotated[User, Depends(require_user)],
) -> OrderItemDetailEntryRead:
    now = auth_service.utc_now()
    try:
        mutation = order_drafts.update_member_draft_item(
            db,
            group,
            order_item_id,
            payload.qty,
            payload.options_note,
            now,
        )
    except OrderDraftError as error:
        _raise_draft_error(db, error)
    member = db.get(GroupMember, mutation.order.group_member_id)
    assert member is not None
    db.commit()
    _audit_leader_mutation(
        actor_user_id=user.id,
        group_id=group.id,
        order_item_id=mutation.item.id,
        action="update",
        occurred_at=now,
    )
    return OrderItemDetailEntryRead(
        order_item_id=mutation.item.id,
        group_member_id=member.id,
        display_name=member.display_name,
        qty=mutation.item.qty,
        options_note=mutation.item.options_note,
        recipient_name=mutation.item.recipient_name,
        subtotal_int=mutation.item.subtotal_int,
        order_status=mutation.order.status,
        can_modify=True,
    )


@router.delete(
    "/items/{order_item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_leader_order_item(
    order_item_id: int,
    db: DbSession,
    group: LeaderGroup,
    user: Annotated[User, Depends(require_user)],
) -> Response:
    now = auth_service.utc_now()
    try:
        order_drafts.delete_member_draft_item(db, group, order_item_id, now)
    except OrderDraftError as error:
        _raise_draft_error(db, error)
    db.commit()
    _audit_leader_mutation(
        actor_user_id=user.id,
        group_id=group.id,
        order_item_id=order_item_id,
        action="delete",
        occurred_at=now,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/drafts/submit", response_model=OrderDraftBatchSubmitRead)
def submit_all_drafts(
    db: DbSession,
    group: LeaderGroup,
    user: Annotated[User, Depends(require_user)],
) -> OrderDraftBatchSubmitRead:
    now = auth_service.utc_now()
    try:
        result = order_drafts.submit_all_member_drafts(db, group, now)
    except OrderDraftError as error:
        _raise_draft_error(db, error)
    db.commit()
    for order_item_id in result.order_item_ids:
        _audit_leader_mutation(
            actor_user_id=user.id,
            group_id=group.id,
            order_item_id=order_item_id,
            action="batch_submit",
            occurred_at=now,
        )
    return OrderDraftBatchSubmitRead.model_validate(result)


# ---------------------------------------------------------------------------
# 團長：訂單看板（FR-12）
# ---------------------------------------------------------------------------


@router.get("", response_model=OrderBoardRead)
def read_order_board(
    db: DbSession,
    group: Annotated[Group, Depends(require_group_leader)],
) -> OrderBoardRead:
    """團長檢視全團訂單與小計（FR-12、畫面 5）。

    ⚠️ 這支用 `require_group_leader` 取團，所以**不會**經過
    `get_group_with_cutoff_enforced`——要自己呼叫 `enforce_cutoff`。
    不呼叫的話，團長在截止後打開看板會看到訂單還是「已送出」而非「已鎖定」。
    """
    is_past = enforce_cutoff(db, group)

    rows = db.execute(
        select(Order, GroupMember)
        .join(GroupMember, GroupMember.id == Order.group_member_id)
        .where(
            GroupMember.group_id == group.id,
            Order.status != OrderStatus.CANCELLED,
        )
        .order_by(Order.id)
    ).all()

    orders = [
        _to_order_read(order, member, _load_items(db, order.id), is_past)
        for order, member in rows
    ]

    # ⚠️ 已送出與草稿的金額**必須分開算**（2026-09-26 修正）。
    #
    # 原本是 `sum(o.total_int for o in orders)`，把草稿也加進去了。
    # 團長會照著那個數字去跟店家訂餐，但草稿的人如果最後沒按送出，
    # 截單後那筆不會成立（草稿不會自動送出），差額由團長自己吸收。
    #
    # 📌 `submitted_total_int` 也是拆帳「餐點費用」那一段用的數字，兩邊必須一致。
    # 過濾條件因此放在 `order_service.SUBMITTED_STATUSES`（2026-09-26 搬家），
    # 由看板與拆帳共用同一份定義，而不是各自寫一次
    submitted = [o for o in orders if o.status in order_service.SUBMITTED_STATUSES]
    drafts = [o for o in orders if o.status is OrderStatus.DRAFT]

    return OrderBoardRead(
        orders=orders,
        submitted_total_int=sum(o.total_int for o in submitted),
        draft_total_int=sum(o.total_int for o in drafts),
        submitted_count=len(submitted),
        draft_count=len(drafts),
        is_past_cutoff=is_past,
        cutoff_at=group.cutoff_at,
        closed_at=group.closed_at,
    )
