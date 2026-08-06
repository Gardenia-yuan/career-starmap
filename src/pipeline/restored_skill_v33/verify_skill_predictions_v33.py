"""V3.3 independent per-entity evidence verifier.

The verifier receives only the JD text, existing predictions, local evidence,
and structural features.  It cannot add candidates or silently rewrite spans.
Flash and Pro verdicts are stored separately so several gold-free consensus
policies can be compared on a development set before freezing a new version.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

try:
    from .apply_v33_requirement_section_gate import clean, decide_prediction
except ImportError:  # Support direct script execution.
    from apply_v33_requirement_section_gate import clean, decide_prediction


ROOT = Path(__file__).resolve().parent
DEFAULT_TEST = (
    ROOT
    / "outputs"
    / "semantic_normalization_v3_0"
    / "NEWTEST_skill_entity_gold_v5_repaired.csv"
)
DEFAULT_PREDICTIONS = (
    ROOT
    / "outputs"
    / "tiered_skill_extraction_v3_1_generalized"
    / "tiered_predictions_generalized_review.json"
)
DEFAULT_OUT = ROOT / "outputs" / "v3_3_entity_verifier_dev200"
BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
FLASH_MODEL = os.getenv("DEEPSEEK_FLASH_MODEL", "deepseek-v4-flash")
PRO_MODEL = os.getenv("DEEPSEEK_PRO_MODEL", "deepseek-v4-pro")
ACTIVE_THRESHOLD = 0.85


VERIFIER_SYSTEM = """你是招聘JD技术技能实体的逐项证据复核器。输入给出岗位名和若干已经存在的候选，每项包含原文边界、局部原句、来源、类型和所在结构。你只能逐项判定，禁止新增候选，禁止改变candidate_id。

accept标准：
1. hard_skill必须是可复用的技术、工具、语言、框架、算法/模型名称、协议、硬件、平台、技术理论或明确技术体系；
2. method_capability必须是“技术对象+专业方法/操作”的完整能力，如性能测试、模型部署、数据清洗，不能只是动作；
3. 原句明确把它作为任职技能、经验、知识、优先条件，或者在职责中明确表明完成工作所需的具体技术/完整专业方法；
4. 边界必须自身构成独立技能。技术专名可保留原子边界；固定复合名称不得截断；
5. 同句出现更具体子技能时，宽泛父概念只有被单独列为要求才保留。

reject标准：
1. 职责动作、项目阶段、产出结果、业务目标、岗位名称、行业场景、软技能；
2. 孤立的开发、设计、分析、优化、部署、测试、调试、验证、评估、训练、预测、推荐、标注、实施等动作；
3. 缺少具体对象的宽泛概念，或从工具/平台/完整能力短语中截断出的局部词；
4. 仅因字典、向量候选或岗位领域而推断，原句没有该独立技能含义；
5. 公司产品名、业务系统名或项目名，除非原句明确要求掌握它作为通用技术平台。

uncertain只用于证据确实两可，不能用来回避判断。每个输入candidate_id必须且只能返回一次。输出严格JSON：
{"verdicts":[{"candidate_id":"原ID","decision":"accept或reject或uncertain","confidence":0到1,"evidence":"输入原句中的短证据","reason":"不超过35字"}]}"""


PRO_REVIEW_SYSTEM = """你是技术技能实体的反方终审员。输入含JD候选和Flash初审。你的任务是独立复核，并重点寻找两类错误：把职责动作/宽泛概念误留为技能，以及把职责中真实具体技术或完整专业方法误删。你只能对已有candidate_id判定，禁止新增或改写边界。

accept：原文中该边界确实是可复用的具体技术技能，或有技术对象的完整专业方法；职责区中的具体技术也可接受，但普通动作、业务目标和产出不可接受。
reject：边界本身不是独立技能、过宽、被完整短语包含、只是动作/场景/结果，或需要靠岗位常识推断。
uncertain：仅用于证据真正不足。

