"""Build embedding texts from skill description evidence records."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
import sys


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "data" / "learn_path_analysis" / "skill_description_evidence.json"
DEFAULT_OUTPUT = ROOT / "data" / "learn_path_analysis" / "skill_embedding.json"
DEFAULT_EXISTING = ROOT / "data" / "skill_embedding" / "skill_embedding_text.json"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from rag.config import SKILL_PATTERNS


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


def build_dynamic_records(description_records: list[dict[str, Any]], existing_path: Path) -> list[dict[str, Any]]:
    """Preserve existing records and append every skill in SKILL_PATTERNS."""
    by_skill = {str(x.get("skill")): x for x in description_records if isinstance(x, dict)}
    result = []
    if existing_path.is_file():
        old = json.loads(existing_path.read_text(encoding="utf-8"))
        result = [x for x in old.get("embeddings", []) if isinstance(x, dict) and x.get("skill") and x.get("embedding_text")]
    existing = {x["skill"] for x in result}
    next_id = len(result) + 1
    for skill in SKILL_PATTERNS:
        if skill in existing:
            continue
        source = by_skill.get(skill)
        if source and isinstance(source.get("description"), dict):
            item = {"id": source.get("id") or f"desc-{next_id:03d}", "skill": skill, "description": source["description"]}
            text = build_embedding_text(item)
        else:
            text = f"技能名称：{skill}\n简介：{skill} 技能及其相关工程实践。\n核心知识点：{skill}\n说明：技能描述证据尚未补充。"
            item = {"id": f"skill-{next_id:03d}", "skill": skill}
        result.append({"id": item["id"], "skill": skill, "embedding_text": text})
        next_id += 1
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Build skill embedding texts")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--existing", type=Path, default=DEFAULT_EXISTING)
    parser.add_argument("--dynamic", action="store_true")
    args = parser.parse_args()

    records = load_records(args.input)
    if args.dynamic:
        rows = build_dynamic_records(records, args.existing)
        output = {"schema_version": "1.0", "source_file": args.input.name, "skill_count": len(rows), "embedding_count": len(rows), "embeddings": rows}
    else:
        output = build_output(records, args.input.name)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {output['embedding_count']} embedding texts to {args.output}")


if __name__ == "__main__":
    main()
