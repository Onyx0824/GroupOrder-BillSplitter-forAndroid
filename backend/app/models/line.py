"""LINE group/member bindings, webhook inbox and pending order actions."""

import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.services.line_binding_service import LineLinkAttemptKind
from app.services.line_order_service import PendingOrderActionStatus


class LineWebhookEventStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    SUCCEEDED = "SUCCEEDED"
    IGNORED = "IGNORED"
    FAILED = "FAILED"


class LineGroupBinding(Base):
    __tablename__ = "line_group_binding"
    __table_args__ = (
        Index(
            "line_group_binding_unique_active_group",
            "group_id",
            unique=True,
            postgresql_where=text("active = true"),
        ),
        Index(
            "line_group_binding_unique_active_line_group",
            "line_group_id",
            unique=True,
            postgresql_where=text("active = true"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("group_.id"))
    line_group_id: Mapped[str] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    bound_by_user_id: Mapped[int] = mapped_column(ForeignKey("user_.id"))
    bound_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    unbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LineMemberLink(Base):
    __tablename__ = "line_member_link"
    __table_args__ = (
        UniqueConstraint("group_member_id", name="line_member_link_unique_member"),
        UniqueConstraint(
            "group_id", "line_user_id", name="line_member_link_unique_group_user"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("group_.id"))
    group_member_id: Mapped[int] = mapped_column(ForeignKey("group_member.id"))
    line_user_id: Mapped[str] = mapped_column(String(64))
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    unlinked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LineLinkAttempt(Base):
    __tablename__ = "line_link_attempt"
    __table_args__ = (
        UniqueConstraint("token_hash", name="line_link_attempt_unique_token_hash"),
        UniqueConstraint("nonce_hash", name="line_link_attempt_unique_nonce_hash"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[LineLinkAttemptKind] = mapped_column(
        SAEnum(
            LineLinkAttemptKind,
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=20,
        )
    )
    token_hash: Mapped[str] = mapped_column(String(64))
    group_id: Mapped[int] = mapped_column(ForeignKey("group_.id"))
    group_member_id: Mapped[int | None] = mapped_column(ForeignKey("group_member.id"))
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("user_.id"))
    expected_line_user_id: Mapped[str | None] = mapped_column(String(64))
    nonce_hash: Mapped[str | None] = mapped_column(String(64))
    line_link_token: Mapped[str | None] = mapped_column(String(255))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LineWebhookEvent(Base):
    __tablename__ = "line_webhook_event"
    __table_args__ = (
        UniqueConstraint(
            "webhook_event_id", name="line_webhook_event_unique_provider_id"
        ),
        CheckConstraint("attempt_count >= 0", name="attempt_count_non_negative"),
        Index("line_webhook_event_pending", "status", "next_attempt_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    webhook_event_id: Mapped[str] = mapped_column(String(100))
    event_type: Mapped[str] = mapped_column(String(30))
    source_type: Mapped[str] = mapped_column(String(20))
    line_group_id: Mapped[str | None] = mapped_column(String(64))
    line_user_id: Mapped[str | None] = mapped_column(String(64))
    reply_token: Mapped[str | None] = mapped_column(String(255))
    message_text: Mapped[str | None] = mapped_column(Text)
    postback_data: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_redelivery: Mapped[bool] = mapped_column(Boolean, server_default="false")
    status: Mapped[LineWebhookEventStatus] = mapped_column(
        SAEnum(
            LineWebhookEventStatus,
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=20,
        ),
        server_default=LineWebhookEventStatus.PENDING.value,
    )
    attempt_count: Mapped[int] = mapped_column(server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PendingOrderAction(Base):
    __tablename__ = "pending_order_action"
    __table_args__ = (
        UniqueConstraint(
            "public_token_hash", name="pending_order_action_unique_public_token"
        ),
        UniqueConstraint(
            "webhook_event_id", name="pending_order_action_unique_webhook_event"
        ),
        CheckConstraint("quantity >= 1 AND quantity <= 99", name="quantity_in_range"),
        CheckConstraint(
            "unit_price_snapshot >= 0", name="unit_price_snapshot_non_negative"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    public_token_hash: Mapped[str] = mapped_column(String(64))
    webhook_event_id: Mapped[int] = mapped_column(ForeignKey("line_webhook_event.id"))
    group_id: Mapped[int] = mapped_column(ForeignKey("group_.id"))
    group_member_id: Mapped[int] = mapped_column(ForeignKey("group_member.id"))
    menu_item_id: Mapped[int] = mapped_column(ForeignKey("menu_item.id"))
    quantity: Mapped[int] = mapped_column()
    options_note: Mapped[str | None] = mapped_column(String(100))
    unit_price_snapshot: Mapped[int] = mapped_column()
    status: Mapped[PendingOrderActionStatus] = mapped_column(
        SAEnum(
            PendingOrderActionStatus,
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=20,
        ),
        server_default=PendingOrderActionStatus.PENDING.value,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
