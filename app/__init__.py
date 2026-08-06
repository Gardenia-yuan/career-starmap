"""Resume matching and learning-path application package."""

from __future__ import annotations

import sys
from pathlib import Path

_RAG_SERVICE = Path(__file__).resolve().parent.parent / "services" / "rag-job-definition"
if str(_RAG_SERVICE) not in sys.path:
    sys.path.append(str(_RAG_SERVICE))
