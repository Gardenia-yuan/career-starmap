"""Generate ``rag.config.SKILL_PATTERNS`` from a reviewed skill dictionary.

The reviewed dictionary currently contains canonical skill names and metadata,
while older ``SKILL_PATTERNS`` entries contain useful hand-curated aliases.
This script combines both sources, supports future ``aliases``/``synonyms``
fields in the dictionary, and replaces only the ``SKILL_PATTERNS`` assignment in
``rag/config.py``.  The rest of the RAG configuration is left untouched.

Examples::

    # Preview the generated assignment and statistics
    python preprocess/generate_skill_patterns.py

    # Rewrite rag/config.py and create rag/config.py.bak
    python preprocess/generate_skill_patterns.py --in-place

    # Use another reviewed dictionary without changing the default paths
    python preprocess/generate_skill_patterns.py --skill-dict path/to/skills.json --in-place
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = PROJECT_ROOT.parent
DEFAULT_SKILL_DICT = (
    WORKSPACE_ROOT
    / "temp_code"
    / "data"
    / "dictionaries"
    / "versions"
    / "v4_pro_candidate"
    / "skill_dict.reviewed.json"
)
DEFAULT_CONFIG = PROJECT_ROOT / "rag" / "config.py"

ALIAS_FIELDS = ("aliases", "alias", "synonyms", "variants", "alternative_names")

# The reviewed v4 file currently has no alias field.  These conservative
# aliases cover common spelling variants without turning short generic words
# into noisy substring matches.  Existing aliases in rag/config.py are also
# retained for canonical skills that remain in the reviewed dictionary.
COMMON_ALIASES: dict[str, tuple[str, ...]] = {
    "c++": ("cpp", "c plus plus"),
    "c#": ("csharp", "c sharp"),
    "javascript": ("js",),
    "typescript": ("ts",),
    "postgresql": ("postgres",),
    "kubernetes": ("k8s", "kube"),
    "transformer": ("transformers",),
    "llm": ("large language model", "大语言模型"),
    "agent": ("ai agent", "智能体", "智能体开发"),
    "machine learning": ("机器学习", "机器学习算法"),
    "deep learning": ("深度学习",),
    "computer vision": ("计算机视觉",),
    "knowledge graph": ("知识图谱",),
    "prompt engineering": ("prompt", "提示词工程", "提示词"),
    "model fine-tuning": ("model finetuning", "模型微调", "微调"),
    "inference optimization": ("推理优化",),
    "tool calling": ("工具调用",),
    "workflow orchestration": ("工作流编排",),
    "data annotation": ("数据标注",),
    "recommendation system": ("推荐系统",),
    "search algorithm": ("搜索算法",),
    "speech recognition": ("语音识别",),
    "time series forecasting": ("时间序列预测",),
    "operations research": ("运筹学",),
    "大语言模型": ("llm", "large language model"),
    "人工智能": ("ai", "artificial intelligence"),
    "计算机视觉": ("computer vision",),
    "自然语言处理": ("nlp", "natural language processing"),
    "向量数据库": ("vector database", "vector db"),
    "检索增强生成": ("rag", "retrieval augmented generation"),
    "提示词工程": ("prompt engineering",),
    "嵌入": ("embedding", "embeddings"),
}

CONTEXT_ALIASES: dict[str, tuple[str, ...]] = {
    # The reviewed dictionary intentionally contains both security SOC and
    # hardware SoC.  The extractor is case-insensitive for English terms, so
    # their bare three-letter spellings cannot safely be used together.
    "SOC": ("security operations center", "security operations centre"),
    "SoC": ("system on chip", "system-on-chip", "片上系统"),
}

# These words are too short or too common to be useful as English aliases.
# Symbols in C++, C#, and .NET make those entries safe through the explicit
# aliases above.
UNSAFE_SHORT_ALIASES = {"a", "ai", "c", "r", "go", "tf"}


def _normalise(value: Any) -> str:
    """Collapse whitespace and discard non-string/empty alias values."""
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()


def _iter_alias_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [_normalise(value)]
    if isinstance(value, (list, tuple, set)):
        result: list[str] = []
        for item in value:
            result.extend(_iter_alias_values(item))
        return result
    return []


def load_reviewed_skills(path: Path) -> tuple[list[str], dict[str, list[str]]]:
    """Load canonical skills and optional aliases from supported JSON shapes.

    Supported forms are ``{"skills": {"Python": {...}}}``, a direct mapping
    of names to metadata, and a list of records containing ``name``/``skill``.
    In the reviewed dictionary, aliases are also stored in the top-level
    ``skill_synonyms`` mapping (canonical name -> list of synonyms); those are
    merged with aliases found inside each skill record.
    """
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    top_level_synonyms: dict[str, Any] = {}
    if isinstance(payload, dict) and isinstance(payload.get("skill_synonyms"), dict):
        top_level_synonyms = payload["skill_synonyms"]

    if isinstance(payload, dict) and isinstance(payload.get("skills"), dict):
        source = payload["skills"]
        records = [(name, metadata) for name, metadata in source.items()]
    elif isinstance(payload, dict):
        records = list(payload.items())
    elif isinstance(payload, list):
        records = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("skill") or item.get("canonical")
            if name:
                records.append((name, item))
    else:
        raise ValueError(f"Unsupported skill dictionary shape: {path}")

    names: list[str] = []
    aliases: dict[str, list[str]] = {}
    names_by_fold: dict[str, str] = {}
    for raw_name, metadata in records:
        name = _normalise(raw_name)
        if not name:
            continue
        folded = name.casefold()
        if name not in names:
            names.append(name)
        names_by_fold[folded] = name

        if isinstance(metadata, dict):
            values: list[str] = []
            for field in ALIAS_FIELDS:
                values.extend(_iter_alias_values(metadata.get(field)))
            aliases[name] = values
        else:
            aliases[name] = []

    # ``skill_synonyms`` is the authoritative alias table in the reviewed
    # v4 dictionary.  Resolve keys case-insensitively so a harmless spelling
    # difference between the two sections does not drop aliases.
    for raw_name, raw_values in top_level_synonyms.items():
        synonym_name = _normalise(raw_name)
        canonical = names_by_fold.get(synonym_name.casefold())
        if canonical is None:
            continue
        aliases.setdefault(canonical, []).extend(_iter_alias_values(raw_values))

    if not names:
        raise ValueError(f"No skills found in reviewed dictionary: {path}")
    return names, aliases


def load_existing_patterns(path: Path) -> dict[str, tuple[str, ...]]:
    """Read the current SKILL_PATTERNS assignment without importing rag code."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    for node in tree.body:
        value_node: ast.AST | None = None
        target_name: str | None = None
        if isinstance(node, ast.Assign):
            if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                target_name = node.targets[0].id
            value_node = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_name = node.target.id
            value_node = node.value

        if target_name != "SKILL_PATTERNS" or value_node is None:
            continue
        value = ast.literal_eval(value_node)
        if not isinstance(value, dict):
            raise ValueError("SKILL_PATTERNS must be a dictionary")
        return {
            str(canonical): tuple(str(alias) for alias in aliases)
            for canonical, aliases in value.items()
        }
    raise ValueError(f"SKILL_PATTERNS assignment not found in {path}")


