"""Shared transactional workflows for incremental order-draft mutations."""

from dataclasses import dataclass
from datetime import datetime
from typing import NoReturn

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.core import Group, GroupMember
from app.models.menu import Menu, MenuItem, MenuStatus
from app.models.order import Order, OrderItem, OrderStatus
from app.services import group_service, order_service


class OrderDraftError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class DraftItemMutation:
    order: Order
    item: OrderItem


@dataclass(frozen=True)
class DraftSummaryItem:
    menu_item_id: int
    draft_total_qty: int
    draft_member_count: int


@dataclass(frozen=True)
class DraftSummaryResult:
    items: list[DraftSummaryItem]
    draft_order_count: int
    draft_item_count: int
    draft_total_int: int


@dataclass(frozen=True)
class OrderItemDetailEntry:
    order_item_id: int
    group_member_id: int
    display_name: str
    qty: int
    options_note: str | None
    #: 代訂名稱；NULL 代表下單者自己
    recipient_name: str | None
    subtotal_int: int
    order_status: OrderStatus
    can_modify: bool


@dataclass(frozen=True)
class MenuItemDetailsResult:
    menu_item_id: int
    name: str
    price_int: int
    draft_total_qty: int
    draft_member_count: int
    entries: list[OrderItemDetailEntry]


@dataclass(frozen=True)
class DraftBatchSubmitResult:
    submitted_order_count: int
    submitted_item_count: int
    submitted_total_int: int
    order_item_ids: tuple[int, ...]


def _reject(code: str) -> NoReturn:
    raise OrderDraftError(code)


def _ensure_group_writable(group: Group, now: datetime) -> None:
    if group.settled_at is not None:
        _reject("group_settled")
    if group_service.is_past_cutoff(group.cutoff_at, now, group.closed_at):
        _reject("group_closed")


def lock_member_for_order_mutation(
    db: Session, group: Group, member: GroupMember
) -> GroupMember:
    """Serialize every APP and LINE mutation for one member's active order."""
    locked = db.scalar(
        select(GroupMember)
        .where(GroupMember.id == member.id, GroupMember.group_id == group.id)
        .with_for_update()
    )
    if locked is None:
        _reject("member_group_mismatch")
    return locked


def _menu_item_for_group(
    db: Session,
    group: Group,
    menu_item_id: int,
) -> MenuItem:
    row = db.execute(
        select(MenuItem, Menu.status)
        .join(Menu, Menu.id == MenuItem.menu_id)
        .where(MenuItem.id == menu_item_id, Menu.group_id == group.id)
    ).one_or_none()
    if row is None:
        _reject("menu_item_not_found")
    item, menu_status = row
    if menu_status is not MenuStatus.CONFIRMED:
        _reject("menu_not_confirmed")
    return item


def _latest_order(db: Session, member_id: int) -> Order | None:
    return db.scalar(
        select(Order)
        .where(Order.group_member_id == member_id)
        .order_by(Order.id.desc())
        .limit(1)
        .with_for_update()
    )


def find_active_order(db: Session, member_id: int) -> Order | None:
    return db.scalar(
        select(Order)
        .where(
            Order.group_member_id == member_id,
            Order.status != OrderStatus.CANCELLED,
        )
        .order_by(Order.id.desc())
    )


def _normalize_note(note: str | None) -> str | None:
    try:
        return order_service.validate_options_note(note)
    except ValueError:
        _reject("invalid_options_note")


def _subtotal(price: int, quantity: int) -> int:
    try:
        return order_service.calculate_subtotal(price, quantity)
    except ValueError:
        _reject("invalid_quantity")


