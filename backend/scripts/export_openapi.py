"""把後端的 OpenAPI 規格輸出成 frontend/openapi.json。

這是 AGENTS.md 3.5「前後端型別必須自動同步」的第一步：

    後端的 Pydantic schema
        ↓  這個腳本
    frontend/openapi.json
        ↓  npm run gen:api（openapi-typescript）
    frontend/src/api/schema.d.ts
        ↓  TypeScript 編譯
    後端改了欄位 → 前端當場編譯失敗

⚠️ **不要手動編輯 openapi.json 或 schema.d.ts**，它們都是產生出來的。
改了也沒用——下次重新產生就被蓋掉，而且 CI 會因為「產生結果跟 commit 的不一致」
而失敗。要改欄位請改 `app/schemas/`。

用法（在專案根目錄）：

    python scripts/export_openapi.py
"""

import json
import sys
from pathlib import Path

# 這個檔案在 backend/scripts/ 底下，往上一層是 backend/，
# 再往上一層才是 repo 根目錄（2026-09-23 搬家後的層級）
BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent

# ⚠️ 這三行不能省。Python 執行腳本時，加進搜尋路徑的是「腳本所在的資料夾」
# （也就是 scripts/），不是你執行指令時所在的資料夾——所以 `import app` 會失敗，
# 錯誤訊息是 `ModuleNotFoundError: No module named 'app'`，看起來像沒裝好套件。
#
# 這跟 2026-09-17 那次 CI 紅燈是同一類問題（`pytest` vs `python -m pytest`）：
# **同一份程式碼，用不同方式執行，搜尋路徑就不一樣**。
# 在腳本裡自己補上專案根目錄，不管從哪裡執行都能動。
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# 這行 import 必須放在調整 sys.path 之後，不能移到檔案最上面
from app.main import app

# 輸出到 frontend/，它跟 backend/ 是兄弟資料夾
OUTPUT_PATH = REPO_ROOT / "frontend" / "openapi.json"


def main() -> None:
    spec = app.openapi()
    # ensure_ascii=False：讓中文的 description 以原樣存進去而不是 \uXXXX，
    # 這樣 git diff 看得懂改了什麼。
    # indent=2＋結尾換行：跟 openapi-typescript 的慣例一致，
    # 也讓 CI 的「有沒有差異」比較是穩定的
    OUTPUT_PATH.write_text(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"已輸出 {OUTPUT_PATH.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
