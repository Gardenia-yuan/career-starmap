import csv
import io
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.serialization import csv_safe_record, serialize_jd
from app.core.database import get_session
from app.domain.jd_record import JD_FIELDS_EN, JD_FIELDS_ZH
from app.models import DataSource, RawJob, RawJobVersion

router = APIRouter(tags=["JD feeds"])

CHANNEL_ADAPTERS = {
    "greenhouse": ("greenhouse", "greenhouseadapter"),
    "lever": ("lever", "leveradapter"),
    "ashby": ("ashby", "ashbyadapter"),
    "boss": ("boss_public", "bosspublicpageadapter"),
    "local": ("file_import", "fileimportadapter"),
}


def _statement(
    *,
    source: str | None = None,
    keyword: str | None = None,
    primary_category: str | None = None,
    city: str | None = None,
    published_year: int | None = None,
    include_history: bool = False,
    channel: str | None = None,
) -> Select:
    statement = (
        select(RawJobVersion, RawJob, DataSource)
        .join(RawJob, RawJobVersion.raw_job_id == RawJob.id)
        .join(DataSource, RawJob.source_id == DataSource.id)
        .where(DataSource.data_kind == "jd")
    )
    if not include_history:
        statement = statement.where(RawJob.latest_version_id == RawJobVersion.id)
    if channel:
        statement = statement.where(
            func.lower(DataSource.adapter_name).in_(CHANNEL_ADAPTERS[channel])
        )
    elif source:
        statement = statement.where(DataSource.source_name == source)
    if keyword:
        pattern = f"%{keyword}%"
        statement = statement.where(
            or_(
                RawJobVersion.job_keyword.ilike(pattern),
                RawJobVersion.job_title.ilike(pattern),
                RawJobVersion.job_description.ilike(pattern),
            )
        )
    if primary_category:
        statement = statement.where(RawJobVersion.primary_category == primary_category)
    if city:
        statement = statement.where(RawJobVersion.work_city == city)
    if published_year is not None:
        statement = statement.where(RawJobVersion.published_year == published_year)
    return statement


async def _records(
    session: AsyncSession,
    statement: Select,
    *,
    offset: int,
    limit: int,
    field_style: Literal["en", "zh"],
) -> tuple[list[dict], int]:
    total = int(await session.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = (
        await session.execute(
            statement.order_by(RawJobVersion.fetched_at.desc()).offset(offset).limit(limit)
        )
    ).all()
    return [serialize_jd(row[0], row[1], row[2], field_style) for row in rows], total


@router.get("/jds/export")
async def export_jds(
    format: Literal["jsonl", "csv"] = "jsonl",
    field_style: Literal["en", "zh"] = "en",
    source: str | None = None,
    keyword: str | None = None,
    primary_category: str | None = None,
    city: str | None = None,
    published_year: int | None = None,
    include_history: bool = False,
    limit: int = Query(default=1000, ge=1, le=10000),
    session: AsyncSession = Depends(get_session),
):
    statement = _statement(
        source=source,
        keyword=keyword,
        primary_category=primary_category,
        city=city,
        published_year=published_year,
        include_history=include_history,
    )
    records, _ = await _records(session, statement, offset=0, limit=limit, field_style=field_style)
    if format == "jsonl":
        body = "\n".join(json.dumps(record, ensure_ascii=False) for record in records)
        return Response(
            body,
            media_type="application/x-ndjson",
            headers={"Content-Disposition": 'attachment; filename="jds.jsonl"'},
        )
    fields = JD_FIELDS_ZH if field_style == "zh" else JD_FIELDS_EN
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    writer.writerows(csv_safe_record(record, fields) for record in records)
    return Response(
        output.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="jds.csv"'},
    )


@router.get("/jds")
async def list_jds(
    source: str | None = None,
    keyword: str | None = None,
    primary_category: str | None = None,
    city: str | None = None,
    published_year: int | None = None,
    include_history: bool = False,
    field_style: Literal["en", "zh"] = "en",
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
):
    records, total = await _records(
        session,
        _statement(
            source=source,
            keyword=keyword,
            primary_category=primary_category,
            city=city,
            published_year=published_year,
            include_history=include_history,
        ),
        offset=offset,
        limit=limit,
        field_style=field_style,
    )
    return {"items": records, "total": total, "offset": offset, "limit": limit}


@router.get("/jds/{record_id}")
async def jd_detail(
    record_id: str,
    field_style: Literal["en", "zh"] = "en",
    session: AsyncSession = Depends(get_session),
):
    row = (
        await session.execute(
            select(RawJobVersion, RawJob, DataSource)
            .join(RawJob, RawJobVersion.raw_job_id == RawJob.id)
            .join(DataSource, RawJob.source_id == DataSource.id)
            .where(RawJobVersion.id == record_id, DataSource.data_kind == "jd")
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "JD record not found")
    return serialize_jd(row[0], row[1], row[2], field_style)


@router.get("/feeds/{channel}/jds")
async def source_feed(
    channel: Literal["greenhouse", "lever", "ashby", "boss", "local"],
    field_style: Literal["en", "zh"] = "en",
    keyword: str | None = None,
    primary_category: str | None = None,
    city: str | None = None,
    published_year: int | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
):
    records, total = await _records(
        session,
        _statement(
            channel=channel,
            keyword=keyword,
            primary_category=primary_category,
            city=city,
            published_year=published_year,
        ),
        offset=offset,
        limit=limit,
        field_style=field_style,
    )
    return {"items": records, "total": total, "offset": offset, "limit": limit}
