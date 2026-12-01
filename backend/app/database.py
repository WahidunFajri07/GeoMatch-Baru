import os

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings
from .sqlite_runtime import configure_sqlite_engine


def ensure_schema_compatibility() -> None:
    """Preserve old records while upgrading the local compatibility schema."""
    from app.startup_schema import prepare_database

    with engine.begin() as connection:
        prepare_database(connection)


# Coba sambung ke PostgreSQL, jika gagal gunakan SQLite lokal otomatis
DATABASE_URL = settings.DATABASE_URL

try:
    if "postgresql" in DATABASE_URL:
        # Cek apakah koneksi postgres bisa dibuka
        # Coba koneksi cepat
        engine = create_engine(DATABASE_URL, connect_args={"connect_timeout": 2})
        with engine.connect() as conn:
            pass
    else:
        engine = create_engine(DATABASE_URL)
except (SQLAlchemyError, ImportError):
    if settings.APP_ENV == "production":
        raise RuntimeError("Database produksi tidak tersedia; fallback SQLite dinonaktifkan") from None
    # Fallback aman ke SQLite lokal untuk development/testing instan
    sqlite_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pln_geomatch.db"
    )
    DATABASE_URL = f"sqlite:///{sqlite_path}"
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
    print(f"[DATABASE] Menggunakan SQLite fallback: {sqlite_path}")

configure_sqlite_engine(engine)


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Typed declarative base shared by all database models."""


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
