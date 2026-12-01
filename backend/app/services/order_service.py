"""訂單狀態機與點餐規則（BR-03、BR-04、UC-06、UC-07）。

純邏輯層，不碰資料庫也不碰 HTTP（AGENTS.md 3.4、NFR-03）。

**這一層守的是 BR-04 的狀態轉換表**。把它寫成一張明確的表而不是散落在
各個 if 判斷裡，理由是：狀態機的錯誤通常不是「寫錯某一條」，而是
「漏了某一條沒想到」——表格看得出缺口，散落的 if 看不出來。
"""

from app.models.order import OrderStatus

#: BR-04 允許的狀態轉換。key 是目前狀態，value 是可以轉去哪些狀態。
#:
#: ⚠️ `LOCKED` 與 `CANCELLED` 是**終態**，不能再轉去任何地方——
#: 連團長都不能把 `LOCKED` 改回 `DRAFT`（BR-03 明文規定
#: 「團長亦無權在截止後解鎖」）。所以它們的值是空集合，不是漏寫。
ALLOWED_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.DRAFT: frozenset({OrderStatus.CONFIRMED}),
    OrderStatus.CONFIRMED: frozenset(
        {
            OrderStatus.DRAFT,  # 截止前改單（UC-07）
            OrderStatus.CANCELLED,  # 截止前取消（UC-07）
            OrderStatus.LOCKED,  # 截止時間到，系統自動（BR-03）
        }
    ),
    OrderStatus.LOCKED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}

#: 「已經成立」的訂單狀態。草稿不算——團員進了點餐畫面但沒按送出，
#: 那張訂單對團長（要訂多少）與拆帳（誰要付錢）而言都不存在。
#:
#: ⚠️ **這個常數是訂單看板與拆帳共用的**，刻意放在 service 層而不是各自的
#: router 裡。兩邊如果各寫一次過濾條件，其中一邊漏改就會出現
#: 「看板說要 1200 元，拆帳卻只算了 1000 元」——而那種錯誤不會有任何例外，
#: 只會讓團長少收錢。
SUBMITTED_STATUSES: tuple[OrderStatus, ...] = (
    OrderStatus.CONFIRMED,
    OrderStatus.LOCKED,
)

#: 單一品項的數量上限。訂這個數字是為了擋住手滑——
#: 團購一次點 100 份同樣的東西幾乎一定是打錯，
#: 而那個錯誤會一路傳到拆帳，讓某個人收到天文數字的帳單
MAX_ITEM_QTY = 99

#: 客製化備註的長度上限（例如「少冰、半糖、不要香菜」）
MAX_OPTIONS_NOTE_LENGTH = 100

#: 代訂名稱的長度上限，跟資料表 `order_item.recipient_name` 的 String(30) 一致
MAX_RECIPIENT_NAME_LENGTH = 30


def ensure_transition_allowed(current: OrderStatus, target: OrderStatus) -> None:
    """檢查這個狀態轉換合不合法（BR-04）。

    刻意連「轉去自己」都擋掉——重複送出同一個動作不該有副作用，
    而且那通常代表前端的按鈕沒有在送出後被停用，值得當場發現。
    """
    allowed = ALLOWED_TRANSITIONS[current]
    if target not in allowed:
        if not allowed:
            raise ValueError(
                f"訂單已經是「{_label(current)}」，這是最終狀態，不能再變更"
            )
        raise ValueError(f"訂單不能從「{_label(current)}」變成「{_label(target)}」")


def ensure_can_order(menu_is_confirmed: bool, is_past_cutoff: bool) -> None:
    """檢查現在能不能點餐（UC-06 前置條件）。

    兩個條件，順序有意義：**先檢查菜單再檢查截止時間**。
    因為「菜單還沒好」是團長的問題，先講能讓團員知道不是自己的錯。

    ⚠️ 截單的訊息刻意寫「收單已經結束」而不是「過了截止時間」（2026-09-27 修正）。
    有了提前截單（FR-11a）之後，收單結束**不一定是時間到了**——團長可能
    19:05 就按了結束，而原訂是明天 21:58。寫「過了截止時間」的話，
    團員會對著「明天 21:58 截止」的畫面以為系統時間壞了。
    """
    if not menu_is_confirmed:
        raise ValueError("團長還沒確認菜單，還不能點餐")
    if is_past_cutoff:
        raise ValueError("收單已經結束，不能再點餐")


