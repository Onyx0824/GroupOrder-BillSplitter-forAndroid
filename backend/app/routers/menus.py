"""菜單：建立、校正、確認、退回草稿（UC-04、FR-04~06、BR-08、BR-09）。

網址掛在團底下（`/api/groups/{group_id}/menu`），因為**菜單屬於團、不跨團共用**
（物件設計 5.4.3）。用 `/api/menus/{id}` 這種扁平網址會讓「這份菜單屬於誰」
變成要另外查的事，權限判斷也更容易漏掉。

⚠️ 這一層只做參數驗證、呼叫 service、組回應（AGENTS.md 3.4）。
「什麼狀態能改、確認要具備什麼條件」在 `app/services/menu_service.py`。
"""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings, get_settings
from app.dependencies import (
    DbSession,
    get_current_actor,
    get_group_or_404,
    require_unsettled_group_leader,
)
from app.integrations.ollama_vision import OllamaVisionMenuExtractor
from app.models.core import Group, GroupMember
from app.models.menu import Menu, MenuItem, MenuStatus
from app.models.order import OrderItem
from app.schemas.auth import ActorRead
from app.schemas.menu import (
    MenuConfirmRequest,
    MenuCreate,
    MenuItemCreate,
    MenuItemRead,
    MenuRead,
    MenuRecognitionRead,
)
from app.services import auth_service, menu_service
from app.services.menu_vision_service import (
    EmptyMenuRecognition,
    InvalidMenuImage,
    VisionMenuExtractor,
    VisionModelInvalidResponse,
    VisionModelUnavailable,
    normalize_menu_recognition,
    validate_menu_image,
)

router = APIRouter(prefix="/api/groups/{group_id}/menu", tags=["menu"])

#: 422 = 語法正確但語意不合法。理由同 `app/routers/groups.py`：
#: Starlette 正在改這個常數的名字，寫數字才不會因套件版本而壞
HTTP_422_UNPROCESSABLE = 422

# 這個檔案裡用 LeaderGroup 的全是會改菜單的端點，所以結案後一律擋（D-2）
LeaderGroup = Annotated[Group, Depends(require_unsettled_group_leader)]


def get_vision_extractor(
    settings: Annotated[Settings, Depends(get_settings)],
) -> VisionMenuExtractor:
    """Build the provider behind an overridable FastAPI dependency."""

    return OllamaVisionMenuExtractor(
        base_url=settings.ollama_base_url,
        model=settings.vision_model,
        timeout_seconds=settings.vision_timeout_seconds,
    )


def _to_menu_read(menu: Menu, items: list[MenuItem], order_item_count: int) -> MenuRead:
    """組回應。品項另外查再傳進來，而不是靠 ORM 的關聯自動載入——
    `app/models/` 目前刻意沒有 `relationship()`（Wave 2 的決定），
    所以查詢一律明寫，看得出來實際發了幾個 SQL。

    `can_reopen` 在這裡算好再送給前端，不讓前端自己判斷——
    「能不能退回草稿」牽涉金額公平性，規則只能有一份，
    而那一份在 `menu_service.ensure_menu_can_reopen()`。
    """
    return MenuRead(
        id=menu.id,
        group_id=menu.group_id,
        status=menu.status,
        source=menu.source,
        items=[MenuItemRead.model_validate(i) for i in items],
        order_item_count=order_item_count,
        can_reopen=menu_service.can_reopen(menu.status, order_item_count),
        created_at=menu.created_at,
        updated_at=menu.updated_at,
    )


def _menu_response(db: DbSession, menu: Menu) -> MenuRead:
    """把一份菜單組成完整回應（含品項與訂單數）。

    抽出來是因為每支端點結尾都要做同樣三件事，
    散在各處的話很容易有人漏掉新加的欄位。
    """
    return _to_menu_read(
        menu, _load_items(db, menu.id), _count_order_items(db, menu.id)
    )


def _load_items(db: DbSession, menu_id: int) -> list[MenuItem]:
    """取出菜單的品項，照 id 排序。

    照 id 排＝照建立順序排。團長輸入的順序通常就是實體菜單上的順序，
    保留它比按名稱或價格排序更符合直覺。
    """
    return list(
        db.scalars(
            select(MenuItem).where(MenuItem.menu_id == menu_id).order_by(MenuItem.id)
        ).all()
    )


