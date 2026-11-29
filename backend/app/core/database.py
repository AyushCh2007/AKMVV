import os
from collections.abc import Iterator

from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session

engine = create_engine(
    URL.create(
        "postgresql+psycopg",
        username=os.getenv("PGUSER", "akmvv"),
        password=os.getenv("PGPASSWORD", "akmvv_demo"),
        host=os.getenv("PGHOST", "db"),
        port=int(os.getenv("PGPORT", "5432")),
        database=os.getenv("PGDATABASE", "akmvv"),
    ),
    connect_args={"connect_timeout": 2, "options": "-c timezone=UTC"},
    pool_pre_ping=True,
    pool_timeout=2,
)


read_engine = engine.execution_options(isolation_level="REPEATABLE READ")


def get_read_session() -> Iterator[Session]:
    with Session(read_engine) as session:
        yield session


def get_write_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
