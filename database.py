from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from sqlalchemy.exc import OperationalError
from config import get_database_url

# ---------------------------------------------------------------------------
# Engine Configuration — hardened for NeonDB + Render
# ---------------------------------------------------------------------------
# pool_pre_ping:  validates connections before checkout (detects stale SSL)
# pool_recycle:   recycle connections every 300s (Neon drops idle ones)
# pool_size:      conservative — Neon free tier limits total connections
# max_overflow:   allows 5 burst connections beyond pool_size
# ---------------------------------------------------------------------------

_db_url = get_database_url()
_is_sqlite = _db_url.startswith("sqlite")

engine_kwargs = {
    "echo": False,
}

if not _is_sqlite:
    # PostgreSQL (NeonDB) — apply pool hardening
    engine_kwargs.update({
        "pool_pre_ping": True,
        "pool_recycle": 300,
        "pool_size": 3,
        "max_overflow": 5,
    })

engine = create_engine(_db_url, **engine_kwargs)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI dependency — yields a per-request session, always closed after."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def safe_execute(db, fn):
    """
    Retry wrapper for critical DB queries.
    If the connection was dropped (SSL closed unexpectedly), rolls back the
    dead session, opens a fresh one, and re-executes the callable.
    """
    try:
        return fn()
    except OperationalError:
        db.rollback()
        db.close()
        new_db = SessionLocal()
        try:
            return fn()
        except Exception:
            new_db.rollback()
            raise
        finally:
            new_db.close()


def init_db():
    Base.metadata.create_all(bind=engine)
