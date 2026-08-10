"""Application configuration using pydantic-settings."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openai_api_key: str = ""
    openai_base_url: str = ""
    chat_model: str = "deepseek-ai/DeepSeek-V4-Flash"
    embedding_model: str = "BAAI/bge-m3"
    # MinerU cloud API for high-accuracy PDF parsing
    mineru_api_key: str = ""
    mineru_base_url: str = ""

    host: str = "127.0.0.1"
    port: int = 8000
    log_level: Literal["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"] = "INFO"
    cors_origins: list[str] = ["*"]

    project_root: Path = Path(__file__).resolve().parent.parent
    data_dir: Path = project_root / "data"
    chroma_persist_dir: Path = data_dir / "chroma_db"
    sqlite_path: Path = data_dir / "pjf_baseline.db"

    retrieval_top_k: int = 20
    rerank_top_k: int = 12
    final_top_k: int = 10

    rag_jobs_jsonl: Path = data_dir / "jobs.jsonl"
    rag_evidence_csv: Path = data_dir / "skill_evidence.csv"

    resume_upload_dir: Path = data_dir / "resume_uploads"
    learning_resources_path: Path = data_dir / "learn_path_analysis" / "learning_resources_evidence.json"
    skill_dependency_path: Path = data_dir / "learn_path_analysis" / "skill_dependencies_evidence.json"
    skill_groups_path: Path = data_dir / "learn_path_analysis" / "skill_groups_evidence.json"
    skill_descriptions_path: Path = data_dir / "learn_path_analysis" / "skill_description_evidence.json"
    skill_embedding_path: Path = data_dir / "skill_embedding" / "skill_embedding_value.json"


settings = Settings()
