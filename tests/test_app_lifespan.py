"""Tests for FastAPI startup resource ownership."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

from fastapi import FastAPI


def test_lifespan_loads_one_shared_evidence_store(monkeypatch) -> None:
    from app import main
    from app.database import db
    from rag.evidence_store import EvidenceStore

    class SharedStore:
        records = []

    shared_store = SharedStore()
    load_calls = []

    class FakeMatcher:
        def __init__(self, evidence_store, use_llm):
            self.evidence_store = evidence_store
            self.use_llm = use_llm

    class FakeGapAnalyzer:
        def __init__(self, evidence_store):
            self.evidence_store = evidence_store

    def fake_from_jsonl(cls, *args, **kwargs):
        load_calls.append((args, kwargs))
        return shared_store

    monkeypatch.setattr(EvidenceStore, "from_jsonl", classmethod(fake_from_jsonl))
    monkeypatch.setattr("app.services.matcher.JobMatcher", FakeMatcher)
    monkeypatch.setattr("app.services.gap_analyzer.GapAnalyzer", FakeGapAnalyzer)
    monkeypatch.setattr(db, "initialize", AsyncMock())
    monkeypatch.setattr(db, "close", AsyncMock())

    test_app = FastAPI()

    async def verify() -> None:
        async with main.lifespan(test_app):
            assert len(load_calls) == 1
            assert test_app.state.evidence_store is shared_store
            assert test_app.state.matcher.evidence_store is shared_store
            assert test_app.state.gap_analyzer.evidence_store is shared_store

    asyncio.run(verify())
    db.initialize.assert_awaited_once()
    db.close.assert_awaited_once()
