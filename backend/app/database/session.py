from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.database.models import Base, SchemaVersion


def make_database_url() -> str:
    path = get_settings().path_from_root(get_settings().database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{path.as_posix()}"


engine = create_engine(make_database_url(), connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def initialize_database() -> None:
    Base.metadata.create_all(engine)
    columns = {column["name"] for column in inspect(engine).get_columns("ai_usage")}
    if "request_count" not in columns or "estimated_tokens" not in columns:
        with engine.begin() as connection:
            if "request_count" not in columns:
                connection.execute(text("ALTER TABLE ai_usage ADD COLUMN request_count INTEGER NOT NULL DEFAULT 1"))
            if "estimated_tokens" not in columns:
                connection.execute(text("ALTER TABLE ai_usage ADD COLUMN estimated_tokens INTEGER NOT NULL DEFAULT 0"))
    with SessionLocal() as session:
        version = session.get(SchemaVersion, 1)
        if version is None:
            session.add(SchemaVersion(id=1, version=3))
            session.commit()
        elif version.version < 3:
            version.version = 3
            session.commit()
        elif version.version > 3:
            raise RuntimeError("Database schema is newer than this application supports.")


def get_session():
    with SessionLocal() as session:
        yield session

