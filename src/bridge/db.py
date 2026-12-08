"""SQLite engine and the per-request session dependency."""

import os
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlmodel import Session, SQLModel, create_engine

DATABASE_URL = os.environ.get("BRIDGE_DB", "sqlite:///bridge.db")

# FastAPI may touch one request's session from several threads; each request gets its own.
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})


def create_tables() -> None:
    SQLModel.metadata.create_all(engine)
    with engine.begin() as connection:
        columns = connection.exec_driver_sql("PRAGMA table_info(profileskill)")
        if any(column[1] == "years" for column in columns):
            connection.exec_driver_sql("ALTER TABLE profileskill DROP COLUMN years")
        columns = connection.exec_driver_sql("PRAGMA table_info(tutormessage)")
        if not any(column[1] == "adjustments" for column in columns):
            connection.exec_driver_sql(
                "ALTER TABLE tutormessage ADD COLUMN adjustments JSON NOT NULL DEFAULT '{}'"
            )


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
