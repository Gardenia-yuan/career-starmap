from __future__ import annotations

import csv
import hashlib
import heapq
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
OUT_DIR = ROOT / "data" / "evaluation" / "challenge_cup_ai_2022_2026_200"
SEED = "challenge-cup-ai-official-200-v2-20260726"

YEARS = range(2022, 2027)
QUOTAS = {
    "算法与模型": 14,
    "视觉语言与多模态": 10,
    "智能驾驶与机器人": 8,
    "AI工程化与应用": 8,
}
HARD_QUOTAS = {
    "算法与模型": 3,
    "视觉语言与多模态": 2,
    "智能驾驶与机器人": 2,
    "AI工程化与应用": 1,
}

AI_TITLE_RE = re.compile(
    r"算法|机器学习|深度学习|人工智能|(?:^|[^A-Za-z])AI(?:[^A-Za-z]|$)|"
    r"大模型|AIGC|LLM|NLP|自然语言|计算机视觉|机器视觉|视觉|图像|"
    r"语音识别|推荐|搜索|广告排序|数据科学家|知识图谱|多模态|"
    r"智能驾驶|自动驾驶|机器人|SLAM|感知|决策规划|运筹优化|智能决策",
    re.I,
)
AI_BODY_RE = re.compile(
    r"机器学习|深度学习|人工智能|大模型|大语言模型|AIGC|LLM|NLP|自然语言处理|"
    r"计算机视觉|机器视觉|图像识别|目标检测|语音识别|推荐算法|搜索算法|"
    r"知识图谱|多模态|强化学习|神经网络|生成式|智能体|Agent|RAG|"
    r"Transformer|BERT|GPT|Diffusion|TensorFlow|PyTorch|OpenCV|YOLO|"
    r"自动驾驶|智能驾驶|机器人|SLAM|ADAS|感知算法|路径规划|模型训练|"
    r"模型微调|模型部署|模型推理|MLOps",
    re.I,
)
EXCLUDED_TITLE_RE = re.compile(
    r"销售|商务|客服|行政|人事|财务|会计|招聘|采购|教师|讲师|医生|护士|"
    r"市场|运营|主播|编辑|文员|前台|渠道|客户经理|项目申报",
    re.I,
)
TECH_ROLE_RE = re.compile(
    r"工程师|研究员|科学家|架构师|开发|研发|产品经理|技术专家|技术负责人|"
    r"算法|研究岗|技术岗",
    re.I,
)
RESPONSIBILITY_RE = re.compile(r"负责|职责|岗位职责|工作职责|参与|开发|设计|优化|训练|部署")
REQUIREMENT_RE = re.compile(r"任职要求|岗位要求|职位要求|资格要求|熟悉|掌握|具备|经验")

SKILL_PATTERNS = [
    "Python", "C++", "C#", "Java", "Go", "SQL", "MATLAB", "Linux", "Git",
    "TensorFlow", "PyTorch", "Keras", "PaddlePaddle", "MindSpore", "OpenCV",
    "YOLO", "Transformer", "BERT", "GPT", "RAG", "LangChain", "LLM", "NLP",
    "CNN", "LSTM", "GAN", "XGBoost", "SVM", "CUDA", "TensorRT", "Docker",
    "Kubernetes", "K8s", "Spark", "Flink", "Hadoop", "Kafka", "ROS", "ROS2",
    "SLAM", "ADAS", "MLOps", "Milvus", "Elasticsearch", "Redis", "MySQL",
    "机器学习", "深度学习", "强化学习", "自然语言处理", "计算机视觉", "机器视觉",
    "图像识别", "目标检测", "语音识别", "推荐算法", "搜索算法", "知识图谱",
    "多模态", "大模型", "生成式人工智能", "模型训练", "模型微调", "模型部署",
    "模型推理", "数据结构", "算法", "概率统计", "线性代数", "运筹优化",
]


