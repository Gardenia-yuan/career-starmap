from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.platform.review_store import ReviewConflict, ReviewStore


class ReviewStoreWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.store = ReviewStore(
            Path(self.temporary_directory.name) / "review-workflow.sqlite3"
        )

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def _item_in_status(self, status: str) -> dict[str, object]:
        item = self.store.create(
            item_type="job_definition",
            payload={"role_name": f"{status}-role"},
            status="draft" if status == "draft" else "pending",
        )
        if status in {"approved", "rejected"}:
            item = self.store.revise(
                str(item["item_id"]),
                expected_version=int(item["version"]),
                status=status,
                reviewer_note=f"enter {status}",
            )
        return item

    def test_create_only_accepts_draft_or_pending(self) -> None:
        for status in ("approved", "rejected"):
            with (
                self.subTest(status=status),
                self.assertRaisesRegex(
                    ValueError, "only be created as draft or pending"
                ),
            ):
                self.store.create(
                    item_type="job_definition",
                    payload={"role_name": "invalid"},
                    status=status,
                    reviewer_note="must not bypass review",
                )

        self.assertEqual(self.store.stats()["total"], 0)
        self.assertEqual(
            self.store.create(
                item_type="job_definition",
                payload={"role_name": "draft-role"},
                status="draft",
            )["status"],
            "draft",
        )
        self.assertEqual(
            self.store.create(
                item_type="ability_change",
                payload={"skill": "Python"},
                status="pending",
            )["status"],
            "pending",
        )

    def test_all_declared_status_transitions_are_allowed(self) -> None:
        allowed = {
            "draft": {"draft", "pending"},
            "pending": {"pending", "approved", "rejected"},
            "rejected": {"rejected", "draft", "pending"},
            "approved": {"approved", "pending"},
        }
        for current_status, target_statuses in allowed.items():
            for target_status in target_statuses:
                with self.subTest(
                    current_status=current_status, target_status=target_status
                ):
                    item = self._item_in_status(current_status)
                    note = (
                        f"  decide {target_status}  "
                        if target_status in {"approved", "rejected"}
                        else "  workflow note  "
                    )
                    revised = self.store.revise(
                        str(item["item_id"]),
                        expected_version=int(item["version"]),
                        status=target_status,
                        reviewer_note=note,
                    )
                    self.assertEqual(revised["status"], target_status)
                    self.assertEqual(revised["version"], int(item["version"]) + 1)
                    self.assertEqual(revised["reviewer_note"], note.strip())

    def test_undeclared_status_transitions_are_rejected_without_writes(self) -> None:
        disallowed = {
            "draft": {"approved", "rejected"},
            "pending": {"draft"},
            "rejected": {"approved"},
            "approved": {"draft", "rejected"},
        }
        for current_status, target_statuses in disallowed.items():
            for target_status in target_statuses:
                with self.subTest(
                    current_status=current_status, target_status=target_status
                ):
                    item = self._item_in_status(current_status)
                    audit_before = self.store.audit(str(item["item_id"]))
                    with self.assertRaisesRegex(
                        ValueError,
                        f"unsupported review transition: {current_status} -> {target_status}",
                    ):
                        self.store.revise(
                            str(item["item_id"]),
                            expected_version=int(item["version"]),
                            status=target_status,
                            reviewer_note="decision note",
                            payload_patch={"must_not_persist": True},
                        )
                    unchanged = self.store.get(str(item["item_id"]))
                    self.assertEqual(unchanged["version"], item["version"])
                    self.assertNotIn("must_not_persist", unchanged["payload"])
                    self.assertEqual(
                        len(self.store.audit(str(item["item_id"]))), len(audit_before)
                    )

    def test_approval_and_rejection_require_a_trimmed_reviewer_note(self) -> None:
        for target_status in ("approved", "rejected"):
            with self.subTest(target_status=target_status):
                item = self._item_in_status("pending")
                with self.assertRaisesRegex(
                    ValueError,
                    f"reviewer_note is required when transitioning to {target_status}",
                ):
                    self.store.revise(
                        str(item["item_id"]),
                        expected_version=int(item["version"]),
                        status=target_status,
                        reviewer_note="   ",
                    )
                unchanged = self.store.get(str(item["item_id"]))
                self.assertEqual(unchanged["status"], "pending")
                self.assertEqual(unchanged["version"], item["version"])

                revised = self.store.revise(
                    str(item["item_id"]),
                    expected_version=int(item["version"]),
                    status=target_status,
                    reviewer_note="  evidence checked  ",
                )
                self.assertEqual(revised["reviewer_note"], "evidence checked")

    def test_stats_returns_total_and_zero_filled_breakdowns(self) -> None:
        self.assertEqual(
            self.store.stats(),
            {
                "total": 0,
                "by_status": {
                    "draft": 0,
                    "pending": 0,
                    "approved": 0,
                    "rejected": 0,
                },
                "by_item_type": {"job_definition": 0, "ability_change": 0},
            },
        )

        draft = self.store.create(
            item_type="job_definition",
            payload={"role_name": "draft-role"},
            status="draft",
        )
        pending = self.store.create(
            item_type="job_definition",
            payload={"role_name": "pending-role"},
        )
        rejected = self.store.create(
            item_type="ability_change",
            payload={"skill": "SQL", "change": "weakened"},
        )
        self.store.revise(
            str(rejected["item_id"]),
            expected_version=int(rejected["version"]),
            status="rejected",
            reviewer_note="insufficient evidence",
        )
        approved = self.store.create(
            item_type="ability_change",
            payload={"skill": "RAG", "change": "strengthened"},
        )
        self.store.revise(
            str(approved["item_id"]),
            expected_version=int(approved["version"]),
            status="approved",
            reviewer_note="evidence confirmed",
        )

        self.assertEqual(
            self.store.stats(),
            {
                "total": 4,
                "by_status": {
                    "draft": 1,
                    "pending": 1,
                    "approved": 1,
                    "rejected": 1,
                },
                "by_item_type": {"job_definition": 2, "ability_change": 2},
            },
        )
        self.assertEqual(draft["status"], "draft")
        self.assertEqual(pending["status"], "pending")

    def test_stale_revision_still_raises_conflict_before_transition_checks(
        self,
    ) -> None:
        item = self._item_in_status("pending")
        self.store.revise(
            str(item["item_id"]),
            expected_version=int(item["version"]),
            status="approved",
            reviewer_note="evidence confirmed",
        )

        with self.assertRaisesRegex(ReviewConflict, "version conflict"):
            self.store.revise(
                str(item["item_id"]),
                expected_version=int(item["version"]),
                status="rejected",
                reviewer_note="stale decision",
            )

    def test_payload_and_note_size_limits_apply_inside_store(self) -> None:
        with self.assertRaisesRegex(ValueError, "payload exceeds"):
            self.store.create(
                item_type="job_definition",
                payload={"text": "x" * 1_000_001},
            )
        with self.assertRaisesRegex(ValueError, "reviewer_note exceeds"):
            self.store.create(
                item_type="job_definition",
                payload={"role_name": "RAG工程师"},
                reviewer_note="x" * 2_001,
            )
        self.assertEqual(self.store.stats()["total"], 0)


if __name__ == "__main__":
    unittest.main()
