"""API 的輸入／輸出型別（Pydantic v2）。

**這一層為什麼獨立存在**：`app/models/` 是「資料庫裡長什麼樣」，
這裡是「API 對外長什麼樣」，兩者刻意不共用。

最直接的理由是 `User` 有 `password_hash` 欄位——如果直接把 model 當成回應格式，
密碼雜湊就會被送到瀏覽器。分開之後，沒寫進 schema 的欄位就出不去，
這是**結構上的保護**，不是靠記得。

另一個理由是 AGENTS.md 3.5：前端型別從 FastAPI 的 OpenAPI schema 自動產生，
而 OpenAPI 讀的就是這裡的定義。這些類別的命名會直接變成前端的型別名稱。
"""
