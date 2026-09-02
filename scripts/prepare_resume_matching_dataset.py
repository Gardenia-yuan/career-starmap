"""Prepare a public resume-matching evaluation set from the Kaggle Resume Dataset.

The source CSV is the CC0 ``Resume Dataset`` (S. Bhawal, Kaggle), whose
records are public resume examples scraped from LiveCareer.  This script
keeps the resume text and source category, but removes direct contact data
before writing a JSONL file suitable for matching experiments.

Example:
    .venv/Scripts/python.exe scripts/prepare_resume_matching_dataset.py
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


DEFAULT_SOURCE = Path(__file__).resolve().parents[2] / "archive" / "Resume" / "Resume.csv"
DEFAULT_OUTPUT = Path("data/evaluation/public_tech_resumes_200.jsonl")
DEFAULT_MANIFEST = Path("data/evaluation/public_tech_resumes_200.manifest.json")

# The source examples sometimes contain contact details.  They are not useful
# for matching and should not be copied into the derived evaluation artifact.
EMAIL_RE = re.compile(r"\b[\w.!#$%&'*+/=?^`{|}~-]+@[\w.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d ()().-]{7,}\d)(?!\d)")
URL_RE = re.compile(r"\b(?:https?://|www\.)[^\s<>]+", re.IGNORECASE)

# The first category is the core IT group.  The remaining categories broaden
# coverage to engineering, digital media, design, and technology-adjacent
# application domains represented in the source dataset.
QUOTAS = {
    "INFORMATION-TECHNOLOGY": 80,
    "ENGINEERING": 30,
    "DIGITAL-MEDIA": 20,
    "DESIGNER": 20,
    "AVIATION": 15,
    "AUTOMOBILE": 10,
    "BANKING": 10,
    "FINANCE": 10,
    "BUSINESS-DEVELOPMENT": 5,
}

CATEGORY_LABELS = {
    "INFORMATION-TECHNOLOGY": "信息技术",
    "ENGINEERING": "工程技术",
    "DIGITAL-MEDIA": "数字媒体",
    "DESIGNER": "设计",
    "AVIATION": "航空",
    "AUTOMOBILE": "汽车技术",
    "BANKING": "银行与金融科技",
    "FINANCE": "金融技术",
    "BUSINESS-DEVELOPMENT": "商业发展",
}


def redact(text: str) -> str:
    """Remove direct identifiers while leaving technical evidence intact."""

    text = EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    text = PHONE_RE.sub("[REDACTED_PHONE]", text)
    text = URL_RE.sub("[REDACTED_URL]", text)
    return text.strip()


def stable_key(row: dict[str, str]) -> str:
    # Stable ordering makes the generated sample reproducible without relying
    # on the source CSV's incidental row order.
    value = f"{row.get('ID', '')}\0{row.get('Category', '')}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def choose_rows(rows: Iterable[dict[str, str]], quotas: dict[str, int]) -> list[dict[str, str]]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        category = (row.get("Category") or "").strip().upper()
        if category in quotas and (row.get("Resume_str") or "").strip():
            grouped[category].append(row)

    selected: list[dict[str, str]] = []
    for category, quota in quotas.items():
        candidates = sorted(grouped.get(category, []), key=stable_key)
        if len(candidates) < quota:
            raise ValueError(
                f"Category {category} has only {len(candidates)} usable rows; "
                f"{quota} are required."
            )
        selected.extend(candidates[:quota])
    return selected


def to_record(row: dict[str, str], index: int) -> dict[str, Any]:
    category = (row.get("Category") or "UNKNOWN").strip().upper()
    content = redact(row.get("Resume_str") or "")
    return {
        "id": f"public_resume_{index:04d}",
        "metadata": {
            "source_dataset": "Kaggle Resume Dataset",
            "source_record_id": str(row.get("ID") or ""),
            "source_category": category,
            "position": CATEGORY_LABELS.get(category, category),
            "license": "CC0 1.0 Universal (Public Domain Dedication)",
            "source_url": "https://www.kaggle.com/datasets/snehaanbhawal/resume-dataset",
        },
        "content": content,
    }


def write_jsonl(records: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_manifest(path: Path, source: Path, records: list[dict[str, Any]]) -> None:
    counts = Counter(item["metadata"]["source_category"] for item in records)
    manifest = {
        "dataset": "public_tech_resumes_200",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "name": "Resume Dataset",
            "publisher": "Snehaan Bhawal",
            "url": "https://www.kaggle.com/datasets/snehaanbhawal/resume-dataset",
            "license": "CC0 1.0 Universal (Public Domain Dedication)",
            "description": "Public resume examples scraped from LiveCareer; source metadata is retained for provenance.",
            "local_file": str(source),
        },
        "record_count": len(records),
        "category_counts": dict(counts),
        "selection": {
            "quotas": QUOTAS,
            "ordering": "SHA-256(ID + category), ascending, deterministic",
        },
        "privacy": {
            "redacted_fields": ["email addresses", "phone numbers", "URLs"],
            "replacement_tokens": ["[REDACTED_EMAIL]", "[REDACTED_PHONE]", "[REDACTED_URL]"],
        },
        "schema": {
            "id": "stable derived record identifier",
            "metadata": "source and category provenance",
            "content": "resume text with direct contact identifiers redacted",
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args()

    if not args.source.exists():
        parser.error(f"Source CSV not found: {args.source}")
    with args.source.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    selected = choose_rows(rows, QUOTAS)
    records = [to_record(row, index) for index, row in enumerate(selected, start=1)]
    write_jsonl(records, args.output)
    write_manifest(args.manifest, args.source, records)
    print(f"Wrote {len(records)} resumes to {args.output}")
    print(f"Wrote provenance manifest to {args.manifest}")
    print(dict(Counter(item["metadata"]["source_category"] for item in records)))


if __name__ == "__main__":
    main()
