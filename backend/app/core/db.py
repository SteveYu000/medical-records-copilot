import uuid
from functools import lru_cache
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def new_id() -> str:
    return str(uuid.uuid4())


def make_engine(url: str):
    if url.startswith("sqlite"):
        if url.startswith("sqlite:///./"):
            Path(url.removeprefix("sqlite:///./")).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 20})

        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA journal_mode=WAL")
    else:
        config = get_settings()
        engine = create_engine(url, connect_args={"connect_timeout": 5}, pool_pre_ping=True, pool_size=config.db_pool_size,
                               max_overflow=config.db_max_overflow, pool_timeout=10)
    return engine


@lru_cache
def session_factory():
    return sessionmaker(make_engine(get_settings().database_url), expire_on_commit=False)


def get_db():
    with session_factory()() as db:
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise


def all_models():
    # Explicit metadata registry; models stay in their owning modules.
    from app.modules.audio import models as audio
    from app.modules.audit import models as audit
    from app.modules.identity import models as identity
    from app.modules.patients import models as patients
    from app.modules.recordings import models as recordings
    from app.modules.review import models as review
    from app.modules.rounds import models as rounds
    from app.modules.transcription import models as transcription
    return (audio, audit, identity, patients, recordings, review, rounds, transcription)


def lock_row(db: Session, model, row_id: str):
    from sqlalchemy import select
    return db.scalar(select(model).where(model.id == row_id).with_for_update())
