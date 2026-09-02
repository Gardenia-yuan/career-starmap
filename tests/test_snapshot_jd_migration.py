from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.integration.direct_jd_graph import DirectJDGraphMaterializer
from src.integration.normalized_jd_store import NormalizedJDStore
from src.integration.snapshot_jd_migration import migrate_latest_snapshot
from src.platform.closed_loop import ClosedLoopService
from src.platform.graph_store import GraphPublicationStore
from src.platform.pipeline_store import PipelineRunStore


class SnapshotJDMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_latest_snapshot_is_imported_and_remains_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = PipelineRunStore(root / "pipeline.db")
            normalized = NormalizedJDStore(root / "normalized.db")
            graph = GraphPublicationStore(root / "graph.db")
            run = ClosedLoopService().run()
            pipeline.save(run)
            materializer = DirectJDGraphMaterializer(graph_store=graph)

            first = await migrate_latest_snapshot(
                pipeline_store=pipeline,
                normalized_store=normalized,
                graph_materializer=materializer,
            )
            second = await migrate_latest_snapshot(
                pipeline_store=pipeline,
                normalized_store=normalized,
                graph_materializer=materializer,
            )

            self.assertEqual(first["run_id"], run["run_id"])
            self.assertEqual(first["records_seen"], 30)
            self.assertEqual(first["normalized_created"], 30)
            self.assertEqual(first["graph_created"], 30)
            self.assertEqual(first["failed"], 0)
            self.assertEqual(second["normalized_created"], 0)
            self.assertEqual(second["normalized_unchanged"], 30)
            self.assertEqual(second["graph_created"], 0)
            self.assertEqual(normalized.stats()["normalized_jds"], 30)
            self.assertEqual(graph.stats()["publication_count"], 30)

    async def test_records_without_persisted_lineage_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pipeline = PipelineRunStore(root / "pipeline.db")
            normalized = NormalizedJDStore(root / "normalized.db")
            graph = GraphPublicationStore(root / "graph.db")
            run = ClosedLoopService().run()
            run["extraction"]["records"] = [{"jd_id": "missing-lineage"}]
            pipeline.save(run)

            result = await migrate_latest_snapshot(
                pipeline_store=pipeline,
                normalized_store=normalized,
                graph_materializer=DirectJDGraphMaterializer(graph_store=graph),
            )

            self.assertEqual(result["records_seen"], 1)
            self.assertEqual(result["skipped"], 1)
            self.assertEqual(normalized.stats()["normalized_jds"], 0)
            self.assertEqual(graph.stats()["publication_count"], 0)


if __name__ == "__main__":
    unittest.main()
