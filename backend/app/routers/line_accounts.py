"""HTTP entry points for LINE group and member account linking."""

from typing import Annotated, NoReturn
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import RedirectResponse

from app.application import line_accounts
from app.config import Settings, get_settings
from app.dependencies import (
    DbSession,
    ensure_not_settled,
    get_current_actor,
    get_group_or_404,
    require_membership,
    require_unsettled_group_leader,
    require_user,
)
from app.models.core import Group, User
from app.schemas.auth import ActorRead
from app.schemas.line import LineGroupBindingStartRead, LineMemberLinkStartRead
from app.services import auth_service
from app.services.line_binding_service import LineBindingRuleError

router = APIRouter(tags=["line-accounts"])

UnsettledLeaderGroup = Annotated[Group, Depends(require_unsettled_group_leader)]
CurrentUser = Annotated[User, Depends(require_user)]
CurrentActor = Annotated[ActorRead, Depends(get_current_actor)]
UrlGroup = Annotated[Group, Depends(get_group_or_404)]
LineSettings = Annotated[Settings, Depends(get_settings)]

_MESSAGES = {
    "group_settled": "這個團已經結案了，不能再變更",
    "member_group_mismatch": "找不到這個團",
    "group_already_bound": "這個團已經綁定 LINE 群組",
    "line_group_already_bound": "這個 LINE 群組已綁定其他團",
    "member_already_linked": "這個團員已綁定其他 LINE 帳號",
    "line_user_already_linked": "這個 LINE 帳號已綁定團內其他成員",
    "already_used": "這個連結已經使用過",
    "expired": "這個連結已經過期",
    "already_redirected": "這個連結已經使用過",
    "line_user_mismatch": "LINE 帳號與連結對象不符",
}


def _raise_domain(
    error: LineBindingRuleError, *, public_token: bool = False
) -> NoReturn:
    hidden_codes = {
        "invalid_token",
        "invalid_nonce",
        "wrong_kind",
        "group_missing",
        "binding_actor_missing",
        "link_not_prepared",
    }
    if public_token and error.code in hidden_codes:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到連結")
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=_MESSAGES.get(error.code, "無法完成 LINE 綁定"),
    )


def _require_line_member_settings(settings: Settings) -> tuple[str, str]:
    if not settings.line_bot_basic_id or not settings.line_public_base_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="LINE 帳號綁定尚未設定完成",
        )
    return settings.line_bot_basic_id, settings.line_public_base_url


@router.post(
    "/api/groups/{group_id}/line/group-binding",
    response_model=LineGroupBindingStartRead,
    status_code=status.HTTP_201_CREATED,
)
def start_group_binding(
    db: DbSession,
    group: UnsettledLeaderGroup,
    user: CurrentUser,
) -> LineGroupBindingStartRead:
    try:
        issued = line_accounts.start_group_binding(
            db, group, user, auth_service.utc_now()
        )
    except LineBindingRuleError as error:
        _raise_domain(error)
    db.commit()
    return LineGroupBindingStartRead(
        code=issued.code,
        command=f"/綁定 {issued.code}",
        expires_at=issued.expires_at,
    )


@router.delete(
    "/api/groups/{group_id}/line/group-binding",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_group_binding(db: DbSession, group: UnsettledLeaderGroup) -> Response:
    line_accounts.unlink_group(db, group, auth_service.utc_now())
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/api/groups/{group_id}/line/member-link",
    response_model=LineMemberLinkStartRead,
    status_code=status.HTTP_201_CREATED,
)
def start_member_link(
    db: DbSession,
    group: UrlGroup,
    actor: CurrentActor,
    settings: LineSettings,
) -> LineMemberLinkStartRead:
    member = require_membership(db, actor, group)
    ensure_not_settled(group)
    basic_id, _public_base_url = _require_line_member_settings(settings)
    try:
        issued = line_accounts.start_member_link(
            db, group, member, auth_service.utc_now()
        )
    except LineBindingRuleError as error:
        _raise_domain(error)
    db.commit()
    bot_url = (
        f"https://line.me/R/oaMessage/{quote(basic_id, safe='')}/"
        f"?text={quote(f'綁定 {issued.code}', safe='')}"
    )
    return LineMemberLinkStartRead(
        code=issued.code,
        bot_url=bot_url,
        expires_at=issued.expires_at,
    )


@router.delete(
    "/api/groups/{group_id}/line/member-link",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_member_link(
    db: DbSession,
    group: UrlGroup,
    actor: CurrentActor,
) -> Response:
    member = require_membership(db, actor, group)
    try:
        line_accounts.unlink_member(db, group, member, auth_service.utc_now())
    except LineBindingRuleError as error:
        _raise_domain(error)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/integrations/line/account-link")
def account_link_redirect(
    db: DbSession,
    attempt_token: str,
) -> RedirectResponse:
    try:
        redirect_url = line_accounts.build_account_link_redirect(
            db,
            attempt_token,
            auth_service.utc_now(),
        )
    except LineBindingRuleError as error:
        _raise_domain(error, public_token=True)
    db.commit()
    return RedirectResponse(
        redirect_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT
    )
