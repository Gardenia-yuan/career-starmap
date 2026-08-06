from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def page(
    session: AsyncSession, model: Any, offset: int, limit: int, *filters: Any
) -> dict[str, Any]:
    total = int(await session.scalar(select(func.count()).select_from(model).where(*filters)) or 0)
    items = list(
        (await session.scalars(select(model).where(*filters).offset(offset).limit(limit))).all()
    )
    return {"items": items, "total": total, "offset": offset, "limit": limit}
