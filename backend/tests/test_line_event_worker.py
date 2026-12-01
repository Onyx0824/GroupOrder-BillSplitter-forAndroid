"""Database contract tests for the reliable LINE inbox worker."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy import event as sqlalchemy_event
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import app.workers.line_events as worker_module
from app.application.line_events import EventOutcome
from app.config import Settings
from app.database import SessionLocal, engine
from app.integrations.line_messaging import LineMessagingClient
from app.integrations.ollama_order_intent import OllamaOrderIntentClient
from app.models.core import User
from app.models.line import (
    LineLinkAttempt,
    LineWebhookEvent,
    LineWebhookEventStatus,
    PendingOrderAction,
)
from app.models.menu import Menu, MenuItem, MenuSource, MenuStatus
from app.services.line_binding_service import (
    LineLinkAttemptKind,
    digest_opaque_token,
    retry_key_for_event,
)
from app.services.line_order_service import PendingOrderActionStatus
from app.workers.line_events import (
    MAX_ATTEMPTS,
    STALE_PROCESSING_AFTER,
    claim_next_event,
    cleanup_line_events,
    cleanup_link_attempts,
    expire_pending_actions,
    finish_event,
    recover_stale_events,
    run_once,
)
from tests.factories import make_group, make_group_member

NOW = datetime(2026, 10, 11, 4, 0, tzinfo=UTC)


def _event(
    db: Session,
    event_id: str,
    *,
    status: LineWebhookEventStatus = LineWebhookEventStatus.PENDING,
    created_at: datetime = NOW,
) -> LineWebhookEvent:
    row = LineWebhookEvent(
        webhook_event_id=event_id,
        event_type="message",
        source_type="group",
        line_group_id="C_SECRET",
        line_user_id="U_SECRET",
        reply_token="reply-secret",
        message_text="/點餐 私密內容",
        postback_data="candidate=secret",
        occurred_at=NOW,
        is_redelivery=False,
        status=status,
        attempt_count=0,
        next_attempt_at=NOW,
        created_at=created_at,
    )
    db.add(row)
    db.flush()
    return row


def test_claim_uses_skip_locked_and_two_workers_do_not_claim_same_event() -> None:
    event_id = "worker-skip-locked"
    with Session(engine) as setup:
        row = _event(setup, event_id)
        row_id = row.id
        setup.commit()

    statements: list[str] = []

    def capture(_conn, _cursor, statement, _params, _context, _many) -> None:
        statements.append(statement)

    try:
        with Session(engine) as first, Session(engine) as second:
            sqlalchemy_event.listen(engine, "before_cursor_execute", capture)
            try:
                claimed = claim_next_event(first, NOW)
                assert claimed is not None and claimed.id == row_id
                assert claim_next_event(second, NOW) is None
            finally:
                sqlalchemy_event.remove(engine, "before_cursor_execute", capture)
                first.rollback()
                second.rollback()
        assert any(
            "FOR UPDATE SKIP LOCKED" in statement.upper() for statement in statements
        )
    finally:
        with Session(engine) as cleanup:
            cleanup.execute(
                delete(LineWebhookEvent).where(LineWebhookEvent.id == row_id)
            )
            cleanup.commit()


def test_claim_marks_processing_and_increments_attempt(db_session: Session) -> None:
    event = _event(db_session, "claim-state")

    claimed = claim_next_event(db_session, NOW)

    assert claimed is event
    assert event.status is LineWebhookEventStatus.PROCESSING
    assert event.attempt_count == 1
    assert event.processing_started_at == NOW


@pytest.mark.parametrize(
    ("terminal", "expected_code"),
    [
        (LineWebhookEventStatus.SUCCEEDED, None),
        (LineWebhookEventStatus.IGNORED, None),
        (LineWebhookEventStatus.FAILED, "permanent_failure"),
    ],
)
def test_finish_terminal_state_clears_sensitive_fields(
    db_session: Session,
    terminal: LineWebhookEventStatus,
    expected_code: str | None,
) -> None:
    event = _event(db_session, f"finish-{terminal.value}")
    claim_next_event(db_session, NOW)

    finish_event(
        db_session,
        event,
        EventOutcome(terminal, terminal_code=expected_code),
        NOW,
    )

    assert event.status is terminal
    assert event.processed_at == NOW
    assert event.processing_started_at is None
    assert event.last_error_code == expected_code
    assert event.message_text is None
    assert event.reply_token is None
    assert event.postback_data is None
    assert event.line_group_id == "C_SECRET"
    assert event.line_user_id == "U_SECRET"


@pytest.mark.parametrize(
    ("attempt", "delay_seconds", "terminal"),
    [
        (1, 5, False),
        (2, 10, False),
        (3, 20, False),
        (4, 40, False),
        (5, None, True),
    ],
)
def test_retry_backoff_and_max_attempts(
    db_session: Session,
    attempt: int,
    delay_seconds: int | None,
    terminal: bool,
) -> None:
    row = _event(db_session, f"retry-{attempt}")
    row.status = LineWebhookEventStatus.PROCESSING
    row.attempt_count = attempt
    row.processing_started_at = NOW
    db_session.flush()

    finish_event(
        db_session,
        row,
        EventOutcome(None, "order_intent_unavailable"),
        NOW,
    )

    assert row.last_error_code == "order_intent_unavailable"
    assert row.processing_started_at is None
    if terminal:
        assert attempt == MAX_ATTEMPTS
        assert row.status is LineWebhookEventStatus.FAILED
        assert row.processed_at == NOW
        assert row.message_text is None
    else:
        assert delay_seconds is not None
        assert row.status is LineWebhookEventStatus.PENDING
        assert row.next_attempt_at == NOW + timedelta(seconds=delay_seconds)
        assert row.processed_at is None
        assert row.message_text is not None


def test_recover_stale_processing_only_after_threshold(
    db_session: Session,
) -> None:
    stale = _event(db_session, "stale", status=LineWebhookEventStatus.PROCESSING)
    fresh = _event(db_session, "fresh", status=LineWebhookEventStatus.PROCESSING)
    stale.processing_started_at = NOW - STALE_PROCESSING_AFTER
    fresh.processing_started_at = NOW - STALE_PROCESSING_AFTER + timedelta(seconds=1)
    db_session.flush()

    assert recover_stale_events(db_session, NOW) == 1

    db_session.refresh(stale)
    db_session.refresh(fresh)
    assert stale.status is LineWebhookEventStatus.PENDING
    assert stale.processing_started_at is None
    assert stale.next_attempt_at == NOW
    assert stale.last_error_code == "stale_processing"
    assert fresh.status is LineWebhookEventStatus.PROCESSING


def test_recover_stale_at_max_attempts_fails_without_sixth_execution(
    db_session: Session,
) -> None:
    exhausted = _event(
        db_session, "stale-exhausted", status=LineWebhookEventStatus.PROCESSING
    )
    exhausted.attempt_count = MAX_ATTEMPTS
    exhausted.processing_started_at = NOW - STALE_PROCESSING_AFTER
    db_session.flush()

    assert recover_stale_events(db_session, NOW) == 1

    db_session.refresh(exhausted)
    assert exhausted.status is LineWebhookEventStatus.FAILED
    assert exhausted.processed_at == NOW
    assert exhausted.processing_started_at is None
    assert exhausted.last_error_code == "stale_max_attempts"
    assert exhausted.message_text is None
    assert claim_next_event(db_session, NOW) is None


def test_worker_restart_reclaims_only_after_stale_and_keeps_retry_identity(
    db_session: Session,
) -> None:
    row = _event(db_session, "restart-event")
    first_key = retry_key_for_event(row.webhook_event_id, "candidate")
    claim_next_event(db_session, NOW)

    assert claim_next_event(db_session, NOW + timedelta(minutes=4)) is None
    assert recover_stale_events(db_session, NOW + STALE_PROCESSING_AFTER) == 1
    reclaimed = claim_next_event(db_session, NOW + STALE_PROCESSING_AFTER)

    assert reclaimed is row
    assert row.attempt_count == 2
    assert retry_key_for_event(row.webhook_event_id, "candidate") == first_key


def _candidate(db: Session, expires_at: datetime) -> PendingOrderAction:
    user = User(
        email=f"worker-{db.scalar(select(func.count(User.id)))}@example.com",
        password_hash="not-used",
    )
    db.add(user)
    db.flush()
    group = make_group(db, cutoff_at=NOW + timedelta(hours=1))
    member = make_group_member(db, group, user_id=user.id)
    menu = Menu(
        group_id=group.id,
        source=MenuSource.MANUAL,
        status=MenuStatus.CONFIRMED,
    )
    db.add(menu)
    db.flush()
    item = MenuItem(menu_id=menu.id, name="紅茶", price_int=30)
    source = _event(db, f"candidate-{member.id}-{expires_at.timestamp()}")
    db.add(item)
    db.flush()
    row = PendingOrderAction(
        public_token_hash=digest_opaque_token(f"token-{source.id}"),
        webhook_event_id=source.id,
        group_id=group.id,
        group_member_id=member.id,
        menu_item_id=item.id,
        quantity=1,
        unit_price_snapshot=30,
        status=PendingOrderActionStatus.PENDING,
        expires_at=expires_at,
    )
    db.add(row)
    db.flush()
    return row


def test_expire_pending_actions_at_exact_boundary(db_session: Session) -> None:
    expired = _candidate(db_session, NOW)
    future = _candidate(db_session, NOW + timedelta(microseconds=1))

    assert expire_pending_actions(db_session, NOW) == 1

    db_session.refresh(expired)
    db_session.refresh(future)
    assert expired.status is PendingOrderActionStatus.EXPIRED
    assert future.status is PendingOrderActionStatus.PENDING


def test_cleanup_expired_link_attempts_removes_transient_token(
    db_session: Session,
) -> None:
    user = User(email="cleanup-link@example.com", password_hash="not-used")
    db_session.add(user)
    db_session.flush()
    group = make_group(db_session, cutoff_at=NOW + timedelta(hours=1))
    member = make_group_member(db_session, group, user_id=user.id)
    expired = LineLinkAttempt(
        kind=LineLinkAttemptKind.MEMBER_LINK,
        token_hash=digest_opaque_token("expired"),
        group_id=group.id,
        group_member_id=member.id,
        expected_line_user_id="U_SECRET",
        line_link_token="link-secret",
        expires_at=NOW,
    )
    active = LineLinkAttempt(
        kind=LineLinkAttemptKind.MEMBER_LINK,
        token_hash=digest_opaque_token("active"),
        group_id=group.id,
        group_member_id=member.id,
        line_link_token="active-link-token",
        expires_at=NOW + timedelta(seconds=1),
    )
    db_session.add_all([expired, active])
    db_session.flush()
    expired_id = expired.id

    assert cleanup_link_attempts(db_session, NOW) == 1

    assert db_session.get(LineLinkAttempt, expired_id) is None
    assert db_session.get(LineLinkAttempt, active.id) is active
    assert active.line_link_token == "active-link-token"


def test_retention_deletes_only_old_finished_events_and_preserves_unfinished(
    db_session: Session,
) -> None:
    before = NOW - timedelta(days=7)
    old_done = _event(
        db_session,
        "old-done",
        status=LineWebhookEventStatus.SUCCEEDED,
        created_at=before - timedelta(microseconds=1),
    )
    exact = _event(
        db_session,
        "exact-boundary",
        status=LineWebhookEventStatus.IGNORED,
        created_at=before,
    )
    pending = _event(
        db_session,
        "old-pending",
        status=LineWebhookEventStatus.PENDING,
        created_at=before - timedelta(days=1),
    )
    processing = _event(
        db_session,
        "old-processing",
        status=LineWebhookEventStatus.PROCESSING,
        created_at=before - timedelta(days=1),
    )
    recent = _event(
        db_session,
        "recent-done",
        status=LineWebhookEventStatus.FAILED,
        created_at=before + timedelta(microseconds=1),
    )
    old_done.processed_at = before - timedelta(microseconds=1)
    exact.processed_at = before
    recent.processed_at = NOW

    assert cleanup_line_events(db_session, before) == 1

    assert db_session.get(LineWebhookEvent, old_done.id) is None
    assert db_session.get(LineWebhookEvent, exact.id) is exact
    assert db_session.get(LineWebhookEvent, pending.id) is pending
    assert db_session.get(LineWebhookEvent, processing.id) is processing
    assert db_session.get(LineWebhookEvent, recent.id) is recent


def test_retention_starts_when_delayed_event_finishes(db_session: Session) -> None:
    before = NOW - timedelta(days=7)
    delayed = _event(
        db_session,
        "delayed-but-recently-finished",
        status=LineWebhookEventStatus.SUCCEEDED,
        created_at=before - timedelta(days=30),
    )
    delayed.processed_at = NOW

    assert cleanup_line_events(db_session, before) == 0
    assert db_session.get(LineWebhookEvent, delayed.id) is delayed


def _worker_dependencies():
    settings = Settings(_env_file=None)
    return (
        settings,
        LineMessagingClient("unused"),
        OllamaOrderIntentClient(
            settings.ollama_base_url,
            settings.order_intent_model,
            settings.order_intent_timeout_seconds,
        ),
    )


def _committed_worker_event(event_id: str) -> int:
    with Session(engine) as setup:
        row = _event(setup, event_id)
        row.next_attempt_at = NOW - timedelta(days=1)
        setup.commit()
        return row.id


def _delete_worker_event(row_id: int) -> None:
    with Session(engine) as cleanup:
        cleanup.execute(
            delete(PendingOrderAction).where(
                PendingOrderAction.webhook_event_id == row_id
            )
        )
        cleanup.execute(delete(LineWebhookEvent).where(LineWebhookEvent.id == row_id))
        cleanup.commit()


@pytest.mark.anyio
async def test_run_once_uses_claim_process_finish_sessions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row_id = _committed_worker_event("run-once-boundaries")
    settings, line_client, intent_client = _worker_dependencies()
    session_count = 0

    def counting_factory() -> Session:
        nonlocal session_count
        session_count += 1
        return SessionLocal()

    async def ignore_event(*_args, **_kwargs) -> EventOutcome:
        return EventOutcome(LineWebhookEventStatus.IGNORED, terminal_code="unbound")

    monkeypatch.setattr(worker_module, "process_line_event", ignore_event)

    try:
        assert await run_once(
            settings,
            line_client,
            intent_client,
            session_factory=counting_factory,
            now=NOW,
        )
        assert session_count == 3
        with Session(engine) as verify:
            row = verify.get(LineWebhookEvent, row_id)
            assert row is not None
            assert row.status is LineWebhookEventStatus.IGNORED
            assert row.last_error_code == "unbound"
            assert row.message_text is None
            assert row.processed_at == NOW
    finally:
        _delete_worker_event(row_id)


@pytest.mark.anyio
async def test_run_once_sanitizes_unexpected_failure_and_requeues(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    row_id = _committed_worker_event("run-once-unexpected")
    settings, line_client, intent_client = _worker_dependencies()

    async def explode(*_args, **_kwargs) -> EventOutcome:
        raise RuntimeError("RAW-SHOULD-NOT-LOG")

    monkeypatch.setattr(worker_module, "process_line_event", explode)
    try:
        assert await run_once(
            settings,
            line_client,
            intent_client,
            now=NOW,
        )
        with Session(engine) as verify:
            row = verify.get(LineWebhookEvent, row_id)
            assert row is not None
            assert row.status is LineWebhookEventStatus.PENDING
            assert row.last_error_code == "worker_unexpected"
            assert row.next_attempt_at == NOW + timedelta(seconds=5)
            assert row.message_text is not None
        assert "RAW-SHOULD-NOT-LOG" not in caplog.text
        assert "run-once-unexpected" not in caplog.text
    finally:
        _delete_worker_event(row_id)


@pytest.mark.anyio
async def test_run_once_cancellation_leaves_event_for_stale_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row_id = _committed_worker_event("run-once-cancelled")
    settings, line_client, intent_client = _worker_dependencies()

    async def cancel(*_args, **_kwargs) -> EventOutcome:
        raise asyncio.CancelledError

    monkeypatch.setattr(worker_module, "process_line_event", cancel)
    try:
        with pytest.raises(asyncio.CancelledError):
            await run_once(settings, line_client, intent_client, now=NOW)
        with Session(engine) as verify:
            row = verify.get(LineWebhookEvent, row_id)
            assert row is not None
            assert row.status is LineWebhookEventStatus.PROCESSING
            assert row.processing_started_at == NOW
    finally:
        _delete_worker_event(row_id)


@pytest.mark.anyio
async def test_main_retries_transient_database_errors_with_bounded_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0
    sleeps: list[float] = []

    async def failing_run_once(*_args, **_kwargs) -> bool:
        nonlocal attempts
        attempts += 1
        if attempts <= 7:
            raise SQLAlchemyError("sensitive database detail")
        raise asyncio.CancelledError

    async def capture_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(worker_module, "run_once", failing_run_once)
    monkeypatch.setattr(worker_module.asyncio, "sleep", capture_sleep)

    with pytest.raises(asyncio.CancelledError):
        await worker_module.main()

    assert sleeps == [1, 2, 4, 8, 16, 30, 30]
