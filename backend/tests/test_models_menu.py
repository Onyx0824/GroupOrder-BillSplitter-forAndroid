"""Menu / MenuItem 的模型測試。"""

import pytest
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from app.models.menu import Menu, MenuItem, MenuSource, MenuStatus
from tests.factories import make_group


def _make_menu(db_session: Session, status: MenuStatus = MenuStatus.DRAFT) -> Menu:
    """建一份最小可用的菜單（含所屬的團）。"""
    group = make_group(db_session)

    menu = Menu(group_id=group.id, status=status, source=MenuSource.PASTED_TEXT)
    db_session.add(menu)
    db_session.flush()
    return menu


def test_menu_defaults_to_draft(db_session: Session) -> None:
    """AI 產出一律先進草稿（AGENTS.md 3.3）——資料庫預設值就該是 DRAFT。"""
    group = make_group(db_session)

    menu = Menu(group_id=group.id, source=MenuSource.MANUAL)  # 刻意不指定 status
    db_session.add(menu)
    db_session.flush()
    db_session.refresh(menu)  # 從資料庫讀回 server_default 填的值

    assert menu.status == MenuStatus.DRAFT


def test_menu_item_round_trip(db_session: Session) -> None:
    """品項寫入讀回，價格必須是整數（AGENTS.md 3.2 禁止 float）。"""
    menu = _make_menu(db_session)
    item = MenuItem(menu_id=menu.id, name="珍珠奶茶（大）", price_int=60)
    db_session.add(item)
    db_session.flush()

    fetched = db_session.get(MenuItem, item.id)
    assert fetched is not None
    assert fetched.price_int == 60
    assert isinstance(fetched.price_int, int)  # 不能是 float


def test_menu_item_rejects_negative_price(db_session: Session) -> None:
    """負價格是明顯的錯誤，資料庫層就該擋掉。"""
    menu = _make_menu(db_session)
    db_session.add(MenuItem(menu_id=menu.id, name="不可能的品項", price_int=-1))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_invalid_menu_source_is_rejected(db_session: Session) -> None:
    """菜單來源只能是那三條建立路徑之一（問題定義 5.5 解法零）。"""
    group = make_group(db_session)

    db_session.add(Menu(group_id=group.id, source="TELEPATHY"))  # type: ignore[arg-type]
    with pytest.raises(StatementError):
        db_session.flush()
