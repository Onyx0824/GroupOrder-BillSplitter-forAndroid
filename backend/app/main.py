from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routers import (
    auth,
    billing,
    groups,
    line_accounts,
    line_webhook,
    menus,
    orders,
    payments,
)

app = FastAPI(title="GroupOrder-BillSplitter")

settings = get_settings()

# CORS：瀏覽器的同源政策預設會擋掉「從 A 網站發往 B 網站」的請求。
# 前端跑 5173、後端跑 8000，在瀏覽器眼中是不同來源，所以必須明確放行
# （ADR-0006 採用前後端分離的必然成本）。
#
# ⚠️ allow_origins 一定要列出具體網址，不能寫 ["*"]——
# 因為 allow_credentials=True（要讓 cookie 跟著請求走）時，
# 瀏覽器規格明文禁止搭配萬用字元，會整個失效。
# 而且放行任何來源等於任何網站都能用使用者的登入狀態發請求。
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,  # 沒有這行，httpOnly cookie 不會跨來源送出
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(groups.router)
app.include_router(menus.router)
app.include_router(orders.router)
app.include_router(billing.router)
app.include_router(payments.router)
app.include_router(line_accounts.router)
app.include_router(line_webhook.router)


@app.get("/health")
def health() -> dict[str, str]:
    """存活檢查，故意不碰資料庫，CI 不需要真的 Postgres。"""
    return {"status": "ok"}
