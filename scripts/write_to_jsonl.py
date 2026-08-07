import json
from pathlib import Path

source_path = Path(r"D:\Downloads\learning_path (3).json")
target_path = Path(
    r"D:\BUAA\MyCodeFiles\python\挑战杯\PJF_Baseline"
    r"\data\evaluation\resume_source_outputs.jsonl"
)

source = json.loads(source_path.read_text(encoding="utf-8"))

resume = source["gap_analysis"]["resume"]

record = {
    "id": "learning_path_3",
    "resume": resume,
}

target_path.parent.mkdir(parents=True, exist_ok=True)

with target_path.open("a", encoding="utf-8", newline="\n") as handle:
    handle.write(
        json.dumps(
            record,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n"
    )

print(f"已写入：{target_path}")