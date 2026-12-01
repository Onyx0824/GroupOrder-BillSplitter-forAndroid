"""add group_member uniqueness constraints

Revision ID: 376030da5b61
Revises: a1f3c7e90b24
Create Date: 2026-09-23 16:19:03.220208

修的是 2026-09-23 實際操作介面時發現的 bug：任何人點同一條邀請連結兩次，
就會變成兩個團員；團長點自己的連結，會變成「團長 ＋ 團員」兩筆資料。

後果不只是多一筆資料——拆帳按人頭平均分（BR-06），多出來的幽靈成員會真的
拿到一份帳單，而沒有人會付那筆錢，最後由團長自己吸收。
⚠️ 拆帳的核心不變式（Σ split = 實付總額）仍然成立，所以現有的 43 個測試
全部會過——錢只是被算在不存在的人頭上。

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "376030da5b61"
down_revision: str | Sequence[str] | None = "a1f3c7e90b24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _abort_if_duplicates_exist() -> None:
    """有重複資料就先停下來，並印出到底哪幾筆有問題。

    ⚠️ 刻意不自動刪除重複資料——刪哪一筆是有後果的決定（那個人的訂單會跟著孤立），
    不該由 migration 替人做。這裡的目標是把「加約束失敗」這件事，
    從一個看不懂的 IntegrityError 變成一份可以照著處理的清單。
    """
    conn = op.get_bind()

    duplicated_names = conn.exec_driver_sql(
        "SELECT group_id, display_name, count(*) FROM group_member "
        "GROUP BY group_id, display_name HAVING count(*) > 1"
    ).fetchall()

    duplicated_users = conn.exec_driver_sql(
        "SELECT group_id, user_id, count(*) FROM group_member "
        "WHERE user_id IS NOT NULL "
        "GROUP BY group_id, user_id HAVING count(*) > 1"
    ).fetchall()

    if not duplicated_names and not duplicated_users:
        return

    lines = ["無法加上唯一約束，因為資料庫裡已經有重複的團員資料："]
    for group_id, display_name, count in duplicated_names:
        lines.append(f"  團 {group_id} 裡有 {count} 個「{display_name}」")
    for group_id, user_id, count in duplicated_users:
        lines.append(f"  團 {group_id} 裡，帳號 {user_id} 有 {count} 筆成員資料")
    lines.append("")
    lines.append("請先人工決定要保留哪一筆再重跑。查看方式：")
    lines.append("  SELECT * FROM group_member WHERE group_id = <團號> ORDER BY id;")

    raise RuntimeError("\n".join(lines))


def upgrade() -> None:
    """Upgrade schema."""
    _abort_if_duplicates_exist()

    # 同一個團裡不能有兩個同名的人——顯示名稱是團員唯一的識別依據（他們沒有帳號）
    op.create_unique_constraint(
        "group_member_unique_display_name", "group_member", ["group_id", "display_name"]
    )
    # 同一個帳號在同一個團裡只能有一個身分。
    # Postgres 的唯一約束把 NULL 視為互不相同，所以不綁帳號的團員
    # （user_id = NULL）完全不受影響，這正是我們要的行為
    op.create_unique_constraint(
        "group_member_unique_user", "group_member", ["group_id", "user_id"]
    )


def downgrade() -> None:
    """Downgrade schema."""
    # 這兩個約束在 model 裡有明確的 name=，而 naming_convention 的 "uq" 規則
    # （uq_%(table_name)s_%(column_0_name)s）不含 %(constraint_name)s，
    # 所以名稱不會被二次套用——這裡直接用原名即可，不需要 op.f()。
    # ⚠️ 但 "ck" 規則含有 %(constraint_name)s，那類約束就必須用 op.f() 包，
    # 見 migration 38116cb9b5d2 的註解（2026-09-17 踩過的坑）
    op.drop_constraint("group_member_unique_user", "group_member", type_="unique")
    op.drop_constraint(
        "group_member_unique_display_name", "group_member", type_="unique"
    )
