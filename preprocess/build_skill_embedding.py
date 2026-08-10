"""Build embedding texts from skill description evidence records."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "data" / "learn_path_analysis" / "skill_description_evidence.json"
DEFAULT_OUTPUT = ROOT / "data" / "learn_path_analysis" / "skill_embedding.json"


def build_embedding_text(item: dict[str, Any]) -> str:
    """Flatten one evidence record into the text used for embedding."""
    skill = item["skill"]
    desc = item["description"]
    parts = [
        f"技能名称：{skill}",
        f"简介：{desc['brief']}",
        f"适用岗位：{'、'.join(desc['target_roles'])}",
        f"价值定位：{desc['value_proposition']}",
        f"典型应用：{'、'.join(desc['use_cases'])}",
        f"核心知识点：{'、'.join(desc['core_topics'])}",
    ]
    return "\n".join(parts)


def load_records(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    records = payload.get("descriptions")
    if not isinstance(records, list):
        raise ValueError("输入 JSON 必须包含 descriptions 数组")
    return records


def build_output(records: list[dict[str, Any]], source_name: str) -> dict[str, Any]:
    embeddings = []
    for index, item in enumerate(records, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"第 {index} 条描述不是对象")
        for field in ("id", "skill", "description"):
            if field not in item:
                raise ValueError(f"第 {index} 条描述缺少字段：{field}")
        embeddings.append(
            {
                "id": item["id"],
                "skill": item["skill"],
                "embedding_text": build_embedding_text(item),
            }
        )
    return {
        "schema_version": "1.0",
        "source_file": source_name,
        "skill_count": len(embeddings),
        "embedding_count": len(embeddings),
        "embeddings": embeddings,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build skill embedding texts")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    records = load_records(args.input)
    output = build_output(records, args.input.name)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {output['embedding_count']} embedding texts to {args.output}")


if __name__ == "__main__":
    main()