def _get_menu_or_404(db: DbSession, group_id: int) -> Menu:
    menu = db.scalar(select(Menu).where(Menu.group_id == group_id))
    if menu is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="這個團還沒有菜單"
        )
    return menu


def _reject(message: str) -> HTTPException:
    return HTTPException(status_code=HTTP_422_UNPROCESSABLE, detail=message)


@router.post("/recognize", response_model=MenuRecognitionRead)
async def recognize_menu(
    image: Annotated[UploadFile, File(...)],
    group: LeaderGroup,
    extractor: Annotated[VisionMenuExtractor, Depends(get_vision_extractor)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> MenuRecognitionRead:
    """Recognize menu candidates for the group leader without persisting them."""

    del group  # Authorization and settled-group checks run through the dependency.
    max_bytes = settings.menu_import_max_mb * 1024 * 1024
    try:
        image_bytes = await image.read(max_bytes + 1)
    finally:
        await image.close()

    try:
        mime_type = validate_menu_image(
            image_bytes,
            image.content_type,
            max_bytes=max_bytes,
            max_pixels=settings.menu_import_max_pixels,
        )
    except InvalidMenuImage:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="圖片格式或大小不符合要求",
        ) from None

    try:
        result = await extractor.extract(image_bytes, mime_type)
        return normalize_menu_recognition(result)
    except EmptyMenuRecognition:
        raise HTTPException(
            status_code=HTTP_422_UNPROCESSABLE,
            detail="未辨識到可用的菜單品項",
        ) from None
    except VisionModelInvalidResponse:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="視覺辨識服務回傳無效資料",
        ) from None
    except VisionModelUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="視覺辨識服務目前無法使用",
        ) from None


@router.post("", response_model=MenuRead, status_code=status.HTTP_201_CREATED)
def create_menu(payload: MenuCreate, db: DbSession, group: LeaderGroup) -> MenuRead:
    """建立菜單（UC-04）。一個團只能有一份菜單。

    新建的菜單一律是 `DRAFT`（BR-08）——即使是手動輸入也一樣。
    理由是讓三條建立路徑（手動／貼文字／拍照）的下游流程完全相同，
    之後補上 AI 路徑時不需要為它們寫另一套確認流程。
    """
    if db.scalar(select(Menu).where(Menu.group_id == group.id)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="這個團已經有菜單了。要重建請先刪除現有菜單",
        )

    menu = Menu(group_id=group.id, status=MenuStatus.DRAFT, source=payload.source)
    db.add(menu)
    db.flush()  # 先取得 menu.id 給下面的品項用

    items = [_build_item(menu.id, item) for item in payload.items]
    db.add_all(items)
    db.commit()

    return _menu_response(db, menu)


def _build_item(menu_id: int, payload: MenuItemCreate) -> MenuItem:
    """把請求轉成 MenuItem，順便跑 service 層的規則。"""
    try:
        name = menu_service.validate_item_name(payload.name)
        menu_service.validate_item_price(payload.price_int)
    except ValueError as exc:
        raise _reject(str(exc)) from exc
    return MenuItem(menu_id=menu_id, name=name, price_int=payload.price_int)


@router.get("", response_model=MenuRead)
def read_menu(
    db: DbSession,
    actor: Annotated[ActorRead, Depends(get_current_actor)],
    group: Annotated[Group, Depends(get_group_or_404)],
) -> MenuRead:
    """看菜單。團長與**該團的**團員都看得到。

    這支不能用 `require_group_leader`——團員要看菜單才點得了餐（UC-06）。
    所以改成自己判斷兩種身分：

    - 團員：`actor.group_id` 是他的身分綁定的團（ADR-0007 2.2），
      跟網址上的團對不起來就當作找不到
    - 團長：必須是**這個團**的團長

    ⚠️ 一律回 404 而不是 403，理由同 `require_group_leader`：
    不讓人用錯誤碼分辨「團不存在」與「你沒權限」。
    """
    if not _actor_belongs_to_group(db, actor, group):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="找不到這個團"
        )

    menu = _get_menu_or_404(db, group.id)
    return _menu_response(db, menu)