def norm(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def distinct_matches(patterns: list[str], text: str) -> list[str]:
    lower = text.lower()
    return sorted({term for term in patterns if term.lower() in lower}, key=str.lower)


def ai_terms(text: str) -> list[str]:
    return sorted({m.group(0).strip() for m in AI_BODY_RE.finditer(text)}, key=str.lower)


def classify(title: str, desc: str) -> str:
    text = f"{title} {desc}"
    if re.search(r"NLP|自然语言|语音|计算机视觉|机器视觉|图像|视觉|OCR|大模型|LLM|AIGC|多模态|知识图谱", title, re.I):
        return "视觉语言与多模态"
    if re.search(r"自动驾驶|智能驾驶|机器人|SLAM|ADAS|感知|路径规划|决策规划|无人车|无人机", title, re.I):
        return "智能驾驶与机器人"
    if re.search(r"AI平台|人工智能平台|算法平台|MLOps|AI产品|人工智能产品|数据科学家|AI应用|人工智能应用|AI后端|AI 后端", title, re.I):
        return "AI工程化与应用"
    if re.search(
        r"NLP|自然语言|语音识别|计算机视觉|机器视觉|图像|视觉|OCR|"
        r"大模型|LLM|AIGC|多模态|知识图谱|Transformer|BERT|GPT|RAG",
        text,
        re.I,
    ):
        return "视觉语言与多模态"
    if re.search(
        r"AI平台|人工智能平台|算法平台|MLOps|模型部署|模型推理|推理引擎|"
        r"AI产品|人工智能产品|数据科学家|智能系统|AI应用|大模型应用",
        text,
        re.I,
    ):
        return "AI工程化与应用"
    return "算法与模型"


def valid_record(title: str, desc: str) -> tuple[bool, list[str], list[str]]:
    if not title or len(title) > 60 or len(desc) < 260 or len(desc) > 6000:
        return False, [], []
    title_is_ai = bool(AI_TITLE_RE.search(title))
    if not title_is_ai or not TECH_ROLE_RE.search(title) or EXCLUDED_TITLE_RE.search(title):
        return False, [], []
    terms = ai_terms(f"{title} {desc}")
    skills = distinct_matches(SKILL_PATTERNS, desc)
    if len(terms) < 1 or len(skills) < 2:
        return False, terms, skills
    if not RESPONSIBILITY_RE.search(desc) or not REQUIREMENT_RE.search(desc):
        return False, terms, skills
    return True, terms, skills


def difficulty(desc: str) -> str:
    noisy = re.search(
        r"马克数据网|关注公众号|报名材料|招聘程序|资格审查|联系电话|公司福利|"
        r"<[^>]+>|&nbsp;|mailto:|https?://",
        desc,
        re.I,
    )
    return "复杂但有效" if len(desc) >= 1800 or noisy else "常规"


def stable_rank(year: int, row_no: int, title: str, desc: str) -> int:
    raw = f"{SEED}|{year}|{row_no}|{title}|{desc[:300]}".encode("utf-8")
    return int(hashlib.sha256(raw).hexdigest(), 16)


def push_best(heap: list, limit: int, rank: int, item: dict) -> None:
    entry = (-rank, item["test_id"], item)
    if len(heap) < limit:
        heapq.heappush(heap, entry)
    elif entry > heap[0]:
        heapq.heapreplace(heap, entry)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pools: dict[tuple[int, str, str], list] = {
        (year, stratum, level): []
        for year in YEARS
        for stratum in QUOTAS
        for level in ("常规", "复杂但有效")
    }
    candidate_counts = {
        (year, stratum, level): 0
        for year in YEARS
        for stratum in QUOTAS
        for level in ("常规", "复杂但有效")
    }
    source_counts: dict[int, int] = {}

    for year in YEARS:
        path = RAW_DIR / f"人工智能招聘大数据{year}.csv"
        seen_content: set[str] = set()
        with path.open("r", encoding="utf-8-sig", newline="", errors="replace") as fh:
            reader = csv.reader(fh)
            header = next(reader)
            count = 0
            for row_no, row in enumerate(reader, start=2):
                count += 1
                if len(row) < 20:
                    continue
                title = norm(row[2])
                desc = norm(row[7])
                ok, terms, skills = valid_record(title, desc)
                if not ok:
                    continue
                content_key = hashlib.sha1(f"{title}|{desc}".encode("utf-8")).hexdigest()
                if content_key in seen_content:
                    continue
                seen_content.add(content_key)
                stratum = classify(title, desc)
                level = difficulty(desc)
                candidate_counts[(year, stratum, level)] += 1
                fingerprint = hashlib.sha1(
                    f"{year}|{row_no}|{title}|{desc}".encode("utf-8")
                ).hexdigest()[:10].upper()
                item = {
                    "test_id": f"AI{year}_{fingerprint}",
                    "year": year,
                    "sample_stratum": stratum,
                    "sample_difficulty": level,
                    "selection_basis": "AI技术岗位明确；JD含职责与任职要求；至少2项可标注技能证据",
                    "ai_evidence_terms": "；".join(terms[:12]),
                    "skill_evidence_terms": "；".join(skills[:18]),
                    "ai_keyword_source": norm(row[0]),
                    "company": norm(row[1]),
                    "raw_job_title": title,
                    "city": norm(row[3]),
                    "district": norm(row[4]),
                    "min_monthly_salary": norm(row[5]),
                    "max_monthly_salary": norm(row[6]),
                    "education_requirement": norm(row[8]),
                    "experience_requirement": norm(row[9]),
                    "recruitment_category": norm(row[11]),
                    "initial_category": norm(row[12]),
                    "publish_date": norm(row[15]),
                    "source": norm(row[19]),
                    "jd_text": desc,
                    "gold_is_ai_position": "",
                    "gold_standard_job": "",
                    "gold_job_family": "",
                    "gold_core_skills": "",
                    "gold_responsibilities": "",
                    "gold_scenarios": "",
                    "gold_difficulty": "",
                    "annotator": "",
                    "annotation_status": "未标注",
                    "reviewer": "",
                    "review_status": "未复核",
                    "annotation_notes": "",
                }
                push_best(
                    pools[(year, stratum, level)],
                    HARD_QUOTAS[stratum]
                    if level == "复杂但有效"
                    else QUOTAS[stratum] - HARD_QUOTAS[stratum],
                    stable_rank(year, row_no, title, desc),
                    item,
                )
            source_counts[year] = count

    shortages = []
    selected = []
    for year in YEARS:
        for stratum, quota in QUOTAS.items():
            for level in ("常规", "复杂但有效"):
                level_quota = (
                    HARD_QUOTAS[stratum]
                    if level == "复杂但有效"
                    else quota - HARD_QUOTAS[stratum]
                )
                items = [entry[2] for entry in pools[(year, stratum, level)]]
                if len(items) < level_quota:
                    shortages.append(
                        {
                            "year": year,
                            "stratum": stratum,
                            "difficulty": level,
                            "needed": level_quota,
                            "found": len(items),
                        }
                    )
                selected.extend(items)
    if shortages:
        raise RuntimeError(f"Sampling shortages: {shortages}")

    selected.sort(
        key=lambda r: (
            r["year"],
            r["sample_stratum"],
            r["sample_difficulty"],
            r["test_id"],
        )
    )
    payload = {
        "metadata": {
            "name": "挑战杯人工智能方向JD正式测试集",
            "version": "v2",
            "seed": SEED,
            "total": len(selected),
            "years": list(YEARS),
            "per_year": 40,
            "quotas_per_year": QUOTAS,
            "hard_quotas_per_year": HARD_QUOTAS,
            "difficulty_mix_per_year": {"常规": 32, "复杂但有效": 8},
            "inclusion": [
                "岗位名称具有明确人工智能技术属性",
                "JD正文260—6000字",
                "同时包含岗位职责和任职要求证据",
                "至少含2项可人工标注的技能证据",
            ],
            "exclusion": [
                "销售、客服、行政、财务、教师等明显非AI岗位",
                "仅因来源关键词命中但岗位本身不属于AI方向的记录",
                "正文过短、职责或要求缺失、无法形成稳定金标准的记录",
            ],
            "metric_rule": "正式解析准确率只在本200条上计算；边界/无技能噪声样本另行报告，不混入主指标。",
            "source_row_counts": source_counts,
            "candidate_counts": {
                f"{year}_{stratum}_{level}": candidate_counts[(year, stratum, level)]
                for year in YEARS
                for stratum in QUOTAS
                for level in ("常规", "复杂但有效")
            },
        },
        "rows": selected,
    }
    with (OUT_DIR / "selected_200.json").open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)

    print(json.dumps(payload["metadata"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
