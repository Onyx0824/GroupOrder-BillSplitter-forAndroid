"""HTTP contract tests for LINE binding endpoints."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, quote, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.line_accounts import prepare_member_link_push, start_member_link
from app.config import Settings, get_settings
from app.dependencies import MEMBER_TOKEN_HEADER
from app.main import app
from app.models.core import Group, GroupMember
from app.models.line import LineGroupBinding, LineLinkAttempt, LineMemberLink
from app.services.auth_service import utc_now

PASSWORD = "a-good-password"


def _settings(
    *,
    basic_id: str | None = "@food bot",
    public_base_url: str | None = "https://food.example",
) -> Settings:
    return Settings(
        line_bot_basic_id=basic_id,
        line_public_base_url=public_base_url,
    )


def _configure_line(
    *,
    basic_id: str | None = "@food bot",
    public_base_url: str | None = "https://food.example",
) -> None:
    app.dependency_overrides[get_settings] = lambda: _settings(
        basic_id=basic_id, public_base_url=public_base_url
    )


def _register(client: TestClient, email: str) -> None:
    response = client.post(
        "/api/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201, response.text


def _login(client: TestClient, email: str) -> None:
    response = client.post(
        "/api/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text


def _group(client: TestClient, name: str = "午餐團") -> dict[str, object]:
    response = client.post(
        "/api/groups",
        json={
            "name": name,
            "store_name": "便當店",
            "cutoff_at": (utc_now() + timedelta(hours=2)).isoformat(),
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _join(client: TestClient, group: dict[str, object], name: str) -> str:
    client.cookies.clear()
    response = client.post(
        f"/api/groups/invite/{group['invite_token']}/join",
        json={"display_name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()["member_token"]


def test_leader_starts_group_binding_without_leaking_line_ids(
    client: TestClient,
    db_session: Session,
) -> None:
    _configure_line()
    _register(client, "leader@example.com")
    group = _group(client)

    response = client.post(f"/api/groups/{group['id']}/line/group-binding")

    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"code", "command", "expires_at"}
    assert body["command"] == f"/綁定 {body['code']}"
    assert "line" not in response.text.lower()
    attempt = db_session.scalars(select(LineLinkAttempt)).one()
    assert body["code"] not in attempt.token_hash


@pytest.mark.parametrize("identity", ["anonymous", "member", "other_leader"])
def test_only_the_correct_leader_can_start_group_binding(
    client: TestClient, identity: str
) -> None:
    _configure_line()
    _register(client, "owner@example.com")
    group = _group(client)
    member_token = _join(client, group, "團員")

    if identity == "member":
        headers = {MEMBER_TOKEN_HEADER: member_token}
    elif identity == "other_leader":
        _register(client, "other@example.com")
        headers = {}
    else:
        headers = {}

    response = client.post(
        f"/api/groups/{group['id']}/line/group-binding", headers=headers
    )

    assert response.status_code == (404 if identity == "other_leader" else 401)


def test_correct_member_gets_percent_encoded_bot_deep_link(
    client: TestClient,
) -> None:
    _configure_line()
    _register(client, "leader@example.com")
    group = _group(client)
    member_token = _join(client, group, "團員")

    response = client.post(
        f"/api/groups/{group['id']}/line/member-link",
        headers={MEMBER_TOKEN_HEADER: member_token},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"code", "bot_url", "expires_at"}
    expected_text = quote(f"綁定 {body['code']}", safe="")
    assert body["bot_url"] == (
        "https://line.me/R/oaMessage/"
        f"{quote('@food bot', safe='')}/?text={expected_text}"
    )
    assert "line_user_id" not in response.text
    assert "group_id" not in response.text


def test_member_link_permission_matrix(client: TestClient) -> None:
    _configure_line()
    _register(client, "leader@example.com")
    first = _group(client, "第一團")
    second = _group(client, "第二團")
    first_token = _join(client, first, "第一團員")
    second_token = _join(client, second, "第二團員")

    anonymous = client.post(f"/api/groups/{first['id']}/line/member-link")
    wrong_group = client.post(
        f"/api/groups/{first['id']}/line/member-link",
        headers={MEMBER_TOKEN_HEADER: second_token},
    )
    correct = client.post(
        f"/api/groups/{first['id']}/line/member-link",
        headers={MEMBER_TOKEN_HEADER: first_token},
    )

    assert anonymous.status_code == 401
    assert wrong_group.status_code == 404
    assert correct.status_code == 201


def test_logged_in_user_actor_overrides_member_token(client: TestClient) -> None:
    _configure_line()
    _register(client, "first@example.com")
    first = _group(client, "第一團")
    member_token = _join(client, first, "第一團員")
    _register(client, "outsider@example.com")
    _group(client, "外部團")

    response = client.post(
        f"/api/groups/{first['id']}/line/member-link",
        headers={MEMBER_TOKEN_HEADER: member_token},
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    ("basic_id", "public_base_url"),
    [(None, "https://food.example"), ("@foodbot", None)],
)
def test_member_link_requires_all_public_line_settings(
    client: TestClient,
    basic_id: str | None,
    public_base_url: str | None,
) -> None:
    _configure_line(basic_id=basic_id, public_base_url=public_base_url)
    _register(client, "leader@example.com")
    group = _group(client)
    token = _join(client, group, "團員")

    response = client.post(
        f"/api/groups/{group['id']}/line/member-link",
        headers={MEMBER_TOKEN_HEADER: token},
    )

    assert response.status_code == 503


def test_group_and_member_delete_return_204_and_deactivate(
    client: TestClient,
    db_session: Session,
) -> None:
    _configure_line()
    _register(client, "leader@example.com")
    group_data = _group(client)
    group = db_session.get(Group, group_data["id"])
    assert group is not None
    leader_member = db_session.scalar(
        select(GroupMember).where(GroupMember.group_id == group.id)
    )
    assert leader_member is not None
    binding = LineGroupBinding(
        group_id=group.id,
        line_group_id="C-line-group",
        bound_by_user_id=leader_member.user_id,
        active=True,
        bound_at=utc_now(),
    )
    link = LineMemberLink(
        group_id=group.id,
        group_member_id=leader_member.id,
        line_user_id="U-line-user",
        linked_at=utc_now(),
    )
    db_session.add_all([binding, link])
    db_session.flush()

    group_response = client.delete(f"/api/groups/{group.id}/line/group-binding")
    member_response = client.delete(f"/api/groups/{group.id}/line/member-link")

    assert group_response.status_code == 204
    assert group_response.content == b""
    assert member_response.status_code == 204
    assert member_response.content == b""
    db_session.refresh(binding)
    db_session.refresh(link)
    assert binding.active is False
    assert binding.unbound_at is not None
    assert link.unlinked_at is not None


def test_delete_endpoints_enforce_leader_and_member_ownership(
    client: TestClient,
) -> None:
    _configure_line()
    _register(client, "owner@example.com")
    first = _group(client, "第一團")
    second = _group(client, "第二團")
    first_token = _join(client, first, "第一團員")
    second_token = _join(client, second, "第二團員")

    anonymous_group = client.delete(f"/api/groups/{first['id']}/line/group-binding")
    member_group = client.delete(
        f"/api/groups/{first['id']}/line/group-binding",
        headers={MEMBER_TOKEN_HEADER: first_token},
    )
    anonymous_member = client.delete(f"/api/groups/{first['id']}/line/member-link")
    wrong_member = client.delete(
        f"/api/groups/{first['id']}/line/member-link",
        headers={MEMBER_TOKEN_HEADER: second_token},
    )

    assert anonymous_group.status_code == 401
    assert member_group.status_code == 401
    assert anonymous_member.status_code == 401
    assert wrong_member.status_code == 404


def test_other_logged_in_leader_cannot_delete_foreign_links(
    client: TestClient,
) -> None:
    _configure_line()
    _register(client, "owner@example.com")
    group = _group(client)
    member_token = _join(client, group, "團員")
    _register(client, "outsider@example.com")
    _group(client, "外部團")

    group_response = client.delete(f"/api/groups/{group['id']}/line/group-binding")
    member_response = client.delete(
        f"/api/groups/{group['id']}/line/member-link",
        headers={MEMBER_TOKEN_HEADER: member_token},
    )

    assert group_response.status_code == 404
    assert member_response.status_code == 404


def test_account_link_redirect_is_307_with_expected_query(
    client: TestClient,
    db_session: Session,
) -> None:
    _configure_line()
    _register(client, "leader@example.com")
    group_data = _group(client)
    group = db_session.get(Group, group_data["id"])
    assert group is not None
    member = db_session.scalar(
        select(GroupMember).where(GroupMember.group_id == group.id)
    )
    assert member is not None
    now = datetime.now(UTC)
    issued = start_member_link(db_session, group, member, now)
    prepared = prepare_member_link_push(
        db_session, issued.code, "U-line-user", "line-link-token", now
    )

    response = client.get(
        "/api/integrations/line/account-link",
        params={
            "attempt_token": prepared.attempt_token,
        },
        follow_redirects=False,
    )

    assert response.status_code == 307
    location = response.headers["location"]
    parsed = urlparse(location)
    query = parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "access.line.me"
    assert parsed.path == "/dialog/bot/accountLink"
    assert query["linkToken"] == ["line-link-token"]
    assert len(query["nonce"][0]) >= 22
    attempt = db_session.scalars(
        select(LineLinkAttempt).where(LineLinkAttempt.group_id == group.id)
    ).one()
    assert attempt.nonce_hash is not None
    assert query["nonce"][0] not in repr(attempt.__dict__)
