"""Reliable PostgreSQL-backed worker for normalized LINE webhook events."""

import asyncio
import hashlib
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol, cast

from sqlalchemy import delete, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.application.line_events import EventOutcome, process_line_event
from app.config import Settings, get_settings
from app.database import SessionLocal
from app.integrations.line_messaging import LineMessagingClient
from app.integrations.ollama_order_intent import OllamaOrderIntentClient
from app.models.line import (
    LineLinkAttempt,
    LineWebhookEvent,
    LineWebhookEventStatus,
    PendingOrderAction,
)
from app.services.line_order_service import PendingOrderActionStatus

MAX_ATTEMPTS = 5
RETRY_BASE_DELAY = timedelta(seconds=5)
RETRY_MAX_DELAY = timedelta(minutes=5)
STALE_PROCESSING_AFTER = timedelta(minutes=5)
DB_RETRY_MAX_SECONDS = 30

_TERMINAL_STATUSES = (
    LineWebhookEventStatus.SUCCEEDED,
    LineWebhookEventStatus.IGNORED,
    LineWebhookEventStatus.FAILED,
)
_SENSITIVE_EVENT_FIELDS = ("message_text", "reply_token", "postback_data")

logger = logging.getLogger(__name__)
SessionFactory = Callable[[], Session]


class _HasRowcount(Protocol):
    rowcount: int


def _trace(webhook_event_id: str) -> str:
    return hashlib.sha256(webhook_event_id.encode("utf-8")).hexdigest()[:12]


def _clear_sensitive_fields(event: LineWebhookEvent) -> None:
    for field in _SENSITIVE_EVENT_FIELDS:
        setattr(event, field, None)


def _retry_delay(attempt_count: int) -> timedelta:
    multiplier = 2 ** max(attempt_count - 1, 0)
    delay = RETRY_BASE_DELAY * multiplier
    return min(delay, RETRY_MAX_DELAY)


