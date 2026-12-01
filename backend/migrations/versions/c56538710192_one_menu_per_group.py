"""one menu per group

Revision ID: c56538710192
Revises: 376030da5b61
Create Date: 2026-09-23 17:05:00.000000

一個團只能有一份菜單。

為什麼要在資料庫層擋：沒有這條約束的話，「團員該看哪一份菜單」就變成一個
沒有答案的問題——而那個問題不會在建立時爆，會等到團員點餐看到兩份菜單時才爆。

團長想重來的做法是「退回草稿」或「刪掉重建」，不是再開一份
（見 app/services/menu_service.py 與 app/routers/menus.py）。

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c56538710192"
down_revision: str | Sequence[str] | None = "376030da5b61"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _abort_if_duplicates_exist() -> None:
    """有團擁有多份菜單就先停下來，列出是哪幾個團。

    ⚠️ 刻意不自動刪除——刪掉哪一份是有後果的決定（那份菜單的品項若已被
    訂單參照，刪了會留下孤兒資料），不該由 migration 替人做。
    理由與做法同 migration 376030da5b61。
    """
    conn = op.get_bind()
    duplicates = conn.exec_driver_sql(
        "SELECT group_id, count(*) FROM menu GROUP BY group_id HAVING count(*) > 1"
    ).fetchall()

    if not duplicates:
        return

    lines = ["無法加上唯一約束，因為有團擁有超過一份菜單："]
    for group_id, count in duplicates:
        lines.append(f"  團 {group_id} 有 {count} 份菜單")
    lines.append("")
    lines.append("請先人工決定要保留哪一份再重跑。查看方式：")
    lines.append("  SELECT id, status, source, created_at FROM menu")
    lines.append("   WHERE group_id = <團號> ORDER BY id;")

    raise RuntimeError("\n".join(lines))


def upgrade() -> None:
    """Upgrade schema."""
    _abort_if_duplicates_exist()
    op.create_unique_constraint("menu_one_per_group", "menu", ["group_id"])


def downgrade() -> None:
    """Downgrade schema."""
    # model 裡給了明確的 name=，而 naming_convention 的 "uq" 規則
    # （uq_%(table_name)s_%(column_0_name)s）不含 %(constraint_name)s，
    # 所以名稱不會被二次套用，直接用原名即可（同 migration 376030da5b61）
    op.drop_constraint("menu_one_per_group", "menu", type_="unique")
