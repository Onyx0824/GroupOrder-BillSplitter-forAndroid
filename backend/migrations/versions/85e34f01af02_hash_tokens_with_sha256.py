"""hash tokens with sha256

對應 ADR-0011（修正 ADR-0007 §3.3）。

## 做三件事

1. **幫 `group_member.member_token_hash` 建唯一索引**。
   身分判斷改成「拿 token 的 SHA-256 直接查一次」，沒有索引的話
   每次查詢還是要掃整張表
2. **把 `user_session.id` 從原值換算成 SHA-256**。
   改版前這裡存的是 cookie 的原值（明文）。原值可以直接在資料庫裡算出雜湊，
   所以**已登入的團長不會被登出**——他 cookie 裡的原值，新程式碼雜湊之後
   剛好對得上這裡換算出來的值
3. 團員 token **不在這裡處理**。改版前存的是 Argon2 雜湊，算不回原值，
   所以沒辦法換算。改在程式碼裡做過渡：舊格式還認得，團員下次使用時自動升級
   （見 `app/dependencies.py` 的 `get_current_member`）

## ⚠️ Python 與 Postgres 算出來的雜湊必須一模一樣

程式碼用 `hashlib.sha256(token.encode("utf-8")).hexdigest()`，
這裡用 `encode(sha256(convert_to(id, 'UTF8')), 'hex')`。
兩者都是「UTF-8 位元組 → SHA-256 → 小寫十六進位」，已實際比對過結果一致。
任何一邊改了（例如改成大寫、改用 base64），所有團長都會被登出。

Revision ID: 85e34f01af02
Revises: 939859cac436
Create Date: 2026-09-27 14:40:01.538694

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "85e34f01af02"
down_revision: str | Sequence[str] | None = "939859cac436"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _abort_if_duplicate_token_hashes() -> None:
    """建唯一索引前先確認沒有重複，有的話講清楚是哪幾列。

    照本專案的慣例（見 migration 376030da5b61）：與其讓 Postgres 丟出一個
    看不懂的 IntegrityError，不如先查、用人話說明。

    📌 實際上不可能重複——舊格式是加了隨機鹽的 Argon2，新格式是 256 bits 亂數的
    SHA-256。但「不可能」是推論，檢查一次的成本只有一個查詢。
    """
    conn = op.get_bind()
    dupes = conn.execute(
        sa.text(
            "SELECT member_token_hash, count(*) FROM group_member "
            "WHERE member_token_hash IS NOT NULL "
            "GROUP BY member_token_hash HAVING count(*) > 1"
        )
    ).all()
    if dupes:
        raise RuntimeError(
            f"group_member.member_token_hash 有 {len(dupes)} 組重複值，"
            "無法建立唯一索引。請先查明是哪幾位團員、為什麼 token 雜湊相同。"
        )


def upgrade() -> None:
    """Upgrade schema."""
    _abort_if_duplicate_token_hashes()

    op.create_index(
        op.f("ix_group_member_member_token_hash"),
        "group_member",
        ["member_token_hash"],
        unique=True,
    )

    # 既有的 session 換算成雜湊，團長不會因為這次改版被登出。
    # user_session.id 沒有被任何外鍵參照，直接改主鍵是安全的
    op.execute(
        "UPDATE user_session SET id = encode(sha256(convert_to(id, 'UTF8')), 'hex')"
    )


def downgrade() -> None:
    """Downgrade schema.

    ⚠️ **downgrade 會讓所有人都要重新登入／重新加入**，這是無法避免的：

    - session：雜湊算不回原值，舊程式碼拿 cookie 原值去查會永遠對不上。
      所以直接刪掉，團長重新登入即可
    - 團員：已經升級成 SHA-256 的團員，舊程式碼只認得 Argon2，
      他們會變成無法驗證身分。這裡**不處理**——沒有原值就沒辦法換回 Argon2。
      真的需要 downgrade 時，那些團員得請團長重發邀請連結
    """
    op.execute("DELETE FROM user_session")
    op.drop_index(op.f("ix_group_member_member_token_hash"), table_name="group_member")