def _actor_belongs_to_group(db: DbSession, actor: ActorRead, group: Group) -> bool:
    """這個人是不是這個團的成員（團長或團員都算）。"""
    if actor.kind == "MEMBER":
        return actor.group_id == group.id
    # kind == "USER"：查他在這個團裡有沒有成員資料
    return (
        db.scalar(
            select(GroupMember).where(
                GroupMember.group_id == group.id,
                GroupMember.user_id == actor.id,
            )
        )
        is not None
    )


@router.post("/items", response_model=MenuRead, status_code=status.HTTP_201_CREATED)
def add_item(payload: MenuItemCreate, db: DbSession, group: LeaderGroup) -> MenuRead:
    """新增一個品項（FR-06）。只有草稿狀態能改。"""
    menu = _get_menu_or_404(db, group.id)
    _ensure_editable(menu)

    db.add(_build_item(menu.id, payload))
    _touch(db, menu)
    db.commit()

    return _menu_response(db, menu)


@router.put("/items/{item_id}", response_model=MenuRead)
def update_item(
    item_id: int, payload: MenuItemCreate, db: DbSession, group: LeaderGroup
) -> MenuRead:
    """修改一個品項（FR-06）。"""
    menu = _get_menu_or_404(db, group.id)
    _ensure_editable(menu)
    item = _get_item_or_404(db, menu.id, item_id)

    try:
        item.name = menu_service.validate_item_name(payload.name)
        menu_service.validate_item_price(payload.price_int)
    except ValueError as exc:
        raise _reject(str(exc)) from exc
    item.price_int = payload.price_int

    _touch(db, menu)
    db.commit()
    return _menu_response(db, menu)


@router.delete("/items/{item_id}", response_model=MenuRead)
def delete_item(item_id: int, db: DbSession, group: LeaderGroup) -> MenuRead:
    """刪除一個品項（FR-06）。"""
    menu = _get_menu_or_404(db, group.id)
    _ensure_editable(menu)

    db.delete(_get_item_or_404(db, menu.id, item_id))
    _touch(db, menu)
    db.commit()
    return _menu_response(db, menu)


@router.post("/confirm", response_model=MenuRead)
def confirm_menu(
    db: DbSession,
    group: LeaderGroup,
    payload: Annotated[MenuConfirmRequest | None, Body()] = None,
) -> MenuRead:
    """確認菜單，開放點餐（UC-04 第 5 步、BR-09）。

    只有團長能確認——BR-09 規定「草稿須由該筆資料的當事人確認」，
    菜單的當事人就是團長。`require_group_leader` 已經擋掉其他人。
    """
    if payload is not None:
        return _confirm_recognized_menu(db, group, payload)

    menu = _get_menu_or_404(db, group.id)
    items = _load_items(db, menu.id)

    try:
        menu_service.ensure_menu_can_be_confirmed(menu.status, len(items))
    except ValueError as exc:
        raise _reject(str(exc)) from exc

    menu.status = MenuStatus.CONFIRMED
    db.commit()
    return _menu_response(db, menu)


def _confirm_recognized_menu(
    db: DbSession,
    group: Group,
    payload: MenuConfirmRequest,
) -> MenuRead:
    """Create or replace a PHOTO draft and confirm it in one transaction."""

    validated_items: list[tuple[str, int]] = []
    try:
        for item in payload.items:
            name = menu_service.validate_item_name(item.name)
            menu_service.validate_item_price(item.price_int)
            validated_items.append((name, item.price_int))
        menu_service.validate_unique_menu_items(validated_items)
    except ValueError as exc:
        raise _reject(str(exc)) from exc

    menu = db.scalar(select(Menu).where(Menu.group_id == group.id))
    if menu is not None:
        try:
            menu_service.ensure_menu_can_be_confirmed(
                menu.status,
                len(validated_items),
            )
        except ValueError as exc:
            raise _reject(str(exc)) from exc

    try:
        if menu is None:
            menu = Menu(
                group_id=group.id,
                status=MenuStatus.DRAFT,
                source=payload.source,
            )
            db.add(menu)
            db.flush()
        else:
            for old_item in _load_items(db, menu.id):
                db.delete(old_item)
            db.flush()
            menu.source = payload.source

        db.add_all(
            [
                MenuItem(menu_id=menu.id, name=name, price_int=price_int)
                for name, price_int in validated_items
            ]
        )
        menu.status = MenuStatus.CONFIRMED
        _touch(db, menu)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="菜單確認失敗，請稍後再試",
        ) from None

    return _menu_response(db, menu)


