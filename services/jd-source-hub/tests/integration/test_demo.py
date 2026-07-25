import json
import os
import subprocess
import sys
from pathlib import Path


def test_demo_is_offline_and_ignores_configured_postgresql(tmp_path):
    project_root = Path(__file__).resolve().parents[2]
    environment = os.environ.copy()
    environment["DATABASE_URL"] = "postgresql+asyncpg://invalid:invalid@127.0.0.1:1/invalid"
    completed = subprocess.run(
        [sys.executable, str(project_root / "scripts/run_demo_collection.py")],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    )
    result = json.loads(completed.stdout)
    assert result["operations"] == ["created", "duplicate", "updated"]
    assert len(result["version_history"]) == 2
