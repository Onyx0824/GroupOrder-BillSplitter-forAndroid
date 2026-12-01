"""add LINE ordering tables

Revision ID: 6f12a9d4c8e1
Revises: 3ebf1ea8bdac
Create Date: 2026-10-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6f12a9d4c8e1"
down_revision: str | Sequence[str] | None = "3ebf1ea8bdac"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "line_group_binding",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("line_group_id", sa.String(length=64), nullable=False),
        sa.Column("active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("bound_by_user_id", sa.Integer(), nullable=False),
        sa.Column(
            "bound_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("unbound_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["bound_by_user_id"],
            ["user_.id"],
            name=op.f("fk_line_group_binding_bound_by_user_id_user_"),
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["group_.id"],
            name=op.f("fk_line_group_binding_group_id_group_"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_line_group_binding")),
    )
    op.create_index(
        "line_group_binding_unique_active_group",
        "line_group_binding",
        ["group_id"],
        unique=True,
        postgresql_where=sa.text("active = true"),
    )
    op.create_index(
        "line_group_binding_unique_active_line_group",
        "line_group_binding",
        ["line_group_id"],
        unique=True,
        postgresql_where=sa.text("active = true"),
    )

    op.create_table(
        "line_member_link",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("group_member_id", sa.Integer(), nullable=False),
        sa.Column("line_user_id", sa.String(length=64), nullable=False),
        sa.Column(
            "linked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("unlinked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["group_.id"],
            name=op.f("fk_line_member_link_group_id_group_"),
        ),
        sa.ForeignKeyConstraint(
            ["group_member_id"],
            ["group_member.id"],
            name=op.f("fk_line_member_link_group_member_id_group_member"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_line_member_link")),
        sa.UniqueConstraint(
            "group_id", "line_user_id", name="line_member_link_unique_group_user"
        ),
        sa.UniqueConstraint("group_member_id", name="line_member_link_unique_member"),
    )

    op.create_table(
        "line_link_attempt",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("group_member_id", sa.Integer(), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("expected_line_user_id", sa.String(length=64), nullable=True),
        sa.Column("nonce_hash", sa.String(length=64), nullable=True),
        sa.Column("line_link_token", sa.String(length=255), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", sa.String(length=32), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('GROUP_BINDING', 'MEMBER_LINK')",
            name=op.f("ck_line_link_attempt_linelinkattemptkind"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["user_.id"],
            name=op.f("fk_line_link_attempt_created_by_user_id_user_"),
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["group_.id"],
            name=op.f("fk_line_link_attempt_group_id_group_"),
        ),
        sa.ForeignKeyConstraint(
            ["group_member_id"],
            ["group_member.id"],
            name=op.f("fk_line_link_attempt_group_member_id_group_member"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_line_link_attempt")),
        sa.UniqueConstraint("nonce_hash", name="line_link_attempt_unique_nonce_hash"),
        sa.UniqueConstraint("token_hash", name="line_link_attempt_unique_token_hash"),
    )

    op.create_table(
        "line_webhook_event",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("webhook_event_id", sa.String(length=100), nullable=False),
        sa.Column("event_type", sa.String(length=30), nullable=False),
        sa.Column("source_type", sa.String(length=20), nullable=False),
        sa.Column("line_group_id", sa.String(length=64), nullable=True),
        sa.Column("line_user_id", sa.String(length=64), nullable=True),
        sa.Column("reply_token", sa.String(length=255), nullable=True),
        sa.Column("message_text", sa.Text(), nullable=True),
        sa.Column("postback_data", sa.Text(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "is_redelivery", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "status", sa.String(length=20), server_default="PENDING", nullable=False
        ),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'SUCCEEDED', 'IGNORED', 'FAILED')",
            name=op.f("ck_line_webhook_event_linewebhookeventstatus"),
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name=op.f("ck_line_webhook_event_attempt_count_non_negative"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_line_webhook_event")),
        sa.UniqueConstraint(
            "webhook_event_id", name="line_webhook_event_unique_provider_id"
        ),
    )
    op.create_index(
        "line_webhook_event_pending",
        "line_webhook_event",
        ["status", "next_attempt_at"],
        unique=False,
    )

    op.create_table(
        "pending_order_action",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("public_token_hash", sa.String(length=64), nullable=False),
        sa.Column("webhook_event_id", sa.Integer(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("group_member_id", sa.Integer(), nullable=False),
        sa.Column("menu_item_id", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("options_note", sa.String(length=100), nullable=True),
        sa.Column("unit_price_snapshot", sa.Integer(), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default="PENDING", nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'CONFIRMED', 'CANCELLED', 'EXPIRED')",
            name=op.f("ck_pending_order_action_pendingorderactionstatus"),
        ),
        sa.CheckConstraint(
            "quantity >= 1 AND quantity <= 99",
            name=op.f("ck_pending_order_action_quantity_in_range"),
        ),
        sa.CheckConstraint(
            "unit_price_snapshot >= 0",
            name=op.f("ck_pending_order_action_unit_price_snapshot_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["group_.id"],
            name=op.f("fk_pending_order_action_group_id_group_"),
        ),
        sa.ForeignKeyConstraint(
            ["group_member_id"],
            ["group_member.id"],
            name=op.f("fk_pending_order_action_group_member_id_group_member"),
        ),
        sa.ForeignKeyConstraint(
            ["menu_item_id"],
            ["menu_item.id"],
            name=op.f("fk_pending_order_action_menu_item_id_menu_item"),
        ),
        sa.ForeignKeyConstraint(
            ["webhook_event_id"],
            ["line_webhook_event.id"],
            name=op.f("fk_pending_order_action_webhook_event_id_line_webhook_event"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pending_order_action")),
        sa.UniqueConstraint(
            "public_token_hash", name="pending_order_action_unique_public_token"
        ),
        sa.UniqueConstraint(
            "webhook_event_id", name="pending_order_action_unique_webhook_event"
        ),
    )


def downgrade() -> None:
    op.drop_table("pending_order_action")
    op.drop_index("line_webhook_event_pending", table_name="line_webhook_event")
    op.drop_table("line_webhook_event")
    op.drop_table("line_link_attempt")
    op.drop_table("line_member_link")
    op.drop_index(
        "line_group_binding_unique_active_line_group",
        table_name="line_group_binding",
        postgresql_where=sa.text("active = true"),
    )
    op.drop_index(
        "line_group_binding_unique_active_group",
        table_name="line_group_binding",
        postgresql_where=sa.text("active = true"),
    )
    op.drop_table("line_group_binding")
