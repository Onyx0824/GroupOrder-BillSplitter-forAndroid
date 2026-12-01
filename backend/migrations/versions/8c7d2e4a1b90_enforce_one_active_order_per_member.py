"""enforce one active order per member

Revision ID: 8c7d2e4a1b90
Revises: 6f12a9d4c8e1
Create Date: 2026-10-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8c7d2e4a1b90"
down_revision: str | Sequence[str] | None = "6f12a9d4c8e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _reconcile_duplicate_active_orders(connection: sa.Connection) -> None:
    """Cancel duplicate legacy orders while preserving the authoritative one.

    The pre-index schema allowed the APP and LINE paths to race and create more
    than one active order for a member.  Keep the most advanced order
    (LOCKED, then CONFIRMED, then DRAFT), breaking ties by recency and id.  The
    other rows and their items remain available as cancelled history instead
    of being deleted.
    """

    connection.execute(
        sa.text(
            """
            WITH ranked_active_orders AS (
                SELECT
                    id,
                    row_number() OVER (
                        PARTITION BY group_member_id
                        ORDER BY
                            CASE status
                                WHEN 'LOCKED' THEN 3
                                WHEN 'CONFIRMED' THEN 2
                                WHEN 'DRAFT' THEN 1
                                ELSE 0
                            END DESC,
                            updated_at DESC NULLS LAST,
                            created_at DESC NULLS LAST,
                            id DESC
                    ) AS active_rank
                FROM order_
                WHERE status <> 'CANCELLED'
            )
            UPDATE order_ AS duplicate
            SET status = 'CANCELLED', updated_at = now()
            FROM ranked_active_orders AS ranked
            WHERE duplicate.id = ranked.id AND ranked.active_rank > 1
            """
        )
    )


def upgrade() -> None:
    _reconcile_duplicate_active_orders(op.get_bind())
    op.create_index(
        "order_unique_active_group_member",
        "order_",
        ["group_member_id"],
        unique=True,
        postgresql_where=sa.text("status <> 'CANCELLED'"),
    )


def downgrade() -> None:
    op.drop_index("order_unique_active_group_member", table_name="order_")
