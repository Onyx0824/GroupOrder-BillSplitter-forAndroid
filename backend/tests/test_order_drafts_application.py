"""Transactional tests for the shared order-draft application service."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import delete, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application.order_drafts import (
    OrderDraftError,
    add_item_to_member_draft,
    delete_member_draft_item,
    find_active_order,
    get_menu_item_draft_summary,
    get_menu_item_order_details,
    lock_member_for_order_mutation,
    submit_all_member_drafts,
    update_member_draft_item,
)
from app.database import engine
from app.models.core import Group, GroupMember
from app.models.menu import Menu, MenuItem, MenuSource, MenuStatus
from app.models.order import Order, OrderItem, OrderStatus
from tests.factories import make_group, make_group_member

NOW = datetime(2026, 10, 11, 4, 0, tzinfo=UTC)


def _group(db: Session, name: str = "測試團") -> Group:
    return make_group(db, name=name, cutoff_at=NOW + timedelta(hours=2))


def _menu(
    db: Session,
    group: Group,
    *,
    status: MenuStatus = MenuStatus.CONFIRMED,
) -> tuple[Menu, MenuItem, MenuItem]:
    menu = Menu(group_id=group.id, source=MenuSource.MANUAL, status=status)
    db.add(menu)
    db.flush()
    tea = MenuItem(menu_id=menu.id, name="紅茶", price_int=30)
    meal = MenuItem(menu_id=menu.id, name="便當", price_int=100)
    db.add_all([tea, meal])
    db.flush()
    return menu, tea, meal


def _order(
    db: Session,
    member: GroupMember,
    item: MenuItem,
    *,
    status: OrderStatus = OrderStatus.DRAFT,
    qty: int = 1,
    note: str | None = None,
) -> tuple[Order, OrderItem]:
    order = Order(group_member_id=member.id, status=status, updated_at=NOW)
    db.add(order)
    db.flush()
    line = OrderItem(
        order_id=order.id,
        menu_item_id=item.id,
        qty=qty,
        subtotal_int=item.price_int * qty,
        options_note=note,
    )
    db.add(line)
    db.flush()
    return order, line


def test_add_creates_draft_and_merges_normalized_same_note(
    db_session: Session,
) -> None:
    group = _group(db_session)
    member = make_group_member(db_session, group)
    _, tea, _ = _menu(db_session, group)

    first = add_item_to_member_draft(
        db_session, group, member, tea.id, 2, "  少冰  ", NOW
    )
    tea.price_int = 35
    second = add_item_to_member_draft(db_session, group, member, tea.id, 3, "少冰", NOW)

    assert second.order.id == first.order.id
    assert second.item.id == first.item.id
    assert second.order.status is OrderStatus.DRAFT
    assert second.item.qty == 5
    assert second.item.options_note == "少冰"
    assert second.item.subtotal_int == 175
    assert (
        db_session.scalar(
            select(func.count(Order.id)).where(Order.group_member_id == member.id)
        )
        == 1
    )


def test_line_add_merges_only_into_the_orderers_own_line(
    db_session: Session,
) -> None:
    """LINE 加點是「自己」的份，不能被加到替別人點的那一份上（UX 計畫問題 8）。"""
    group = _group(db_session)
    member = make_group_member(db_session, group)
    _, tea, _ = _menu(db_session, group)
    order, for_friend = _order(db_session, member, tea, qty=1, note="無糖")
    for_friend.recipient_name = "小明"
    db_session.flush()

    # 小明那份備註不同，以前會因為「同品項備註衝突」被擋下
    result = add_item_to_member_draft(db_session, group, member, tea.id, 2, None, NOW)

    assert result.order.id == order.id
    assert result.item.id != for_friend.id
    assert result.item.recipient_name is None
    assert result.item.qty == 2
    assert for_friend.qty == 1, "替小明點的那份不該被動到"


def test_add_returns_confirmed_order_to_draft(db_session: Session) -> None:
    group = _group(db_session)
    member = make_group_member(db_session, group)
    _, tea, meal = _menu(db_session, group)
    order, _ = _order(db_session, member, meal, status=OrderStatus.CONFIRMED)

    result = add_item_to_member_draft(db_session, group, member, tea.id, 1, None, NOW)

    assert result.order.id == order.id
    assert result.order.status is OrderStatus.DRAFT


def test_add_locks_member_before_looking_up_the_order(db_session: Session) -> None:
    group = _group(db_session)
    member = make_group_member(db_session, group)
    _, tea, _ = _menu(db_session, group)
    statements: list[str] = []

    def capture(_conn, _cursor, statement, _parameters, _context, _many) -> None:
        statements.append(statement)

    assert db_session.bind is not None
    event.listen(db_session.bind, "before_cursor_execute", capture)
    try:
        add_item_to_member_draft(db_session, group, member, tea.id, 1, None, NOW)
    finally:
        event.remove(db_session.bind, "before_cursor_execute", capture)

    member_lock = next(
        index
        for index, statement in enumerate(statements)
        if "FROM group_member" in statement and "FOR UPDATE" in statement
    )
    order_lookup = next(
        index
        for index, statement in enumerate(statements)
        if "FROM order_" in statement and "FOR UPDATE" in statement
    )
    assert member_lock < order_lookup


def test_database_allows_only_one_non_cancelled_order_per_member(
    db_session: Session,
) -> None:
    group = _group(db_session)
    member = make_group_member(db_session, group)
    db_session.add(Order(group_member_id=member.id, status=OrderStatus.DRAFT))
    db_session.flush()

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(Order(group_member_id=member.id, status=OrderStatus.CONFIRMED))
        db_session.flush()


def test_app_and_line_mutations_share_member_lock_and_keep_one_active_order() -> None:
    with Session(engine) as setup:
        group = _group(setup, "APP-LINE 併發團")
        member = make_group_member(setup, group)
        _, tea, _ = _menu(setup, group)
        group_id = group.id
        member_id = member.id
        menu_id = tea.id
        setup.commit()

    barrier = Barrier(2)

    def line_add() -> None:
        with Session(engine) as session:
            group = session.get(Group, group_id)
            member = session.get(GroupMember, member_id)
            assert group is not None and member is not None
            barrier.wait(timeout=10)
            add_item_to_member_draft(session, group, member, menu_id, 1, None, NOW)
            session.commit()

    def app_replace() -> None:
        with Session(engine) as session:
            group = session.get(Group, group_id)
            member = session.get(GroupMember, member_id)
            assert group is not None and member is not None
            barrier.wait(timeout=10)
            member = lock_member_for_order_mutation(session, group, member)
            order = find_active_order(session, member.id)
            if order is None:
                order = Order(group_member_id=member.id, status=OrderStatus.DRAFT)
                session.add(order)
                session.flush()
            else:
                session.execute(delete(OrderItem).where(OrderItem.order_id == order.id))
            session.add(
                OrderItem(
                    order_id=order.id,
                    menu_item_id=menu_id,
                    qty=2,
                    subtotal_int=60,
                )
            )
            session.commit()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(line_add), pool.submit(app_replace)]
            for future in futures:
                future.result(timeout=15)

        with Session(engine) as verify:
            orders = verify.scalars(
                select(Order).where(
                    Order.group_member_id == member_id,
                    Order.status != OrderStatus.CANCELLED,
                )
            ).all()
            assert len(orders) == 1
            quantities = verify.scalars(
                select(OrderItem.qty).where(OrderItem.order_id == orders[0].id)
            ).all()
            assert quantities in ([2], [3])
    finally:
        with Session(engine) as cleanup:
            cleanup.execute(
                delete(OrderItem).where(
                    OrderItem.order_id.in_(
                        select(Order.id).where(Order.group_member_id == member_id)
                    )
                )
            )
            cleanup.execute(delete(Order).where(Order.group_member_id == member_id))
            cleanup.execute(
                delete(MenuItem).where(
                    MenuItem.menu_id.in_(
                        select(Menu.id).where(Menu.group_id == group_id)
                    )
                )
            )
            cleanup.execute(delete(Menu).where(Menu.group_id == group_id))
            cleanup.execute(delete(GroupMember).where(GroupMember.id == member_id))
            cleanup.execute(delete(Group).where(Group.id == group_id))
            cleanup.commit()


def test_add_rejects_different_note_and_merged_overflow(
    db_session: Session,
) -> None:
    group = _group(db_session)
    member = make_group_member(db_session, group)
    _, tea, _ = _menu(db_session, group)
    _order(db_session, member, tea, qty=98, note="少冰")

    with pytest.raises(OrderDraftError, match="item_note_conflict"):
        add_item_to_member_draft(db_session, group, member, tea.id, 1, "熱飲", NOW)
    with pytest.raises(OrderDraftError, match="invalid_quantity"):
        add_item_to_member_draft(db_session, group, member, tea.id, 2, " 少冰 ", NOW)


@pytest.mark.parametrize("terminal", [OrderStatus.LOCKED, OrderStatus.CANCELLED])
def test_add_rejects_terminal_orders(
    db_session: Session, terminal: OrderStatus
) -> None:
    group = _group(db_session)
    member = make_group_member(db_session, group)
    _, tea, _ = _menu(db_session, group)
    _order(db_session, member, tea, status=terminal)

    with pytest.raises(OrderDraftError, match="order_not_editable"):
        add_item_to_member_draft(db_session, group, member, tea.id, 1, None, NOW)


def test_writes_reject_wrong_menu_cutoff_and_settlement(
    db_session: Session,
) -> None:
    group = _group(db_session, "第一團")
    other = _group(db_session, "第二團")
    member = make_group_member(db_session, group)
    _, tea, _ = _menu(db_session, group)
    _, other_tea, _ = _menu(db_session, other)

    with pytest.raises(OrderDraftError, match="menu_item_not_found"):
        add_item_to_member_draft(db_session, group, member, other_tea.id, 1, None, NOW)

    group.cutoff_at = NOW
    with pytest.raises(OrderDraftError, match="group_closed"):
        add_item_to_member_draft(db_session, group, member, tea.id, 1, None, NOW)
    group.cutoff_at = NOW + timedelta(hours=1)
    group.settled_at = NOW
    with pytest.raises(OrderDraftError, match="group_settled"):
        add_item_to_member_draft(db_session, group, member, tea.id, 1, None, NOW)


def test_add_rejects_unconfirmed_menu_and_member_group_mismatch(
    db_session: Session,
) -> None:
    group = _group(db_session)
    other = _group(db_session, "其他團")
    member = make_group_member(db_session, other)
    _, tea, _ = _menu(db_session, group, status=MenuStatus.DRAFT)

    with pytest.raises(OrderDraftError, match="member_group_mismatch"):
        add_item_to_member_draft(db_session, group, member, tea.id, 1, None, NOW)
    correct_member = make_group_member(db_session, group)
    with pytest.raises(OrderDraftError, match="menu_not_confirmed"):
        add_item_to_member_draft(
            db_session, group, correct_member, tea.id, 1, None, NOW
        )


def test_summary_and_details_include_zero_rows_and_isolate_groups(
    db_session: Session,
) -> None:
    group = _group(db_session, "第一團")
    other = _group(db_session, "第二團")
    _, tea, meal = _menu(db_session, group)
    _, other_tea, _ = _menu(db_session, other)
    first = make_group_member(db_session, group, display_name="甲")
    second = make_group_member(db_session, group, display_name="乙")
    outsider = make_group_member(db_session, other, display_name="外部")
    _order(db_session, first, tea, qty=2)
    _order(db_session, second, tea, qty=3)
    _order(db_session, outsider, other_tea, qty=9)

    summary = get_menu_item_draft_summary(db_session, group)
    details = get_menu_item_order_details(db_session, group, tea.id, NOW)

    assert [(row.menu_item_id, row.draft_total_qty) for row in summary.items] == [
        (tea.id, 5),
        (meal.id, 0),
    ]
    assert summary.draft_order_count == 2
    assert summary.draft_item_count == 2
    assert summary.draft_total_int == 150
    assert details.draft_total_qty == 5
    assert details.draft_member_count == 2
    assert [entry.display_name for entry in details.entries] == ["甲", "乙"]


def test_details_include_read_only_submitted_and_exclude_cancelled(
    db_session: Session,
) -> None:
    group = _group(db_session)
    _, tea, _ = _menu(db_session, group)
    statuses = [OrderStatus.DRAFT, OrderStatus.CONFIRMED, OrderStatus.LOCKED]
    for index, order_status in enumerate(statuses):
        member = make_group_member(db_session, group, display_name=str(index))
        _order(db_session, member, tea, status=order_status)
    cancelled = make_group_member(db_session, group, display_name="cancelled")
    _order(db_session, cancelled, tea, status=OrderStatus.CANCELLED)

    result = get_menu_item_order_details(db_session, group, tea.id, NOW)

    assert [entry.order_status for entry in result.entries] == statuses
    assert [entry.can_modify for entry in result.entries] == [True, False, False]


def test_update_recalculates_subtotal_and_delete_final_line_removes_order(
    db_session: Session,
) -> None:
    group = _group(db_session)
    member = make_group_member(db_session, group)
    _, tea, _ = _menu(db_session, group)
    order, line = _order(db_session, member, tea)
    tea.price_int = 40

    updated = update_member_draft_item(db_session, group, line.id, 3, "  微糖  ", NOW)
    assert updated.item.qty == 3
    assert updated.item.options_note == "微糖"
    assert updated.item.subtotal_int == 120

    delete_member_draft_item(db_session, group, line.id, NOW)
    assert db_session.get(OrderItem, line.id) is None
    assert db_session.get(Order, order.id) is None


def test_update_delete_reject_non_draft_and_cross_group_item(
    db_session: Session,
) -> None:
    group = _group(db_session, "第一團")
    other = _group(db_session, "第二團")
    _, tea, _ = _menu(db_session, group)
    _, other_tea, _ = _menu(db_session, other)
    member = make_group_member(db_session, group)
    outsider = make_group_member(db_session, other)
    _, submitted = _order(db_session, member, tea, status=OrderStatus.CONFIRMED)
    _, foreign = _order(db_session, outsider, other_tea)

    with pytest.raises(OrderDraftError, match="order_not_editable"):
        update_member_draft_item(db_session, group, submitted.id, 2, None, NOW)
    with pytest.raises(OrderDraftError, match="order_item_not_found"):
        delete_member_draft_item(db_session, group, foreign.id, NOW)


def test_update_and_delete_recheck_cutoff_and_settlement(
    db_session: Session,
) -> None:
    group = _group(db_session)
    member = make_group_member(db_session, group)
    _, tea, meal = _menu(db_session, group)
    _, tea_line = _order(db_session, member, tea)
    meal_line = OrderItem(
        order_id=tea_line.order_id,
        menu_item_id=meal.id,
        qty=1,
        subtotal_int=meal.price_int,
    )
    db_session.add(meal_line)
    db_session.flush()

    group.cutoff_at = NOW
    with pytest.raises(OrderDraftError, match="group_closed"):
        update_member_draft_item(db_session, group, tea_line.id, 2, None, NOW)
    group.cutoff_at = NOW + timedelta(hours=1)
    group.settled_at = NOW
    with pytest.raises(OrderDraftError, match="group_settled"):
        delete_member_draft_item(db_session, group, meal_line.id, NOW)


def test_batch_submit_counts_all_drafts_and_isolates_other_group(
    db_session: Session,
) -> None:
    group = _group(db_session, "第一團")
    other = _group(db_session, "第二團")
    _, tea, meal = _menu(db_session, group)
    _, other_tea, _ = _menu(db_session, other)
    first = make_group_member(db_session, group, display_name="甲")
    second = make_group_member(db_session, group, display_name="乙")
    outsider = make_group_member(db_session, other)
    first_order, _ = _order(db_session, first, tea, qty=2)
    second_order, _ = _order(db_session, second, meal, qty=1)
    other_order, _ = _order(db_session, outsider, other_tea, qty=9)

    result = submit_all_member_drafts(db_session, group, NOW)

    assert result.submitted_order_count == 2
    assert result.submitted_item_count == 2
    assert result.submitted_total_int == 160
    assert first_order.status is OrderStatus.CONFIRMED
    assert second_order.status is OrderStatus.CONFIRMED
    assert other_order.status is OrderStatus.DRAFT


def test_batch_submit_rejects_zero_or_empty_drafts_without_partial_change(
    db_session: Session,
) -> None:
    group = _group(db_session)
    member = make_group_member(db_session, group)
    order = Order(group_member_id=member.id, status=OrderStatus.DRAFT)
    db_session.add(order)
    db_session.flush()

    with pytest.raises(OrderDraftError, match="empty_draft"):
        submit_all_member_drafts(db_session, group, NOW)
    assert order.status is OrderStatus.DRAFT

    db_session.delete(order)
    db_session.flush()
    with pytest.raises(OrderDraftError, match="no_drafts"):
        submit_all_member_drafts(db_session, group, NOW)
