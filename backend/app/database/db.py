from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal = None


def init_db(url: str | None = None):
    """(Re)create the engine; call once at startup (tests pass an alternate URL)."""
    global _engine, _SessionLocal
    url = url or get_settings().database_url
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    _engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(_engine, "connect")
        def _pragma(conn, _):  # better concurrency between runner threads and API
            cur = conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()
    _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    from app.models import models  # noqa: F401  (register tables)
    Base.metadata.create_all(_engine)
    return _engine


def session_factory():
    if _SessionLocal is None:
        init_db()
    return _SessionLocal


def get_db():
    db = session_factory()()
    try:
        yield db
    finally:
        db.close()