def ensure_can_modify(status: OrderStatus, is_past_cutoff: bool) -> None:
    """檢查現在能不能改自己的訂單（UC-07、BR-03）。

    ⚠️ 截止時間的檢查放在狀態檢查**之前**，因為過了截止時間之後，
    訂單「應該」已經是 LOCKED——但資料庫可能還沒更新
    （惰性轉換，見 ADR-0009 2.2）。先看時間才不會因為狀態還沒轉
    就放行了一個早該被鎖住的修改。
    """
    if is_past_cutoff:
        raise ValueError("收單已經結束，訂單不能再變更")
    if status is OrderStatus.LOCKED:
        raise ValueError("訂單已鎖定，不能再變更")
    if status is OrderStatus.CANCELLED:
        raise ValueError("訂單已取消，不能再變更")


def validate_qty(qty: int) -> None:
    """檢查數量。

    下限是 1 而不是 0——「點 0 份」的意思是「不要這個品項」，
    那應該用刪除表達，不是留一筆數量 0 的資料。
    留著 0 的話，訂單看板會出現一堆「小明 珍奶 x0」的雜訊。
    """
    if qty < 1:
        raise ValueError("數量至少要 1，不要的品項請直接移除")
    if qty > MAX_ITEM_QTY:
        raise ValueError(f"數量看起來不合理（超過 {MAX_ITEM_QTY}），請確認是否打錯")


def validate_options_note(note: str | None) -> str | None:
    """整理客製化備註（「少冰」「半糖」這類）。

    回傳 None 代表「沒有備註」。空字串會被轉成 None——
    資料庫裡同時存在 `NULL` 與 `''` 兩種「沒有」會讓之後的查詢
    每次都要寫兩個條件，而漏掉一個就會查錯。
    """
    if note is None:
        return None
    cleaned = note.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_OPTIONS_NOTE_LENGTH:
        raise ValueError(f"備註不能超過 {MAX_OPTIONS_NOTE_LENGTH} 個字")
    return cleaned


def validate_recipient_name(name: str | None) -> str | None:
    """整理代訂名稱（這份是替誰點的）。

    回傳 None 代表「下單者自己」。跟備註一樣把空字串轉成 None，
    否則「自己的份」在資料庫裡會有 NULL 與 '' 兩種寫法，
    LINE 加點時要找「自己那一筆」就會漏掉其中一種。

    ⚠️ 名稱刻意不放進 `options_note`：備註是給店家看的「少冰、不辣」，
    兩者混在一起之後就沒辦法可靠地分出每份是誰的（UX 計畫問題 8）。
    """
    if name is None:
        return None
    cleaned = name.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_RECIPIENT_NAME_LENGTH:
        raise ValueError(f"代訂名稱不能超過 {MAX_RECIPIENT_NAME_LENGTH} 個字")
    return cleaned


def calculate_subtotal(unit_price_int: int, qty: int) -> int:
    """算一個品項的小計（AGENTS.md 3.2：金額一律整數）。

    ⚠️ 這個值會被**複製**進 `order_item.subtotal_int` 當成金額快照，
    而不是每次讀取時重算。理由是菜單價格之後可能改動
    （團長退回草稿修正打錯的價格），但已經送出的訂單金額不該跟著變。

    📌 所以這個函式的輸入是 `unit_price_int`（呼叫端從菜單讀出來的當下價格），
    不是 `menu_item_id`——刻意不讓這一層去查資料庫，
    也讓「用的是哪個時間點的價格」這件事在呼叫端看得見。
    """
    validate_qty(qty)
    if unit_price_int < 0:
        raise ValueError("單價不能是負數")
    return unit_price_int * qty


def _label(status: OrderStatus) -> str:
    """把狀態轉成中文，用在錯誤訊息裡。

    ⚠️ 只用於**對使用者顯示**。資料庫存的、程式判斷用的一律是英文列舉值
    （AGENTS.md 第 4 節命名慣例），不要反過來拿中文做判斷。
    """
    return {
        OrderStatus.DRAFT: "草稿",
        OrderStatus.CONFIRMED: "已送出",
        OrderStatus.CANCELLED: "已取消",
        OrderStatus.LOCKED: "已截單鎖定",
    }[status]