不要顺从Flash结论；逐项给出独立判断。每个candidate_id必须且只能返回一次。严格输出JSON：
{"verdicts":[{"candidate_id":"原ID","decision":"accept或reject或uncertain","confidence":0到1,"evidence":"输入原句中的短证据","reason":"不超过35字"}]}"""


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def candidate_id(test_id: str, index: int, span: str) -> str:
    digest = hashlib.sha256(f"{test_id}\n{index}\n{span}".encode("utf-8")).hexdigest()
    return digest[:16]


def build_jobs(test_path: Path, predictions_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    tests = {clean(row.get("测试ID")): row for row in read_csv(test_path)}
    payload = json.loads(predictions_path.read_text(encoding="utf-8"))
    jobs = []
    for item in payload.get("items", []):
        test_id = clean(item.get("test_id"))
        source = tests.get(test_id)
        if source is None:
            raise KeyError(f"prediction test_id missing from input: {test_id}")
        description = clean(source.get("职位描述"))
        candidates = []
        for index, skill in enumerate(item.get("skills", [])):
            if float(skill.get("confidence") or 0) < ACTIVE_THRESHOLD:
                continue
            span = clean(skill.get("raw_span"))
            structural = decide_prediction(description, span)
            candidates.append(
                {
                    "candidate_id": candidate_id(test_id, index, span),
                    "raw_span": span,
                    "label_type": clean(skill.get("label_type")),
                    "source": clean(skill.get("source")),
                    "original_confidence": float(skill.get("confidence") or 0),
                    "technical_object": clean(skill.get("technical_object")),
                    "section_role": structural["section_role"],
                    "section_signal": structural["decision"],
                    "local_evidence": structural["evidence"][:320],
                    "original_index": index,
                }
            )
        if candidates:
            jobs.append(
                {
                    "test_id": test_id,
                    "title": clean(source.get("招聘岗位")),
                    "candidates": candidates,
                }
            )
    return jobs, payload


def post_json(url: str, body: dict[str, Any], api_key: str, timeout: int = 180) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail[:1000]}") from exc


def parse_verdicts(response: dict[str, Any], allowed: set[str]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    content = (response["choices"][0]["message"].get("content") or "").strip()
    content = re.sub(r"^```(?:json)?\s*", "", content)
    content = re.sub(r"\s*```$", "", content)
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end < start:
        raise ValueError("model did not return a JSON object")
    parsed = json.loads(content[start : end + 1])
    rows = parsed.get("verdicts")
    if not isinstance(rows, list):
        raise ValueError("verdicts is not a list")
    best = {}
    for row in rows:
        cid = clean(row.get("candidate_id"))
        decision = clean(row.get("decision")).lower()
        if cid not in allowed or decision not in {"accept", "reject", "uncertain"}:
            continue
        confidence = max(0.0, min(1.0, float(row.get("confidence") or 0)))
        best[cid] = {
            "candidate_id": cid,
            "decision": decision,
            "confidence": confidence,
            "evidence": clean(row.get("evidence"))[:160],
            "reason": clean(row.get("reason"))[:100],
        }
    # Missing verdicts are kept visible as uncertain rather than silently rejected.
    for cid in allowed:
        best.setdefault(
            cid,
            {
                "candidate_id": cid,
                "decision": "uncertain",
                "confidence": 0.0,
                "evidence": "",
                "reason": "模型漏返回该候选",
            },
        )
    usage = response.get("usage") or {}
    return list(best.values()), {
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "prompt_cache_hit_tokens": int(usage.get("prompt_cache_hit_tokens") or 0),
        "prompt_cache_miss_tokens": int(usage.get("prompt_cache_miss_tokens") or 0),
    }


def compact_job(job: dict[str, Any], flash: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    candidates = []
    for row in job["candidates"]:
        compact = {key: value for key, value in row.items() if key != "original_index"}
        if flash is not None:
            verdict = flash.get(row["candidate_id"], {})
            compact["flash_decision"] = verdict.get("decision", "uncertain")
            compact["flash_reason"] = verdict.get("reason", "")
        candidates.append(compact)
    return {"test_id": job["test_id"], "title": job["title"], "candidates": candidates}


async def call_job(
    job: dict[str, Any],
    model: str,
    system: str,
    api_key: str,
    cache_dir: Path,
    semaphore: asyncio.Semaphore,
    flash: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, int]]:
    user = compact_job(job, flash)
    fingerprint = hashlib.sha256(
        (model + "\n" + system + "\n" + json.dumps(user, ensure_ascii=False, sort_keys=True)).encode("utf-8")
    ).hexdigest()[:16]
    cache_path = cache_dir / fingerprint / f"{job['test_id']}.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        return cached["result"], cached.get("usage", {})
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(user, ensure_ascii=False, separators=(",", ":"))},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0,
        "max_tokens": 6000,
        "thinking": {"type": "disabled"},
    }
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            async with semaphore:
                response = await asyncio.to_thread(
                    post_json, f"{BASE_URL.rstrip('/')}/chat/completions", body, api_key
                )
            verdicts, usage = parse_verdicts(
                response, {row["candidate_id"] for row in job["candidates"]}
            )
            result = {"test_id": job["test_id"], "verdicts": verdicts}
            cache_path.write_text(
                json.dumps({"result": result, "usage": usage}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            return result, usage
        except Exception as exc:
            last_error = exc
            if attempt < 2:
                await asyncio.sleep(1.5 * (2**attempt))
    raise RuntimeError(f"{model} failed on {job['test_id']}: {last_error}") from last_error


def aggregate_usage(rows: Iterable[dict[str, int]]) -> dict[str, int]:
    total: defaultdict[str, int] = defaultdict(int)
    for row in rows:
        for key, value in row.items():
            total[key] += int(value)
    return dict(total)


def estimated_cost(usage: dict[str, int], kind: str) -> float:
    hit = usage.get("prompt_cache_hit_tokens", 0)
    miss = usage.get("prompt_cache_miss_tokens", 0)
    if not hit and not miss:
        miss = usage.get("prompt_tokens", 0)
    if kind == "flash":
        return hit / 1_000_000 * 0.02 + miss / 1_000_000 * 1 + usage.get("completion_tokens", 0) / 1_000_000 * 2
    return hit / 1_000_000 * 0.03 + miss / 1_000_000 * 3 + usage.get("completion_tokens", 0) / 1_000_000 * 6


async def run_stage(
    jobs: list[dict[str, Any]],
    output_dir: Path,
    stage: str,
    concurrency: int,
    max_candidates_per_request: int = 20,
) -> dict[str, Any]:
    api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("DEEPSEEK_API_KEY is not set")
    if stage == "flash":
        model, system, prior, kind = FLASH_MODEL, VERIFIER_SYSTEM, None, "flash"
    else:
        model, system, kind = PRO_MODEL, PRO_REVIEW_SYSTEM, "pro"
        flash_payload = json.loads((output_dir / "flash_verdicts.json").read_text(encoding="utf-8"))
        prior = {
            row["candidate_id"]: row
            for item in flash_payload["items"]
            for row in item["verdicts"]
        }
    cache_dir = output_dir / "cache" / stage
    cached_test_ids = {path.stem for path in cache_dir.rglob("*.json")} if cache_dir.exists() else set()
    stage_jobs = []
    for job in jobs:
        # Preserve original job shapes that already have a cache entry.  Only
        # split unfinished long jobs, so completed calls are never paid twice.
        if job["test_id"] in cached_test_ids or len(job["candidates"]) <= max_candidates_per_request:
            stage_jobs.append(job)
            continue
        for start in range(0, len(job["candidates"]), max_candidates_per_request):
            stage_jobs.append(
                {
                    **job,
                    "candidates": job["candidates"][start : start + max_candidates_per_request],
                }
            )
    semaphore = asyncio.Semaphore(concurrency)
    responses = await asyncio.gather(
        *(
            call_job(job, model, system, api_key, cache_dir, semaphore, prior)
            for job in stage_jobs
        )
    )
    combined: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for result, _ in responses:
        combined[result["test_id"]].extend(result["verdicts"])
    items = [
        {"test_id": test_id, "verdicts": verdicts}
        for test_id, verdicts in combined.items()
    ]
    usage = aggregate_usage(usage for _, usage in responses)
    payload = {
        "stage": stage,
        "model": model,
        "test_count": len(items),
        "request_count": len(stage_jobs),
        "max_candidates_per_unfinished_request": max_candidates_per_request,
        "candidate_count": sum(len(item["verdicts"]) for item in items),
        "decision_counts": dict(
            Counter(row["decision"] for item in items for row in item["verdicts"])
        ),
        "usage": usage,
        "estimated_cost_cny": estimated_cost(usage, kind),
        "items": items,
    }
    (output_dir / f"{stage}_verdicts.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return payload


def keep_by_policy(policy: str, flash: dict[str, Any], pro: dict[str, Any] | None) -> bool:
    f = flash["decision"]
    p = pro["decision"] if pro else "uncertain"
    if policy == "flash_accept":
        return f == "accept"
    if policy == "pro_accept":
        return p == "accept"
    if policy == "consensus_intersection":
        return f == "accept" and p == "accept"
    if policy == "consensus_union":
        return f == "accept" or p == "accept"
    if policy == "reject_consensus":
        return not (f == "reject" and p == "reject")
    raise ValueError(policy)


def finalize(
    jobs: list[dict[str, Any]],
    source_payload: dict[str, Any],
    output_dir: Path,
) -> dict[str, Any]:
    flash_payload = json.loads((output_dir / "flash_verdicts.json").read_text(encoding="utf-8"))
    pro_path = output_dir / "pro_verdicts.json"
    pro_payload = json.loads(pro_path.read_text(encoding="utf-8")) if pro_path.exists() else None
    flash = {row["candidate_id"]: row for item in flash_payload["items"] for row in item["verdicts"]}
    pro = (
        {row["candidate_id"]: row for item in pro_payload["items"] for row in item["verdicts"]}
        if pro_payload
        else {}
    )
    job_by_id = {job["test_id"]: job for job in jobs}
    policies = ["flash_accept"]
    if pro_payload:
        policies.extend(["pro_accept", "consensus_intersection", "consensus_union", "reject_consensus"])
    reports = {}
    for policy in policies:
        policy_dir = output_dir / policy
        policy_dir.mkdir(parents=True, exist_ok=True)
        final_items = []
        kept_count = 0
        for item in source_payload.get("items", []):
            test_id = clean(item.get("test_id"))
            job = job_by_id.get(test_id)
            candidate_by_index = {
                row["original_index"]: row for row in (job or {}).get("candidates", [])
            }
            kept = []
            for index, skill in enumerate(item.get("skills", [])):
                candidate = candidate_by_index.get(index)
                if candidate is None:
                    # Below the active evaluation threshold; preserve it so the
                    # verifier does not alter unrelated threshold sweeps.
                    kept.append(skill)
                    continue
                cid = candidate["candidate_id"]
                if keep_by_policy(policy, flash[cid], pro.get(cid)):
                    kept.append(
                        {
                            **skill,
                            "verification_policy": policy,
                            "flash_verdict": flash[cid]["decision"],
                            "pro_verdict": pro.get(cid, {}).get("decision", ""),
                        }
                    )
                    kept_count += 1
            final_items.append({**item, "skills": kept})
        payload = {
            **source_payload,
            "pipeline": source_payload.get("pipeline", "") + f" -> v3_3_entity_verifier:{policy}",
            "entity_verifier": {
                "version": "v3_3_entity_verifier_1",
                "policy": policy,
                "gold_consulted": False,
                "flash_cost_cny": flash_payload["estimated_cost_cny"],
                "pro_cost_cny": pro_payload["estimated_cost_cny"] if pro_payload else 0,
            },
            "items": final_items,
        }
        (policy_dir / "tiered_predictions.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        reports[policy] = {"kept_active_candidates": kept_count, "output": str(policy_dir)}
    report = {
        "version": "v3_3_entity_verifier_1",
        "candidate_count": len(flash),
        "flash_cost_cny": flash_payload["estimated_cost_cny"],
        "pro_cost_cny": pro_payload["estimated_cost_cny"] if pro_payload else 0,
        "policies": reports,
    }
    (output_dir / "finalization_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("flash", "pro", "finalize", "all"))
    parser.add_argument("--input", default=str(DEFAULT_TEST))
    parser.add_argument("--predictions", default=str(DEFAULT_PREDICTIONS))
    parser.add_argument("--output", default=str(DEFAULT_OUT))
    parser.add_argument("--concurrency", type=int, default=4)
    args = parser.parse_args()
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    jobs, source_payload = build_jobs(Path(args.input), Path(args.predictions))
    if args.phase in {"flash", "all"}:
        print(json.dumps(asyncio.run(run_stage(jobs, output_dir, "flash", args.concurrency)), ensure_ascii=False, indent=2))
    if args.phase in {"pro", "all"}:
        print(json.dumps(asyncio.run(run_stage(jobs, output_dir, "pro", args.concurrency)), ensure_ascii=False, indent=2))
    if args.phase in {"finalize", "all"}:
        print(json.dumps(finalize(jobs, source_payload, output_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
