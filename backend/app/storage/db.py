"""Engine and session factory. One transaction per unit of work; callers commit explicitly."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


class Database:
    def __init__(self, url: str):
        if not url:
            raise RuntimeError("DATABASE_URL is not configured (run `make env` and `make up`)")
        self.engine: Engine = create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5,
                                            connect_args={"connect_timeout": 5})
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        s = self.sessions()
        try:
            yield s
        except BaseException:
            s.rollback()
            raise
        finally:
            s.close()

    def dispose(self) -> None:
        self.engine.dispose()