@router.post("/reopen", response_model=MenuRead)
def reopen_menu(db: DbSession, group: LeaderGroup) -> MenuRead:
    """把已確認的菜單退回草稿，讓團長能修正打錯的價格。

    ⚠️ 只有「還沒有人點餐」時才允許，規則與理由見
    `menu_service.ensure_menu_can_reopen()`。
    """
    menu = _get_menu_or_404(db, group.id)
    order_item_count = _count_order_items(db, menu.id)

    try:
        menu_service.ensure_menu_can_reopen(menu.status, order_item_count)
    except ValueError as exc:
        raise _reject(str(exc)) from exc

    menu.status = MenuStatus.DRAFT
    db.commit()
    return _menu_response(db, menu)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_menu(db: DbSession, group: LeaderGroup) -> None:
    """刪掉整份菜單，重新來過。

    ⚠️ 有人點過餐就不能刪——`order_item` 參照 `menu_item.id`，
    硬刪會留下指向不存在品項的訂單，拆帳時查不到東西。
    資料庫的外鍵也會擋，但在這裡先擋是為了給出人看得懂的訊息。
    """
    menu = _get_menu_or_404(db, group.id)
    if _count_order_items(db, menu.id) > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="已經有人點餐了，不能刪除菜單",
        )

    for item in _load_items(db, menu.id):
        db.delete(item)
    # ⚠️ 這個 flush 不能省。SQLAlchemy 會自己決定 INSERT/UPDATE/DELETE 的順序，
    # 而它排出來的順序可能是「先刪 menu 再刪 menu_item」——那會違反外鍵而爆炸。
    # 先 flush 把品項的刪除真的送進資料庫，再刪菜單，順序才確定
    db.flush()
    db.delete(menu)
    db.commit()


# ---------------------------------------------------------------------------
# 共用的小工具
# ---------------------------------------------------------------------------


def _ensure_editable(menu: Menu) -> None:
    try:
        menu_service.ensure_menu_is_editable(menu.status)
    except ValueError as exc:
        raise _reject(str(exc)) from exc


def _get_item_or_404(db: DbSession, menu_id: int, item_id: int) -> MenuItem:
    """取品項時**一定要同時比對 menu_id**。

    只用 item_id 查的話，別團的團長只要猜到編號就能改到你的菜單——
    而那種漏洞在本機測試時完全看不出來（自己的資料庫只有自己的菜單）。
    """
    item = db.scalar(
        select(MenuItem).where(MenuItem.id == item_id, MenuItem.menu_id == menu_id)
    )
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="找不到這個品項"
        )
    return item


def _count_order_items(db: DbSession, menu_id: int) -> int:
    """有多少訂單品項參照到這份菜單。"""
    return (
        db.scalar(
            select(func.count())
            .select_from(OrderItem)
            .join(MenuItem, MenuItem.id == OrderItem.menu_item_id)
            .where(MenuItem.menu_id == menu_id)
        )
        or 0
    )


def _touch(db: DbSession, menu: Menu) -> None:
    """改了品項要讓菜單的 updated_at 跟著動。

    ⚠️ 品項是獨立的表，改它不會自動更新 `menu.updated_at`——
    SQLAlchemy 的 `onupdate` 只在**那一列自己**被 UPDATE 時才觸發。
    不手動碰一下的話，前端會以為菜單沒變過（NFR-05 要求狀態變更可追溯）。
    """
    # ⚠️ 不能寫 `menu.updated_at = menu.updated_at`——設成相同的值，
    # SQLAlchemy 判定「沒有變更」，不會發出 UPDATE，onupdate 也不會觸發。
    # 直接填上現在時間最直接，也不依賴資料庫端的預設值
    menu.updated_at = auth_service.utc_now()
    db.add(menu)
