from pathlib import Path

from app.config.job_families import JobFamilyCatalog


def _catalog() -> JobFamilyCatalog:
    root = Path(__file__).resolve().parents[2]
    return JobFamilyCatalog.load(root / "configs" / "job_families.yaml")


def test_agent_and_rag_can_both_match_without_forced_primary() -> None:
    catalog = _catalog()

    assert catalog.match("AI Agent RAG Engineer", "vector retrieval") == ["ai_agent", "rag"]


def test_java_and_python_require_an_agreed_domain() -> None:
    catalog = _catalog()

    assert catalog.match("Java Engineer", "payment service") == []
    assert catalog.match("Java Engineer", "IoT intelligent device platform") == ["java"]
    assert catalog.match("Python 后端工程师", "电商订单服务") == []
    assert catalog.match("Python 后端工程师", "大数据平台和机器学习") == ["python"]


def test_short_rag_term_uses_token_boundaries() -> None:
    catalog = _catalog()

    assert catalog.match("RAG Engineer", "retrieval pipeline") == ["rag"]
    assert catalog.match("Storage Engineer", "distributed storage") == []