def _usable_alias(alias: str, canonical: str) -> bool:
    alias = _normalise(alias)
    if not alias:
        return False
    # Keep the canonical name itself even when it is short (for example Go),
    # but reject the same short token when it is merely an alias.
    if alias.casefold() != canonical.casefold() and alias.casefold() in UNSAFE_SHORT_ALIASES:
        return False
    return True


def build_patterns(
    skill_names: list[str],
    dictionary_aliases: dict[str, list[str]],
    existing_patterns: dict[str, tuple[str, ...]],
    *,
    keep_existing_aliases: bool = True,
) -> tuple[dict[str, tuple[str, ...]], list[str]]:
    """Build deterministic patterns and return warnings for human review."""
    # Prefer an exact canonical-name match.  A case-folded lookup alone would
    # make ``SOC`` and ``SoC`` share whichever alias list happened to be last.
    existing_by_name = dict(existing_patterns)
    existing_by_fold: defaultdict[str, list[tuple[str, ...]]] = defaultdict(list)
    for name, aliases in existing_patterns.items():
        existing_by_fold[name.casefold()].append(aliases)
    warnings: list[str] = []
    patterns: dict[str, tuple[str, ...]] = {}
    canonical_groups: defaultdict[str, list[str]] = defaultdict(list)
    for name in skill_names:
        canonical_groups[name.casefold()].append(name)
    ambiguous_folds = {folded for folded, names in canonical_groups.items() if len(names) > 1}
    for folded in sorted(ambiguous_folds):
        warnings.append(
            "Case-insensitive canonical collision: "
            + ", ".join(canonical_groups[folded])
            + "; bare spellings will be suppressed"
        )

    for canonical in skill_names:
        candidates: list[str] = [canonical]
        candidates.extend(dictionary_aliases.get(canonical, []))
        candidates.extend(COMMON_ALIASES.get(canonical.casefold(), ()))
        candidates.extend(CONTEXT_ALIASES.get(canonical, ()))
        # Never inherit aliases for an ambiguous case-fold group: a previous
        # generated file (or a hand-edited config) could have mixed SOC/SoC.
        if keep_existing_aliases and canonical.casefold() not in ambiguous_folds:
            if canonical in existing_by_name:
                candidates.extend(existing_by_name[canonical])
            elif len(existing_by_fold.get(canonical.casefold(), ())) == 1:
                candidates.extend(existing_by_fold[canonical.casefold()][0])

        # ``contains_term`` in rag/skill_extraction.py is case-insensitive.
        # Suppress only the ambiguous bare spelling and retain context-rich
        # aliases such as "system-on-chip" and "security operations center".
        if canonical.casefold() in ambiguous_folds:
            candidates = [
                alias for alias in candidates
                if _normalise(alias).casefold() != canonical.casefold()
            ]

        unique: list[str] = []
        seen: set[str] = set()
        for raw_alias in candidates:
            alias = _normalise(raw_alias)
            if not _usable_alias(alias, canonical):
                continue
            folded = alias.casefold()
            if folded in seen:
                continue
            seen.add(folded)
            unique.append(alias)

        if not unique:
            warnings.append(f"No usable alias generated for {canonical!r}")
            continue
        patterns[canonical] = tuple(unique)

    alias_owner: defaultdict[str, list[str]] = defaultdict(list)
    for canonical, aliases in patterns.items():
        for alias in aliases:
            alias_owner[alias.casefold()].append(canonical)
    for alias, owners in sorted(alias_owner.items()):
        if len(owners) > 1:
            warnings.append(
                f"Alias {alias!r} is shared by canonical skills: {', '.join(owners)}"
            )

    return patterns, warnings


