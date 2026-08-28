"""Generate embeddings for the skill texts in ``skill_embedding.json``.

The script uses the OpenAI-compatible endpoint configured in ``.env`` and
stores vectors together with the source skill identifiers.  It is intentionally
separate from the text-building script so an already generated text file can
be embedded repeatedly without changing its contents.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_openai import OpenAIEmbeddings


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "data" / "learn_path_analysis" / "skill_embedding.json"
DEFAULT_OUTPUT = ROOT / "data" / "learn_path_analysis" / "skill_embeddings.json"
DEFAULT_ENV_FILE = ROOT / ".env"
DEFAULT_EXISTING_OUTPUT = ROOT / "data" / "skill_embedding" / "skill_embedding_value.json"


def load_input(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Load and validate the source embedding-text document."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"输入文件不存在: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"输入文件不是合法 JSON: {path}: {exc}") from exc

    records = payload.get("embeddings")
    if not isinstance(records, list):
        raise ValueError("输入 JSON 必须包含 embeddings 数组")
    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            raise ValueError(f"第 {index} 条记录不是对象")
        for field in ("id", "skill", "embedding_text"):
            if not isinstance(record.get(field), str) or not record[field].strip():
                raise ValueError(f"第 {index} 条记录缺少有效字段: {field}")
    return payload, records


def load_embedding_client(env_file: Path) -> tuple[OpenAIEmbeddings, str]:
    """Read embedding settings without ever printing the secret key."""
    if not env_file.exists():
        raise FileNotFoundError(f"环境变量文件不存在: {env_file}")
    load_dotenv(dotenv_path=env_file, override=False)

    required = ("OPENAI_API_KEY", "OPENAI_BASE_URL", "EMBEDDING_MODEL")
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise ValueError(".env 缺少必要配置: " + ", ".join(missing))

    model = os.environ["EMBEDDING_MODEL"]
    client = OpenAIEmbeddings(
        model=model,
        api_key=os.environ["OPENAI_API_KEY"],
        base_url=os.environ["OPENAI_BASE_URL"],
        # A moderate batch avoids oversized requests on OpenAI-compatible APIs.
        chunk_size=50,
        max_retries=3,
    )
    return client, model


def generate_output(
    records: list[dict[str, Any]],
    client: OpenAIEmbeddings,
    model: str,
    batch_size: int,
    source_name: str = "skill_embedding.json",
) -> dict[str, Any]:
    """Embed all records in batches and preserve source order and metadata."""
    if batch_size < 1:
        raise ValueError("batch_size 必须大于 0")

    texts = [record["embedding_text"] for record in records]
    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        vectors.extend(client.embed_documents(batch))

    if len(vectors) != len(records):
        raise RuntimeError(
            f"接口返回向量数量 {len(vectors)} 与输入数量 {len(records)} 不一致"
        )

    dimensions = {len(vector) for vector in vectors}
    if not dimensions or 0 in dimensions:
        raise RuntimeError("接口返回了空 embedding 向量")
    if len(dimensions) != 1:
        raise RuntimeError(f"接口返回的向量维度不一致: {sorted(dimensions)}")

    return {
        "schema_version": "1.0",
        "source_file": source_name,
        "embedding_model": model,
        "skill_count": len(records),
        "embedding_count": len(vectors),
        "dimension": dimensions.pop(),
        "embeddings": [
            {
                "id": record["id"],
                "skill": record["skill"],
                "embedding": vector,
            }
            for record, vector in zip(records, vectors)
        ],
    }


def append_missing_vectors(payload: dict[str, Any], existing_path: Path, client: OpenAIEmbeddings, model: str, batch_size: int) -> dict[str, Any]:
    existing = json.loads(existing_path.read_text(encoding="utf-8")) if existing_path.is_file() else {"embeddings": []}
    rows = list(existing.get("embeddings", []))
    known = {str(x.get("id")) for x in rows if isinstance(x, dict)}
    missing = [x for x in payload["embeddings"] if str(x.get("id")) not in known]
    vectors = []
    for start in range(0, len(missing), batch_size):
        vectors.extend(client.embed_documents([x["embedding_text"] for x in missing[start:start + batch_size]]))
    rows.extend({"id": x["id"], "skill": x["skill"], "embedding": v} for x, v in zip(missing, vectors))
    dims = {len(x["embedding"]) for x in rows if x.get("embedding")}
    if len(dims) != 1:
        raise RuntimeError(f"embedding dimensions are inconsistent: {sorted(dims)}")
    return {"schema_version": existing.get("schema_version", "1.0"), "source_file": payload.get("source_file", "skill_embedding_text.json"), "embedding_model": model, "skill_count": len(rows), "embedding_count": len(rows), "dimension": dims.pop(), "embeddings": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description="为技能文本生成 embedding 向量")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="技能文本 JSON")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="向量输出 JSON")
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE, help=".env 路径")
    parser.add_argument("--batch-size", type=int, default=50, help="每次请求的文本数量")
    parser.add_argument("--existing-output", type=Path, default=DEFAULT_EXISTING_OUTPUT)
    parser.add_argument("--append", action="store_true")
    args = parser.parse_args()

    source_payload, records = load_input(args.input)
    declared_count = source_payload.get("embedding_count")
    if declared_count is not None and declared_count != len(records):
        raise ValueError(
            f"输入声明 embedding_count={declared_count}，实际记录数为 {len(records)}"
        )
    client, model = load_embedding_client(args.env_file)
    result = append_missing_vectors(source_payload, args.existing_output, client, model, args.batch_size) if args.append else generate_output(records, client, model, args.batch_size, args.input.name)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"已写入 {result['embedding_count']} 条技能向量，"
        f"维度 {result['dimension']}：{args.output}"
    )


if __name__ == "__main__":
    main()
