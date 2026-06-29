"""
data/database.py
Engine, session factory ve tablo oluşturma işlemleri.
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from contextlib import contextmanager

from config.loader import get_db_url
from data.models import Base

_engine = None
_SessionLocal = None


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(
            get_db_url(),
            pool_size=5,
            max_overflow=10,
            pool_pre_ping=True,   # bağlantı kopukluğunu handle et
            echo=False
        )
    return _engine


def get_session_factory():
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _SessionLocal


@contextmanager
def get_session() -> Session:
    """Context manager: with get_session() as s: ..."""
    factory = get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db():
    """Tabloları oluştur (yoksa). Uygulama başlangıcında çağrılır."""
    Base.metadata.create_all(bind=get_engine())
    print("[DB] Tablolar hazır.")