def render_assignment(patterns: dict[str, tuple[str, ...]]) -> str:
    lines = ["SKILL_PATTERNS: dict[str, tuple[str, ...]] = {"]
    for canonical, aliases in patterns.items():
        rendered_aliases = ", ".join(repr(alias) for alias in aliases)
        if len(aliases) == 1:
            rendered_aliases += ","
        lines.append(f"    {canonical!r}: ({rendered_aliases}),")
    lines.append("}")
    return "\n".join(lines) + "\n"


def replace_assignment(source: str, config_path: Path, replacement: str) -> str:
    tree = ast.parse(source, filename=str(config_path))
    target: ast.AST | None = None
    for node in tree.body:
        name = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name = node.target.id
        if name == "SKILL_PATTERNS":
            target = node
            break
    if target is None or target.end_lineno is None:
        raise ValueError(f"SKILL_PATTERNS assignment not found in {config_path}")

    lines = source.splitlines(keepends=True)
    start = sum(len(line) for line in lines[: target.lineno - 1])
    end = sum(len(line) for line in lines[: target.end_lineno])
    return source[:start] + replacement + source[end:]


def default_output_path(config_path: Path) -> Path:
    return config_path.with_name(f"{config_path.stem}.generated.py")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill-dict", type=Path, default=DEFAULT_SKILL_DICT)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--in-place", action="store_true", help="Rewrite --config in place")
    parser.add_argument("--output", type=Path, help="Write transformed config to another path")
    parser.add_argument("--backup", type=Path, help="Backup path for --in-place")
    parser.add_argument(
        "--no-existing-aliases",
        action="store_true",
        help="Do not retain hand-curated aliases from the current config",
    )
    args = parser.parse_args()

    if args.in_place and args.output:
        parser.error("--in-place and --output cannot be used together")
    if not args.skill_dict.is_file():
        parser.error(f"Skill dictionary does not exist: {args.skill_dict}")
    if not args.config.is_file():
        parser.error(f"Config file does not exist: {args.config}")

    names, dictionary_aliases = load_reviewed_skills(args.skill_dict)
    existing = load_existing_patterns(args.config)
    patterns, warnings = build_patterns(
        names,
        dictionary_aliases,
        existing,
        keep_existing_aliases=not args.no_existing_aliases,
    )
    source = args.config.read_text(encoding="utf-8")
    transformed = replace_assignment(source, args.config, render_assignment(patterns))

    destination: Path | None = None
    if args.in_place:
        backup = args.backup or args.config.with_name(f"{args.config.name}.bak")
        shutil.copy2(args.config, backup)
        args.config.write_text(transformed, encoding="utf-8", newline="\n")
        destination = args.config
    elif args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(transformed, encoding="utf-8", newline="\n")
        destination = args.output

    print(f"canonical_skills={len(names)}")
    print(f"generated_patterns={len(patterns)}")
    print(f"generated_aliases={sum(len(values) for values in patterns.values())}")
    if destination:
        print(f"written={destination}")
    else:
        print("written=(preview only; use --in-place or --output to write)")
    for warning in warnings:
        print(f"WARNING: {warning}")
    if not destination:
        print("\n" + render_assignment(patterns))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
