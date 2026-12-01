"""Regression coverage for reconciling legacy duplicate active orders."""

import runpy
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.order import Order, OrderStatus
from tests.factories import make_group, make_group_member

NOW = datetime(2026, 10, 11, 4, 0, tzinfo=UTC)
MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "8c7d2e4a1b90_enforce_one_active_order_per_member.py"
)


def test_upgrade_reconciles_duplicates_before_creating_unique_index(
    db_session: Session,
) -> None:
    migration = runpy.run_path(str(MIGRATION_PATH))
    upgrade = cast(Callable[[], None], migration["upgrade"])
    db_session.execute(text("DROP INDEX order_unique_active_group_member"))
    group = make_group(db_session, cutoff_at=NOW + timedelta(hours=2))
    member = make_group_member(db_session, group)
    orders = [
        Order(
            group_member_id=member.id,
            status=OrderStatus.LOCKED,
            updated_at=NOW,
        ),
        Order(
            group_member_id=member.id,
            status=OrderStatus.CONFIRMED,
            updated_at=NOW + timedelta(minutes=2),
        ),
        Order(
            group_member_id=member.id,
            status=OrderStatus.DRAFT,
            updated_at=NOW + timedelta(minutes=3),
        ),
    ]
    db_session.add_all(orders)
    db_session.flush()

    upgrade.__globals__["op"] = Operations(
        MigrationContext.configure(db_session.connection())
    )
    upgrade()
    db_session.expire_all()

    actual = list(
        db_session.scalars(
            select(Order).where(Order.group_member_id == member.id).order_by(Order.id)
        )
    )
    assert [order.status for order in actual] == [
        OrderStatus.LOCKED,
        OrderStatus.CANCELLED,
        OrderStatus.CANCELLED,
    ]
    index_name = db_session.execute(
        text(
            "SELECT indexname FROM pg_indexes "
            "WHERE tablename = 'order_' "
            "AND indexname = 'order_unique_active_group_member'"
        )
    ).scalar_one()
    assert index_name == "order_unique_active_group_member"
