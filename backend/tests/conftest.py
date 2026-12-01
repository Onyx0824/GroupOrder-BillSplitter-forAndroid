"""測試共用設定。

設計重點：測試跑在「真的被 migration 建出來的 schema」上，不是 Base.metadata.create_all()
建出來的。原因是後者只會建缺少的表、不會套用 migration 裡才有的約束，兩者長期會漂移，
而漂移的方向正好是「本機測試過了，正式環境卻壞掉」這種最難查的問題。
"""

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import engine, get_db
from app.main import app

# 專案根目錄（tests/ 的上一層），用絕對路徑才不會受 pytest 從哪裡啟動影響
PROJECT_ROOT = Path(__file__).resolve().parents[1]

#: 探測資料庫時的連線逾時秒數。
#: 這個值刻意設得很短——它的用途只是「回答資料庫在不在」，不是真的要連上做事。
#: 資料庫沒開的時候，作業系統預設的 TCP 逾時是十幾秒起跳，
#: 乘上測試數量就會變成好幾分鐘的空等。
DB_PROBE_TIMEOUT_SECONDS = 2

_DB_UNAVAILABLE_MESSAGE = """
⚠️ 連不到資料庫，需要資料庫的測試全部略過（純邏輯測試不受影響）。

最常見的原因是 Docker Desktop 沒有啟動。解法：

  1. 開啟 Docker Desktop，等左下角的鯨魚圖示變成綠色
  2. docker compose up -d db
  3. 重新跑測試

若 Docker 已經開著卻還是連不上，檢查 .env 的 DATABASE_URL：
本機直連資料庫要用 port 5433（不是 5432），見 README 快速開始。
"""


@pytest.fixture(scope="session")
def _database_available() -> None:
    """先確認資料庫連得上，連不上就用看得懂的訊息略過，而不是讓測試逾時。

    **為什麼需要這一層**（2026-09-23 新增）：在此之前，Docker 沒開的時候
    40 個測試會各自等一次 TCP 逾時，總共花掉快 5 分鐘，最後吐出
    `sqlalchemy.exc.OperationalError` ——訊息裡完全看不出「Docker 沒開」
    這個真正的原因。實際上已經誤導過兩次。

    改成先探測一次（session 範圍，只跑一次），連不上就 skip。
    skip 與 fail 的差別在這裡很重要：**「環境沒準備好」不等於「程式碼壞了」**，
    用 fail 表示會讓人以為自己改壞了東西。
    """
    settings = get_settings()
    # 用一個臨時 engine 探測，不動正式的 engine——
    # 正式 engine 的逾時設定屬於部署決策，不該被測試需求綁架
    probe = create_engine(
        settings.database_url,
        connect_args={"connect_timeout": DB_PROBE_TIMEOUT_SECONDS},
    )
    try:
        with probe.connect():
            pass  # 連得上就夠了，不需要做任何事
    except OperationalError as exc:
        # ⚠️ CI 上「略過」是危險的：資料庫若因為設定錯誤而連不上，
        # 一半的測試會被靜靜跳過，CI 卻照樣顯示綠燈——等於什麼都沒測到。
        # 所以 CI 設 REQUIRE_DATABASE=1，讓同樣的情況變成明確的失敗。
        # 本機不設這個變數，維持「Docker 沒開就略過」的方便性
        if os.environ.get("REQUIRE_DATABASE") == "1":
            raise RuntimeError(
                "REQUIRE_DATABASE=1 但連不到資料庫。"
                "在 CI 上這代表資料庫設定壞了，不能當成可略過的情況。"
            ) from exc
        pytest.skip(_DB_UNAVAILABLE_MESSAGE)
    finally:
        probe.dispose()  # 探測用的連線池要收掉，不留著佔資源


@pytest.fixture(scope="session")
def _migrated_database(_database_available: None) -> None:
    """整個測試 session 開始前，先確保資料庫已經套用到最新的 migration。

    alembic upgrade head 是冪等的：已經在 head 就什麼都不做，所以重複跑沒有副作用。

    ⚠️ **刻意不用 `autouse=True`**（2026-09-22 改）。原本設成 autouse 時，
    連 `app/services/` 那些完全不碰資料庫的純邏輯測試也會先卡在連線上——
    Docker 沒開的時候，`pytest tests/test_auth_service.py` 不會報「連不到資料庫」，
    而是**無聲地卡住好幾分鐘**（psycopg 在等 TCP 逾時），看起來像測試寫爛了。

    改成只有真的要用資料庫的測試（透過 `db_session`）才會觸發，
    純邏輯測試就能在沒有 Docker 的情況下秒跑完——這正是 AGENTS.md 3.4
    把商業邏輯放在 service 層的目的：測試不該需要啟動整套基礎設施。
    """
    alembic_cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    command.upgrade(alembic_cfg, "head")


@pytest.fixture
def db_session(_migrated_database: None) -> Generator[Session, None, None]:
    """每個測試一條交易，結束就 rollback——測試之間不會互相污染資料。

    參數 `_migrated_database` 是宣告依賴：要用資料庫的測試，
    才會連帶把 migration 跑起來。
    """
    connection = engine.connect()  # 開一條實體連線
    transaction = connection.begin()  # 在這條連線上開交易
    session = Session(
        bind=connection,
        # ⚠️ 這個參數是 API 測試能夠回滾的關鍵。
        # API 端點裡有 db.commit()，預設情況下那個 commit 會把外層交易也一起送出去，
        # 資料就真的寫進資料庫了，測試之間開始互相污染。
        # "create_savepoint" 讓 Session 在外層交易裡開一個 SAVEPOINT，
        # 端點的 commit 變成「釋放 savepoint」而不是「送出外層交易」——
        # 端點的程式碼一個字都不用改，測試結束照樣整包回滾。
        join_transaction_mode="create_savepoint",
    )
    try:
        yield session
    finally:
        session.close()
        # 測試中若發生錯誤，SQLAlchemy 可能已經自己回滾過了，
        # 這時再 rollback 一次會噴 SAWarning，所以先確認交易還活著
        if transaction.is_active:
            transaction.rollback()  # 寫進去的資料一律回滾，測試之間不互相污染
        connection.close()


@pytest.fixture
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """能發真實 HTTP 請求的測試客戶端，且跟 db_session 共用同一條交易。

    `dependency_overrides` 是 FastAPI 提供的替換機制：把正式的 `get_db`
    換成「回傳測試用的 session」，這樣端點裡寫進去的資料，
    測試結束時會跟著一起回滾。

    **為什麼 API 這層一定要用真的 HTTP 測**：cookie 是不是 httpOnly、
    有沒有設 SameSite、狀態碼是 401 還是 403——這些東西只存在於
    HTTP 回應裡，直接呼叫 Python 函式完全驗證不到。
    """

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    # TestClient 不會真的開 port 或起伺服器，它直接把請求送進 app，
    # 所以測試跑得跟一般單元測試一樣快
    with TestClient(app) as test_client:
        yield test_client
    # 用完一定要清掉，否則會影響到後面的測試（FastAPI 的 app 是全域物件）
    app.dependency_overrides.clear()