def add_item_to_member_draft(
    db: Session,
    group: Group,
    member: GroupMember,
    menu_item_id: int,
    quantity: int,
    options_note: str | None,
    now: datetime,
) -> DraftItemMutation:
    _ensure_group_writable(group, now)
    locked_member = lock_member_for_order_mutation(db, group, member)
    menu_item = _menu_item_for_group(db, group, menu_item_id)
    note = _normalize_note(options_note)
    _subtotal(menu_item.price_int, quantity)

    order = _latest_order(db, locked_member.id)
    if order is None:
        order = Order(
            group_member_id=locked_member.id,
            status=OrderStatus.DRAFT,
            updated_at=now,
        )
        db.add(order)
        db.flush()
    elif order.status in {OrderStatus.LOCKED, OrderStatus.CANCELLED}:
        _reject("order_not_editable")
    elif order.status is OrderStatus.CONFIRMED:
        order_service.ensure_transition_allowed(
            OrderStatus.CONFIRMED, OrderStatus.DRAFT
        )
        order.status = OrderStatus.DRAFT

    # LINE 加點一律是「下單者自己」的份，只能合併進自己那一筆。
    # 不限定 recipient_name 的話，「再一份雞腿飯」可能被加到替小明點的那份上
    matching_items = db.scalars(
        select(OrderItem)
        .where(
            OrderItem.order_id == order.id,
            OrderItem.menu_item_id == menu_item.id,
            OrderItem.recipient_name.is_(None),
        )
        .order_by(OrderItem.id)
        .with_for_update()
    ).all()
    if any(item.options_note != note for item in matching_items):
        _reject("item_note_conflict")
    if matching_items:
        item = matching_items[0]
        merged_quantity = item.qty + quantity
        item.qty = merged_quantity
        item.subtotal_int = _subtotal(menu_item.price_int, merged_quantity)
    else:
        item = OrderItem(
            order_id=order.id,
            menu_item_id=menu_item.id,
            qty=quantity,
            subtotal_int=_subtotal(menu_item.price_int, quantity),
            options_note=note,
        )
        db.add(item)
    order.updated_at = now
    db.flush()
    return DraftItemMutation(order=order, item=item)


def _owned_item(
    db: Session, group: Group, order_item_id: int
) -> tuple[OrderItem, Order]:
    member = db.scalar(
        select(GroupMember)
        .join(Order, Order.group_member_id == GroupMember.id)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .where(OrderItem.id == order_item_id, GroupMember.group_id == group.id)
    )
    if member is None:
        _reject("order_item_not_found")
    lock_member_for_order_mutation(db, group, member)
    row = db.execute(
        select(OrderItem, Order)
        .join(Order, Order.id == OrderItem.order_id)
        .join(GroupMember, GroupMember.id == Order.group_member_id)
        .where(
            OrderItem.id == order_item_id,
            GroupMember.group_id == group.id,
        )
        .with_for_update()
    ).one_or_none()
    if row is None:
        _reject("order_item_not_found")
    return row


def update_member_draft_item(
    db: Session,
    group: Group,
    order_item_id: int,
    quantity: int,
    options_note: str | None,
    now: datetime,
) -> DraftItemMutation:
    _ensure_group_writable(group, now)
    item, order = _owned_item(db, group, order_item_id)
    if order.status is not OrderStatus.DRAFT:
        _reject("order_not_editable")
    menu_item = _menu_item_for_group(db, group, item.menu_item_id)
    item.qty = quantity
    item.options_note = _normalize_note(options_note)
    item.subtotal_int = _subtotal(menu_item.price_int, quantity)
    order.updated_at = now
    db.flush()
    return DraftItemMutation(order=order, item=item)


def delete_member_draft_item(
    db: Session,
    group: Group,
    order_item_id: int,
    now: datetime,
) -> None:
    _ensure_group_writable(group, now)
    item, order = _owned_item(db, group, order_item_id)
    if order.status is not OrderStatus.DRAFT:
        _reject("order_not_editable")
    db.delete(item)
    db.flush()
    remaining = db.scalar(
        select(func.count(OrderItem.id)).where(OrderItem.order_id == order.id)
    )
    if remaining == 0:
        db.delete(order)
    else:
        order.updated_at = now
    db.flush()


