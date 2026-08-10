"""Replace learning-resource URLs that are difficult to access from mainland China."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATH = ROOT / "data" / "learn_path_analysis" / "learning_resources_evidence.json"

REPLACEMENTS = {
    "https://huggingface.co/learn/llm-course/": {
        "url": "https://hf-mirror.com/learn/llm-course/",
        "title": "Hugging Face LLM Course（大陆镜像）",
        "provider": "Hugging Face 官方内容大陆镜像",
        "source_type": "official_mirror",
        "evidence": "Hugging Face 官方课程通过 hf-mirror.com 大陆镜像提供，覆盖 Transformer、数据、微调、推理和部署。",
    },
    "https://huggingface.co/learn/nlp-course/chapter1/1": {
        "url": "https://hf-mirror.com/learn/nlp-course/chapter1/1",
        "title": "Hugging Face NLP Course（大陆镜像）",
        "provider": "Hugging Face 官方内容大陆镜像",
        "source_type": "official_mirror",
        "evidence": "Hugging Face 官方 NLP 课程通过 hf-mirror.com 大陆镜像提供，覆盖文本处理、Transformer、微调和评估。",
    },
    "https://huggingface.co/docs/transformers/": {
        "url": "https://hf-mirror.com/docs/transformers/",
        "title": "Hugging Face Transformers 文档（大陆镜像）",
        "provider": "Hugging Face 官方文档大陆镜像",
        "source_type": "official_mirror",
        "evidence": "Transformers 官方文档通过 hf-mirror.com 大陆镜像提供，覆盖预训练模型、Tokenizer、推理和微调。",
    },
    "https://huggingface.co/docs/diffusers/": {
        "url": "https://hf-mirror.com/docs/diffusers/",
        "title": "Hugging Face Diffusers 文档（大陆镜像）",
        "provider": "Hugging Face 官方文档大陆镜像",
        "source_type": "official_mirror",
        "evidence": "Diffusers 官方文档通过 hf-mirror.com 大陆镜像提供，覆盖文本生成图像、扩散模型和生成式 AI 部署。",
    },
    "https://huggingface.co/docs/transformers/en/model_doc/bert": {
        "url": "https://hf-mirror.com/docs/transformers/en/model_doc/bert",
        "title": "Hugging Face BERT 文档（大陆镜像）",
        "provider": "Hugging Face 官方文档大陆镜像",
        "source_type": "official_mirror",
        "evidence": "BERT 官方文档通过 hf-mirror.com 大陆镜像提供，覆盖 Transformer 编码器、预训练和微调。",
    },
    "https://huggingface.co/docs/trl/en/sft_trainer": {
        "url": "https://hf-mirror.com/docs/trl/en/sft_trainer",
        "title": "TRL SFT Trainer 文档（大陆镜像）",
        "provider": "Hugging Face 官方文档大陆镜像",
        "source_type": "official_mirror",
        "evidence": "TRL 官方文档通过 hf-mirror.com 大陆镜像提供，覆盖监督微调数据、训练器和语言模型后训练。",
    },
    "https://huggingface.co/learn/llm-course/chapter11/1": {
        "url": "https://hf-mirror.com/learn/llm-course/chapter11/1",
        "title": "Hugging Face RLHF Course（大陆镜像）",
        "provider": "Hugging Face 官方内容大陆镜像",
        "source_type": "official_mirror",
        "evidence": "Hugging Face 官方课程通过 hf-mirror.com 大陆镜像提供，覆盖奖励模型、PPO 和人类反馈对齐。",
    },
    "https://huggingface.co/docs/peft/en/developer_guides/lora": {
        "url": "https://hf-mirror.com/docs/peft/en/developer_guides/lora",
        "title": "Hugging Face PEFT LoRA 文档（大陆镜像）",
        "provider": "Hugging Face 官方文档大陆镜像",
        "source_type": "official_mirror",
        "evidence": "PEFT 官方 LoRA 文档通过 hf-mirror.com 大陆镜像提供，覆盖低秩适配器、目标模块和参数高效微调。",
    },
    "https://huggingface.co/docs/transformers/en/training": {
        "url": "https://hf-mirror.com/docs/transformers/en/training",
        "title": "Hugging Face Training 文档（大陆镜像）",
        "provider": "Hugging Face 官方文档大陆镜像",
        "source_type": "official_mirror",
        "evidence": "Hugging Face 官方训练文档通过 hf-mirror.com 大陆镜像提供，覆盖预训练模型、数据集、Trainer 和微调。",
    },
    "https://developers.google.com/search/docs/fundamentals/seo-starter-guide": {
        "url": "https://developers.google.cn/search/docs/fundamentals/seo-starter-guide",
        "title": "Google Search Central SEO（中国站）",
        "provider": "Google Developers 中国站",
        "source_type": "official_china_site",
        "evidence": "Google Developers 中国站的 SEO 指南覆盖抓取、索引、结构化数据和搜索呈现。",
    },
    "https://developers.google.com/machine-learning/crash-course": {
        "url": "https://developers.google.cn/machine-learning/crash-course",
        "title": "Google ML Crash Course（中国站）",
        "provider": "Google Developers 中国站",
        "source_type": "official_china_site",
        "evidence": "Google Developers 中国站课程覆盖监督学习、特征、损失、泛化和神经网络。",
    },
    "https://developers.google.com/machine-learning/recommendation": {
        "url": "https://developers.google.cn/machine-learning/recommendation",
        "title": "Google Recommendation Systems（中国站）",
        "provider": "Google Developers 中国站",
        "source_type": "official_china_site",
        "evidence": "Google Developers 中国站课程覆盖候选生成、评分、排序和评估。",
    },
}


def replace_resources(path: Path) -> tuple[dict, int, set[str]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    replaced = 0
    seen_urls: set[str] = set()
    for entry in payload.get("skills", {}).values():
        for resource in entry.get("resources", []):
            replacement = REPLACEMENTS.get(resource.get("url"))
            if replacement is None:
                continue
            resource.update(replacement)
            replaced += 1
            seen_urls.add(next(old_url for old_url, item in REPLACEMENTS.items() if item is replacement))
    return payload, replaced, seen_urls


def main() -> None:
    parser = argparse.ArgumentParser(description="替换大陆访问不稳定的学习资源链接")
    parser.add_argument("--path", type=Path, default=DEFAULT_PATH)
    args = parser.parse_args()
    payload, replaced, seen_urls = replace_resources(args.path)
    missing_urls = set(REPLACEMENTS) - seen_urls
    if missing_urls:
        raise RuntimeError(f"以下目标 URL 未被替换: {sorted(missing_urls)}")
    args.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已替换 {replaced} 条资源：{args.path}")


if __name__ == "__main__":
    main()
