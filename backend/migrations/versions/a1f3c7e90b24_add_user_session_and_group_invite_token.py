"""add user_session table and group invite token

Revision ID: a1f3c7e90b24
Revises: 38116cb9b5d2
Create Date: 2026-09-22 22:40:00.000000

對應 docs/adr/0007-authentication-mechanism.md：
- 新增 user_session 表，存團長登入後的 session（不用 JWT，理由見 ADR 3.2）
- group_ 表新增 invite_token，讓邀請連結不是可以直接猜的流水號（ADR 3.4）

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1f3c7e90b24"
down_revision: str | Sequence[str] | None = "38116cb9b5d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "user_session",
        # 主鍵就是 cookie 裡的值，不另外開流水號
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user_.id"], name=op.f("fk_user_session_user_id_user_")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_session")),
    )

    # invite_token 是三步驟加上去的，不是一步 NOT NULL——
    # 既有的團沒有這個值，直接宣告 NOT NULL 會讓 migration 在有資料的資料庫上失敗。
    # 這是加「必填欄位到既有表」的標準做法，值得記住：
    #   1. 先加成可為空
    #   2. 回填每一列（這裡用隨機值，因為每個團的邀請碼必須不同）
    #   3. 再改成 NOT NULL
    op.add_column(
        "group_", sa.Column("invite_token", sa.String(length=32), nullable=True)
    )

    # 回填：用 Postgres 內建的 md5(random()) 產生每列不同的值。
    # ⚠️ 這裡刻意不用 Python 產生——Python 端產生要先把所有列讀出來再逐列 UPDATE，
    # 資料一多就很慢；而且這批值只是佔位用的，既有的開發資料本來就沒有真實邀請碼。
    # 正式使用的邀請碼一律由 app/services/auth_service.generate_invite_token() 產生。
    op.execute(
        "UPDATE group_ SET invite_token = substr(md5(random()::text), 1, 32) "
        "WHERE invite_token IS NULL"
    )

    op.alter_column("group_", "invite_token", nullable=False)
    op.create_unique_constraint(
        op.f("uq_group__invite_token"), "group_", ["invite_token"]
    )


def downgrade() -> None:
    """Downgrade schema."""
    # ⚠️ 用 op.f() 包住約束名稱，否則 Base.metadata 的 naming_convention
    # 會再套一次規則，變成 uq_group__uq_group__invite_token 這種找不到的名字。
    # 這個坑只有真的跑 downgrade 才會發現（2026-09-17 已踩過一次）。
    op.drop_constraint(op.f("uq_group__invite_token"), "group_", type_="unique")
    op.drop_column("group_", "invite_token")
    op.drop_table("user_session")
