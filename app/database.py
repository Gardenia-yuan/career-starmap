"""SQLite async database session management."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import AsyncGenerator, Optional

from sqlalchemy import JSON, String, Text, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


class ResumeRecord(Base):
    __tablename__ = "resumes"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    filename: Mapped[str] = mapped_column(String)
    raw_text: Mapped[str] = mapped_column(Text, default="")
    parsed_data: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(String)


class MatchRecord(Base):
    __tablename__ = "matches"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    resume_id: Mapped[str] = mapped_column(String, index=True)
    target_role: Mapped[str] = mapped_column(String, default="")
    match_results: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    gap_results: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    learning_path: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(String)


class DatabaseManager:
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or settings.sqlite_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._engine = None
        self._session_factory = None
        self._initialized = False

    async def initialize(self):
        if self._initialized:
            return
        db_url = f"sqlite+aiosqlite:///{self.db_path}"
        self._engine = create_async_engine(db_url, echo=False)
        self._session_factory = async_sessionmaker(self._engine, expire_on_commit=False)
        async with self._engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self._initialized = True
        logger.info("Database initialized at %s", self.db_path)

    async def get_session(self):
        if not self._initialized:
            await self.initialize()
        async with self._session_factory() as session:
            yield session

    async def close(self):
        if self._engine:
            await self._engine.dispose()
            self._initialized = False
            logger.info("Database connection closed")

    async def save_resume(self, resume: dict) -> None:
        async with self._session_factory() as session:
            session.add(ResumeRecord(**resume))
            await session.commit()

    async def save_match(self, match: dict) -> None:
        async with self._session_factory() as session:
            session.add(MatchRecord(**match))
            await session.commit()

    async def get_resume(self, resume_id: str) -> Optional[dict]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(ResumeRecord).where(ResumeRecord.id == resume_id)
            )
            row = result.scalar_one_or_none()
            if row:
                return {c.name: getattr(row, c.name) for c in row.__table__.columns}
            return None


db = DatabaseManager()
