"""职责/场景验证智能体不可用时的轻量向量语义回退。"""

from __future__ import annotations

import math
import re
import json
from typing import Any, Iterable, Sequence

from .models import JobRecord
from .io import write_chain_log  # 引入全局函数


_TOKEN_PATTERN = re.compile(r"[\u4e00-\u9fff]|[A-Za-z][A-Za-z0-9+.#_-]*|\S")


def token_windows(text: str, window_tokens: int = 400, overlap_tokens: int = 64) -> list[str]:
    """按近似 tokenizer 单元滑窗，400/64 默认值低于 512 token 模型上限。"""

    if window_tokens <= 0 or not 0 <= overlap_tokens < window_tokens:
        raise ValueError("window_tokens 必须为正，且 overlap_tokens 必须小于窗口长度")
    tokens = _TOKEN_PATTERN.findall(text or "")
    if not tokens:
        return []
    step = window_tokens - overlap_tokens
    windows: list[str] = []
    for start in range(0, len(tokens), step):
        segment = tokens[start : start + window_tokens]
        if not segment:
            break
        windows.append(" ".join(segment))
        if start + window_tokens >= len(tokens):
            break
    return windows


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    numerator = sum(float(a) * float(b) for a, b in zip(left, right))
    left_norm = math.sqrt(sum(float(value) ** 2 for value in left))
    right_norm = math.sqrt(sum(float(value) ** 2 for value in right))
    return numerator / (left_norm * right_norm) if left_norm and right_norm else 0.0


class SlidingWindowSemanticVerifier:
    """用 LLMClient.encode_text 编码所有窗口，并取每条 JD 的最大余弦相似度。"""

    def __init__(
        self,
        encoder: Any | None = None,
        window_tokens: int = 400,
        overlap_tokens: int = 64,
        threshold: float = 0.62,
    ):
        self.encoder = encoder
        self.window_tokens = window_tokens
        self.overlap_tokens = overlap_tokens
        self.threshold = threshold

    def _get_encoder(self) -> Any:
        if self.encoder is None:
            from .llm_client import LLMClient

            self.encoder = LLMClient()
        return self.encoder

    def verify(self, candidates: Iterable[dict[str, Any]], records: Iterable[JobRecord]) -> list[dict[str, Any]]:
        records = list(records)
        candidates = list(candidates)
        if not candidates:
            return []
        texts: list[str] = []
        windows_by_record: dict[str, list[str]] = {}
        for record in records:
            windows = token_windows(record.text, self.window_tokens, self.overlap_tokens)
            windows_by_record[record.evidence_id] = windows
            texts.extend(windows)
        if not texts:
            return [self._unavailable(candidate, "未找到可编码的JD文本") for candidate in candidates]
        try:
            encoder = self._get_encoder()
            vectors = encoder.encode_text([candidate["text"] for candidate in candidates] + texts)
            vectors = [vector.tolist() if hasattr(vector, "tolist") else list(vector) for vector in vectors]
        except Exception as exc:
            return [self._unavailable(candidate, f"轻量语义模型不可用：{type(exc).__name__}") for candidate in candidates]

        candidate_vectors = vectors[: len(candidates)]
        window_vectors = vectors[len(candidates) :]
        offset = 0
        record_vectors: dict[str, list[Sequence[float]]] = {}
        for record in records:
            count = len(windows_by_record[record.evidence_id])
            record_vectors[record.evidence_id] = window_vectors[offset : offset + count]
            offset += count

        results = []
        for candidate, candidate_vector in zip(candidates, candidate_vectors):
            jd_scores = {
                evidence_id: max((_cosine(candidate_vector, window) for window in windows), default=0.0)
                for evidence_id, windows in record_vectors.items()
            }
            best_score = max(jd_scores.values(), default=0.0)
            evidence_ids = [
                evidence_id
                for evidence_id, score in sorted(jd_scores.items(), key=lambda item: item[1], reverse=True)
                if score >= max(self.threshold, best_score - 0.05)
            ][:3]
            results.append(
                {
                    "kind": candidate["kind"],
                    "text": candidate["text"],
                    "status": "已验证" if best_score >= self.threshold and evidence_ids else "待审核",
                    "evidence_ids": evidence_ids,
                    "semantic_confidence": round(best_score, 3),
                    "jd_match_scores": {key: round(value, 3) for key, value in jd_scores.items()},
                    "verification_method": "sliding_window_embedding",
                    "window_tokens": self.window_tokens,
                    "overlap_tokens": self.overlap_tokens,
                }
            )

        write_chain_log(
            agent_name="sliding_window_embedding_verifier",
            input_data={
                "candidates": candidates,
                "records": [record.to_dict() for record in records],
                "window_tokens": self.window_tokens,
                "overlap_tokens": self.overlap_tokens,
                "threshold": self.threshold,
            },
            model_raw=json.dumps(results, ensure_ascii=False, indent=2)
        )
        return results

    @staticmethod
    def _unavailable(candidate: dict[str, Any], reason: str) -> dict[str, Any]:
        return {
            "kind": candidate["kind"],
            "text": candidate["text"],
            "status": "待审核",
            "evidence_ids": [],
            "semantic_confidence": 0.0,
            "verification_method": "sliding_window_embedding_unavailable",
            "reason": reason,
        }