def claim_next_event(db: Session, now: datetime) -> LineWebhookEvent | None:
    """Lock and mark one ready event; the caller commits the claim."""

    event = db.scalar(
        select(LineWebhookEvent)
        .where(
            LineWebhookEvent.status == LineWebhookEventStatus.PENDING,
            LineWebhookEvent.next_attempt_at <= now,
        )
        .order_by(LineWebhookEvent.next_attempt_at, LineWebhookEvent.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if event is None:
        return None
    event.status = LineWebhookEventStatus.PROCESSING
    event.attempt_count += 1
    event.processing_started_at = now
    db.flush()
    return event


def recover_stale_events(db: Session, now: datetime) -> int:
    """Return abandoned PROCESSING rows to the pending queue."""

    stale_events = db.scalars(
        select(LineWebhookEvent)
        .where(
            LineWebhookEvent.status == LineWebhookEventStatus.PROCESSING,
            LineWebhookEvent.processing_started_at <= now - STALE_PROCESSING_AFTER,
        )
        .order_by(LineWebhookEvent.id)
        .with_for_update(skip_locked=True)
    ).all()
    for event in stale_events:
        event.processing_started_at = None
        if event.attempt_count >= MAX_ATTEMPTS:
            event.status = LineWebhookEventStatus.FAILED
            event.processed_at = now
            event.last_error_code = "stale_max_attempts"
            _clear_sensitive_fields(event)
        else:
            event.status = LineWebhookEventStatus.PENDING
            event.next_attempt_at = now
            event.last_error_code = "stale_processing"
    db.flush()
    return len(stale_events)


def finish_event(
    db: Session,
    event: LineWebhookEvent,
    outcome: EventOutcome,
    now: datetime,
) -> None:
    """Finalize or requeue one processed event without committing."""

    locked = db.scalar(
        select(LineWebhookEvent)
        .where(LineWebhookEvent.id == event.id)
        .with_for_update()
    )
    if locked is None:
        return

    locked.processing_started_at = None
    if outcome.terminal_status is not None:
        locked.status = outcome.terminal_status
        locked.processed_at = now
        locked.last_error_code = outcome.terminal_code
        _clear_sensitive_fields(locked)
    else:
        assert outcome.retry_code is not None
        locked.last_error_code = outcome.retry_code
        if locked.attempt_count >= MAX_ATTEMPTS:
            locked.status = LineWebhookEventStatus.FAILED
            locked.processed_at = now
            _clear_sensitive_fields(locked)
        else:
            locked.status = LineWebhookEventStatus.PENDING
            locked.next_attempt_at = now + _retry_delay(locked.attempt_count)
            locked.processed_at = None
    db.flush()


def expire_pending_actions(db: Session, now: datetime) -> int:
    result = db.execute(
        update(PendingOrderAction)
        .where(
            PendingOrderAction.status == PendingOrderActionStatus.PENDING,
            PendingOrderAction.expires_at <= now,
        )
        .values(status=PendingOrderActionStatus.EXPIRED)
    )
    return cast(_HasRowcount, result).rowcount


def cleanup_link_attempts(db: Session, now: datetime) -> int:
    result = db.execute(
        delete(LineLinkAttempt).where(LineLinkAttempt.expires_at <= now)
    )
    return cast(_HasRowcount, result).rowcount


def cleanup_line_events(db: Session, before: datetime) -> int:
    """Delete old finished inbox rows without discarding unfinished candidates."""

    pending_candidate_events = select(PendingOrderAction.webhook_event_id).where(
        PendingOrderAction.status == PendingOrderActionStatus.PENDING
    )
    event_ids = list(
        db.scalars(
            select(LineWebhookEvent.id).where(
                LineWebhookEvent.status.in_(_TERMINAL_STATUSES),
                LineWebhookEvent.processed_at.is_not(None),
                LineWebhookEvent.processed_at < before,
                LineWebhookEvent.id.not_in(pending_candidate_events),
            )
        ).all()
    )
    if not event_ids:
        return 0
    db.execute(
        delete(PendingOrderAction).where(
            PendingOrderAction.webhook_event_id.in_(event_ids)
        )
    )
    result = db.execute(
        delete(LineWebhookEvent).where(LineWebhookEvent.id.in_(event_ids))
    )
    return cast(_HasRowcount, result).rowcount


async def run_once(
    settings: Settings,
    line_client: LineMessagingClient,
    intent_client: OllamaOrderIntentClient,
    *,
    session_factory: SessionFactory = SessionLocal,
    now: datetime | None = None,
) -> bool:
    """Claim, process and finalize at most one event."""

    current = now or datetime.now(UTC)
    with session_factory() as claim_db:
        recover_stale_events(claim_db, current)
        expire_pending_actions(claim_db, current)
        cleanup_link_attempts(claim_db, current)
        cleanup_line_events(
            claim_db,
            current - timedelta(days=settings.line_event_retention_days),
        )
        claimed = claim_next_event(claim_db, current)
        if claimed is None:
            claim_db.commit()
            return False
        event_id = claimed.id
        trace = _trace(claimed.webhook_event_id)
        attempt_count = claimed.attempt_count
        claim_db.commit()

    try:
        with session_factory() as process_db:
            event = process_db.get(LineWebhookEvent, event_id)
            if event is None:
                return False
            outcome = await process_line_event(
                process_db,
                event,
                settings,
                line_client,
                intent_client,
                current,
                clock=lambda: datetime.now(UTC),
            )
            process_db.commit()
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - convert unknown faults to a safe retry
        logger.error(
            "LINE event processing raised an unexpected exception",
            extra={"event_trace": trace, "attempt_count": attempt_count},
        )
        outcome = EventOutcome(None, "worker_unexpected")

    with session_factory() as finish_db:
        event = finish_db.get(LineWebhookEvent, event_id)
        if event is not None:
            finish_event(finish_db, event, outcome, current)
            finish_db.commit()

    logger.info(
        "LINE event processed",
        extra={
            "event_trace": trace,
            "attempt_count": attempt_count,
            "status": (
                outcome.terminal_status.value
                if outcome.terminal_status is not None
                else "RETRY"
            ),
            "error_code": outcome.retry_code or outcome.terminal_code,
        },
    )
    return True


async def main() -> None:
    settings = get_settings()
    line_client = LineMessagingClient(settings.line_channel_access_token or "")
    intent_client = OllamaOrderIntentClient(
        settings.ollama_base_url,
        settings.order_intent_model,
        settings.order_intent_timeout_seconds,
    )
    database_failures = 0
    while True:
        try:
            processed = await run_once(settings, line_client, intent_client)
        except asyncio.CancelledError:
            raise
        except SQLAlchemyError:
            database_failures += 1
            delay = min(2 ** (database_failures - 1), DB_RETRY_MAX_SECONDS)
            logger.warning(
                "LINE event worker database operation failed; retrying",
                extra={"retry_delay_seconds": delay},
            )
            await asyncio.sleep(delay)
            continue
        database_failures = 0
        if not processed:
            await asyncio.sleep(settings.line_worker_poll_seconds)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("LINE event worker stopped")


__all__ = [
    "DB_RETRY_MAX_SECONDS",
    "MAX_ATTEMPTS",
    "STALE_PROCESSING_AFTER",
    "claim_next_event",
    "cleanup_line_events",
    "cleanup_link_attempts",
    "expire_pending_actions",
    "finish_event",
    "main",
    "recover_stale_events",
    "run_once",
]
