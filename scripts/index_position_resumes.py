"""Index the generated resume corresponding to each selected position."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import unicodedata


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ROOT = PROJECT_ROOT / "data/evaluation/llm_gen"
DEFAULT_MANIFEST = DEFAULT_ROOT / "top207岗位抽样清单.json"
DEFAULT_OUTPUT = DEFAULT_ROOT / "top207岗位简历索引.json"
DEFAULT_JSONL_OUTPUT = DEFAULT_ROOT / "top207岗位简历索引.jsonl"
DEFAULT_REVIEW_OUTPUT = DEFAULT_ROOT / "top207岗位简历索引.md"
_EXCLUDED_ROOT_FILES = {
    "top207岗位名称.md",
    "岗位名称结构化清单.md",
    "新一代信息技术岗位出现次数统计.md",
    "新一代信息技术岗位分布按CSV对比.md",
    "新一代信息技术岗位名称清单.md",
}


def title_key(value: str) -> str:
    """Normalize whitespace and punctuation for resume filename matching."""
    value = unicodedata.normalize("NFKC", str(value)).casefold()
    # Resume filenames use '-' where the catalog uses '/' for composite titles.
    value = value.replace("-", "/")
    value = re.sub(r"\s+", "", value)
    # A leading dot in .NET is often omitted from the filename; keep + and #
    # because they distinguish C++ and C# roles.
    value = value.lstrip(".")
    return value


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()[:16]


def index_resume_files(root: Path) -> dict[str, list[Path]]:
    indexed: dict[str, list[Path]] = {}
    for path in root.rglob("*.md"):
        if path.parent == root or path.name in _EXCLUDED_ROOT_FILES:
            continue
        indexed.setdefault(title_key(path.stem), []).append(path)
    for paths in indexed.values():
        paths.sort(key=lambda path: path.relative_to(root).as_posix())
    return indexed


def build_index(root: Path, manifest_path: Path) -> dict[str, object]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    file_index = index_resume_files(root)
    positions: list[dict[str, object]] = []
    missing: list[str] = []
    ambiguous: list[str] = []
    for item in manifest.get("positions", []):
        canonical = str(item["canonical_position"])
        names = [canonical] + [str(value) for value in item.get("exact_match_titles", [])]
        candidates: list[Path] = []
        for name in names:
            candidates.extend(file_index.get(title_key(name), []))
        candidates = list(dict.fromkeys(candidates))
        if not candidates:
            missing.append(canonical)
        if len(candidates) > 1:
            ambiguous.append(canonical)
        relative_paths = [path.relative_to(root).as_posix() for path in candidates]
        primary = candidates[0] if candidates else None
        sample_ids = list(item.get("sample_ids", []))
        positions.append(
            {
                "rank": item["rank"],
                "canonical_position": canonical,
                "hit_count": item["hit_count"],
                "candidate_pool_count": item["candidate_pool_count"],
                "selected_sample_count": item["selected_count"],
                "sample_ids": sample_ids,
                "sample_records_file": "top207岗位抽样记录.jsonl",
                "resume_path": relative_paths[0] if relative_paths else None,
                "resume_candidates": relative_paths,
                "resume_count": len(relative_paths),
                "resume_sha256_prefix": file_digest(primary) if primary else None,
                "match_status": (
                    "matched"
                    if len(relative_paths) == 1
                    else "ambiguous"
                    if relative_paths
                    else "missing"
                ),
            }
        )
    return {
        "schema_version": "1.0",
        "source_position_manifest": manifest_path.relative_to(PROJECT_ROOT).as_posix(),
        "resume_root": root.relative_to(PROJECT_ROOT).as_posix(),
        "position_count": len(positions),
        "matched_position_count": sum(item["match_status"] == "matched" for item in positions),
        "ambiguous_position_count": len(ambiguous),
        "missing_position_count": len(missing),
        "ambiguous_positions": ambiguous,
        "missing_positions": missing,
        "selection_policy": "resume_path 为排序后的主路径；resume_candidates 保留同名岗位的全部简历，不静默丢弃重名文件。",
        "positions": positions,
    }


def render_review(payload: dict[str, object]) -> str:
    lines = [
        "# Top-207 岗位对应简历索引",
        "",
        f"共记录 {payload['position_count']} 个岗位；唯一匹配 {payload['matched_position_count']} 个，"
        f"多份候选 {payload['ambiguous_position_count']} 个，缺失 {payload['missing_position_count']} 个。",
        "",
        "`简历路径`是默认主路径；同名岗位的其他简历保留在 `候选简历` 列。",
        "",
        "| 排名 | 规范岗位 | 命中数 | 抽样数 | 状态 | 简历路径 | 候选简历数 |",
        "| ---: | --- | ---: | ---: | --- | --- | ---: |",
    ]
    for item in payload["positions"]:
        paths = "；".join(item["resume_candidates"]) or "无"
        lines.append(
            f"| {item['rank']} | {item['canonical_position']} | {item['hit_count']:,} | "
            f"{item['selected_sample_count']} | {item['match_status']} | {paths} | "
            f"{item['resume_count']} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--jsonl-output", type=Path, default=DEFAULT_JSONL_OUTPUT)
    parser.add_argument("--review-output", type=Path, default=DEFAULT_REVIEW_OUTPUT)
    args = parser.parse_args()

    payload = build_index(args.root, args.manifest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    args.jsonl_output.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in payload["positions"]),
        encoding="utf-8",
    )
    args.review_output.write_text(render_review(payload), encoding="utf-8")
    print(
        f"Indexed {payload['position_count']} positions: "
        f"{payload['matched_position_count']} unique, "
        f"{payload['ambiguous_position_count']} ambiguous, "
        f"{payload['missing_position_count']} missing."
    )
    print(f"Wrote {args.output}.")
    print(f"Wrote {args.jsonl_output}.")
    print(f"Wrote {args.review_output}.")


if __name__ == "__main__":
    main()
