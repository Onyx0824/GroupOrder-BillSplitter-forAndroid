"""User / Group / GroupMember 的模型測試。"""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from app.models.core import (
    Group,
    GroupMember,
    RemainderStrategy,
    RoleEnum,
    SplitMethod,
    User,
)
from app.services.auth_service import generate_invite_token
from tests.factories import make_group


def _make_group(db_session: Session) -> Group:
    """建一個最小可用的團，給其他測試當前置資料。"""
    return make_group(db_session, store_name="測試飲料店")


def test_user_round_trip(db_session: Session) -> None:
    """寫進去再讀回來，欄位內容要一致。"""
    user = User(email="leader@example.com", password_hash="hashed")
    db_session.add(user)
    db_session.flush()

    fetched = db_session.get(User, user.id)
    assert fetched is not None
    assert fetched.email == "leader@example.com"
    assert fetched.created_at is not None  # server_default=func.now() 應該自動填上


def test_group_split_rules_must_be_explicit(db_session: Session) -> None:
    """分攤方法與尾差規則都是必填，且沒有資料庫預設值。

    理由（AGENTS.md 第 5 節）：這兩個是「設定」不是常數，必須由建團流程明確指定，
    不能藏在資料庫預設值裡讓人以為「系統自己會處理」。
    """
    group = _make_group(db_session)
    assert group.split_method == SplitMethod.EQUAL
    assert group.remainder_strategy == RemainderStrategy.LEADER_ABSORBS

    # 不給值就該被擋下來。
    # invite_token 有給，是為了讓失敗的原因確定是「少了分攤規則」——
    # 不給的話這個測試會因為別的必填欄位而通過，看起來對但其實測錯東西
    incomplete = Group(
        name="沒設定分攤規則的團",
        store_name="測試店",
        cutoff_at=datetime(2026, 9, 17, 18, 0, tzinfo=ZoneInfo("Asia/Taipei")),
        invite_token=generate_invite_token(),
    )
    db_session.add(incomplete)
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_group_member_without_user_account(db_session: Session) -> None:
    """團員可以不綁帳號（問題定義 5.4.1），user_id 必須允許為空。"""
    group = _make_group(db_session)
    member = GroupMember(
        group_id=group.id,
        user_id=None,  # 這正是「免註冊就能點餐」的核心情境
        member_token_hash="hashed-token",
        role=RoleEnum.MEMBER,
        display_name="小明",
    )
    db_session.add(member)
    db_session.flush()

    fetched = db_session.get(GroupMember, member.id)
    assert fetched is not None
    assert fetched.user_id is None
    assert fetched.role == RoleEnum.MEMBER


def test_role_belongs_to_membership_not_user(db_session: Session) -> None:
    """同一個 user 在不同團可以有不同角色（物件設計 5.4.2）。"""
    user = User(email="ming@example.com", password_hash="hashed")
    db_session.add(user)
    group_a = _make_group(db_session)
    group_b = _make_group(db_session)
    db_session.flush()

    # 同一人：在 A 團是團長，在 B 團是團員
    db_session.add(
        GroupMember(
            group_id=group_a.id,
            user_id=user.id,
            role=RoleEnum.LEADER,
            display_name="小明",
        )
    )
    db_session.add(
        GroupMember(
            group_id=group_b.id,
            user_id=user.id,
            role=RoleEnum.MEMBER,
            display_name="小明",
        )
    )
    db_session.flush()

    roles = {
        m.group_id: m.role
        for m in db_session.query(GroupMember).filter_by(user_id=user.id).all()
    }
    assert roles[group_a.id] == RoleEnum.LEADER
    assert roles[group_b.id] == RoleEnum.MEMBER


def test_invalid_role_is_rejected(db_session: Session) -> None:
    """塞一個不在 enum 裡的角色要被擋下來。

    這是「選 Enum 而不是裸 String」真正的意義所在——沒有這個測試，
    等於沒有驗證過那個設計決策有沒有發揮作用。
    """
    group = _make_group(db_session)
    member = GroupMember(
        group_id=group.id,
        role="NOT_A_ROLE",  # type: ignore[arg-type]  # 故意塞非法值
        display_name="亂填的人",
    )
    db_session.add(member)
    with pytest.raises(StatementError):
        db_session.flush()