def get_menu_item_draft_summary(
    db: Session,
    group: Group,
) -> DraftSummaryResult:
    menu_items = db.scalars(
        select(MenuItem)
        .join(Menu, Menu.id == MenuItem.menu_id)
        .where(
            Menu.group_id == group.id,
            Menu.status == MenuStatus.CONFIRMED,
        )
        .order_by(MenuItem.id)
    ).all()
    rows = db.execute(
        select(OrderItem, Order)
        .join(Order, Order.id == OrderItem.order_id)
        .join(GroupMember, GroupMember.id == Order.group_member_id)
        .where(
            GroupMember.group_id == group.id,
            Order.status == OrderStatus.DRAFT,
        )
    ).all()
    grouped: dict[int, list[tuple[OrderItem, Order]]] = {}
    for item, order in rows:
        grouped.setdefault(item.menu_item_id, []).append((item, order))
    return DraftSummaryResult(
        items=[
            DraftSummaryItem(
                menu_item_id=menu_item.id,
                draft_total_qty=sum(
                    item.qty for item, _ in grouped.get(menu_item.id, [])
                ),
                draft_member_count=len(
                    {
                        order.group_member_id
                        for _, order in grouped.get(menu_item.id, [])
                    }
                ),
            )
            for menu_item in menu_items
        ],
        draft_order_count=len({order.id for _, order in rows}),
        draft_item_count=len(rows),
        draft_total_int=sum(item.subtotal_int for item, _ in rows),
    )


def get_menu_item_order_details(
    db: Session,
    group: Group,
    menu_item_id: int,
    now: datetime,
) -> MenuItemDetailsResult:
    menu_item = _menu_item_for_group(db, group, menu_item_id)
    rows = db.execute(
        select(OrderItem, Order, GroupMember)
        .join(Order, Order.id == OrderItem.order_id)
        .join(GroupMember, GroupMember.id == Order.group_member_id)
        .where(
            GroupMember.group_id == group.id,
            OrderItem.menu_item_id == menu_item.id,
            Order.status != OrderStatus.CANCELLED,
        )
        .order_by(OrderItem.id)
    ).all()
    group_writable = group.settled_at is None and not group_service.is_past_cutoff(
        group.cutoff_at, now, group.closed_at
    )
    entries = [
        OrderItemDetailEntry(
            order_item_id=item.id,
            group_member_id=member.id,
            display_name=member.display_name,
            qty=item.qty,
            options_note=item.options_note,
            recipient_name=item.recipient_name,
            subtotal_int=item.subtotal_int,
            order_status=order.status,
            can_modify=group_writable and order.status is OrderStatus.DRAFT,
        )
        for item, order, member in rows
    ]
    draft_entries = [
        entry for entry in entries if entry.order_status is OrderStatus.DRAFT
    ]
    return MenuItemDetailsResult(
        menu_item_id=menu_item.id,
        name=menu_item.name,
        price_int=menu_item.price_int,
        draft_total_qty=sum(entry.qty for entry in draft_entries),
        draft_member_count=len({entry.group_member_id for entry in draft_entries}),
        entries=entries,
    )


def submit_all_member_drafts(
    db: Session,
    group: Group,
    now: datetime,
) -> DraftBatchSubmitResult:
    _ensure_group_writable(group, now)
    db.scalars(
        select(GroupMember)
        .where(GroupMember.group_id == group.id)
        .order_by(GroupMember.id)
        .with_for_update()
    ).all()
    orders = db.scalars(
        select(Order)
        .join(GroupMember, GroupMember.id == Order.group_member_id)
        .where(
            GroupMember.group_id == group.id,
            Order.status == OrderStatus.DRAFT,
        )
        .order_by(Order.id)
        .with_for_update()
    ).all()
    if not orders:
        _reject("no_drafts")
    items = db.scalars(
        select(OrderItem)
        .where(OrderItem.order_id.in_([order.id for order in orders]))
        .order_by(OrderItem.id)
        .with_for_update()
    ).all()
    counts: dict[int, int] = {order.id: 0 for order in orders}
    for item in items:
        counts[item.order_id] += 1
    if any(count == 0 for count in counts.values()):
        _reject("empty_draft")
    for order in orders:
        order_service.ensure_transition_allowed(order.status, OrderStatus.CONFIRMED)
        order.status = OrderStatus.CONFIRMED
        order.updated_at = now
    db.flush()
    return DraftBatchSubmitResult(
        submitted_order_count=len(orders),
        submitted_item_count=len(items),
        submitted_total_int=sum(item.subtotal_int for item in items),
        order_item_ids=tuple(item.id for item in items),
    )
