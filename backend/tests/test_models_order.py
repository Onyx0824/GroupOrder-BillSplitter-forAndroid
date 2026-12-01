"""Order / OrderItem 的模型測試。"""

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.core import GroupMember, RoleEnum
from app.models.menu import Menu, MenuItem, MenuSource
from app.models.order import Order, OrderItem, OrderStatus
from tests.factories import make_group


def _make_member_and_item(db_session: Session) -> tuple[GroupMember, MenuItem]:
    """建立一筆訂單需要的最小前置資料：一個團員 + 一個菜單品項。"""
    group = make_group(db_session)

    member = GroupMember(group_id=group.id, role=RoleEnum.MEMBER, display_name="小明")
    menu = Menu(group_id=group.id, source=MenuSource.MANUAL)
    db_session.add_all([member, menu])
    db_session.flush()

    item = MenuItem(menu_id=menu.id, name="珍珠奶茶（大）", price_int=60)
    db_session.add(item)
    db_session.flush()
    return member, item


def test_order_defaults_to_draft(db_session: Session) -> None:
    """訂單一律先進草稿，確認後才變 CONFIRMED（物件設計第 3 節狀態機）。"""
    member, _ = _make_member_and_item(db_session)
    order = Order(group_member_id=member.id)  # 刻意不指定 status
    db_session.add(order)
    db_session.flush()
    db_session.refresh(order)

    assert order.status == OrderStatus.DRAFT
    assert order.created_at is not None
    assert order.updated_at is not None  # 稽核軌跡：兩個時間戳都要有


def test_order_item_with_options_note(db_session: Session) -> None:
    """客製化備註（少冰半糖）要有地方放，且不影響價格。"""
    member, item = _make_member_and_item(db_session)
    order = Order(group_member_id=member.id)
    db_session.add(order)
    db_session.flush()

    order_item = OrderItem(
        order_id=order.id,
        menu_item_id=item.id,
        qty=1,
        subtotal_int=60,
        options_note="少冰、半糖",
    )
    db_session.add(order_item)
    db_session.flush()

    fetched = db_session.get(OrderItem, order_item.id)
    assert fetched is not None
    assert fetched.options_note == "少冰、半糖"
    assert fetched.subtotal_int == 60


def test_order_item_options_note_is_optional(db_session: Session) -> None:
    """沒有客製化需求時，備註可以留空。"""
    member, item = _make_member_and_item(db_session)
    order = Order(group_member_id=member.id)
    db_session.add(order)
    db_session.flush()

    order_item = OrderItem(
        order_id=order.id, menu_item_id=item.id, qty=2, subtotal_int=120
    )
    db_session.add(order_item)
    db_session.flush()

    assert order_item.options_note is None


def test_order_item_rejects_zero_qty(db_session: Session) -> None:
    """數量 0 的品項沒有意義，這種列根本不該存在。"""
    member, item = _make_member_and_item(db_session)
    order = Order(group_member_id=member.id)
    db_session.add(order)
    db_session.flush()

    db_session.add(
        OrderItem(order_id=order.id, menu_item_id=item.id, qty=0, subtotal_int=0)
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
