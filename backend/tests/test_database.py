from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings
from app.database import Base, engine, get_db


def test_base_is_declarative_base() -> None:
    assert issubclass(Base, DeclarativeBase)


def test_engine_uses_configured_database_url() -> None:
    assert (
        engine.url.render_as_string(hide_password=False) == get_settings().database_url
    )


def test_get_db_yields_a_session() -> None:
    gen = get_db()
    session = next(gen)
    try:
        assert session is not None
    finally:
        gen.close()
