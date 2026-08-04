import csv
import io
import json
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.serialization import SIGNAL_FIELDS, csv_safe_record, serialize_signal
from app.core.database import get_session
from app.models import DataSource, TrendSignal, TrendSignalVersion

router = APIRouter(tags=["trend signals"])


def _statement(kind: Literal["github", "papers"]) -> Select:
    signal_type = "github_repository" if kind == "github" else "paper"
    return (
        select(TrendSignalVersion, TrendSignal, DataSource)
        .join(TrendSignal, TrendSignalVersion.trend_signal_id == TrendSignal.id)
        .join(DataSource, TrendSignal.source_id == DataSource.id)
        .where(
            DataSource.data_kind == "trend_signal",
            TrendSignal.latest_version_id == TrendSignalVersion.id,
            TrendSignalVersion.signal_type == signal_type,
        )
    )


async def _records(
    session: AsyncSession, statement: Select, offset: int, limit: int
) -> tuple[list[dict], int]:
    total = int(await session.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = (
        await session.execute(
            statement.order_by(TrendSignalVersion.fetched_at.desc()).offset(offset).limit(limit)
        )
    ).all()
    return [serialize_signal(*row) for row in rows], total


@router.get("/signals/{kind}/export")
async def export_signals(
    kind: Literal["github", "papers"],
    format: Literal["jsonl", "csv"] = "jsonl",
    limit: int = Query(default=1000, ge=1, le=10000),
    session: AsyncSession = Depends(get_session),
):
    records, _ = await _records(session, _statement(kind), 0, limit)
    if format == "jsonl":
        body = "\n".join(json.dumps(record, ensure_ascii=False) for record in records)
        return Response(
            body,
            media_type="application/x-ndjson",
            headers={"Content-Disposition": f'attachment; filename="{kind}.jsonl"'},
        )
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=SIGNAL_FIELDS)
    writer.writeheader()
    writer.writerows(csv_safe_record(record, SIGNAL_FIELDS) for record in records)
    return Response(
        output.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{kind}.csv"'},
    )


@router.get("/signals/{kind}")
async def list_signals(
    kind: Literal["github", "papers"],
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
):
    records, total = await _records(session, _statement(kind), offset, limit)
    return {"items": records, "total": total, "offset": offset, "limit": limit}
