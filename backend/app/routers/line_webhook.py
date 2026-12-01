"""Authenticate LINE webhook requests and persist minimal inbox events."""

import json
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.exc import IntegrityError

from app.config import Settings, get_settings
from app.dependencies import DbSession
from app.models.line import LineWebhookEvent, LineWebhookEventStatus
from app.services.line_webhook_service import (
    InboxEventInput,
    extract_inbox_events,
    verify_signature,
)

router = APIRouter(prefix="/api/integrations/line", tags=["line"])
_DUPLICATE_EVENT_CONSTRAINT = "line_webhook_event_unique_provider_id"


def _is_duplicate_event_error(exc: IntegrityError) -> bool:
    diagnostic = getattr(exc.orig, "diag", None)
    return getattr(diagnostic, "constraint_name", None) == _DUPLICATE_EVENT_CONSTRAINT


def _to_model(event: InboxEventInput) -> LineWebhookEvent:
    ignored = event.ignored
    return LineWebhookEvent(
        webhook_event_id=event.webhook_event_id,
        event_type=event.event_type,
        source_type=event.source_type,
        line_group_id=event.line_group_id,
        line_user_id=event.line_user_id,
        reply_token=event.reply_token,
        message_text=event.message_text,
        postback_data=event.postback_data,
        occurred_at=event.occurred_at,
        is_redelivery=event.is_redelivery,
        status=(
            LineWebhookEventStatus.IGNORED
            if ignored
            else LineWebhookEventStatus.PENDING
        ),
        processed_at=datetime.now(UTC) if ignored else None,
    )


@router.post("/webhook")
async def receive_webhook(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    db: DbSession,
    x_line_signature: Annotated[str | None, Header(alias="X-Line-Signature")] = None,
) -> dict[str, str]:
    """Verify exact bytes, de-duplicate events and commit the inbox batch."""
    if not settings.line_channel_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="LINE webhook 尚未設定",
        )

    body = await request.body()
    if not x_line_signature or not verify_signature(
        body, x_line_signature, settings.line_channel_secret
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="無效的 LINE webhook 簽章",
        )

    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="無效的 JSON",
        ) from exc

    for event in extract_inbox_events(payload):
        try:
            with db.begin_nested():
                db.add(_to_model(event))
                db.flush()
        except IntegrityError as exc:
            if not _is_duplicate_event_error(exc):
                raise

    db.commit()

    return {"status": "ok"}
