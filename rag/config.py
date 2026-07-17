SKILL_PATTERNS: dict[str, tuple[str, ...]] = {
    "Python": ("python",),
    "Java": ("java", "j2ee"),
    "大语言模型": ("大语言模型", "llm", "gpt", "qwen", "bert"),
    "RAG": ("rag", "检索增强"),
    "LangChain": ("langchain",),
    "LangGraph": ("langgraph",),
    "智能体开发": ("智能体", "agent", "ai agent"),
    "MCP": ("mcp", "model context protocol"),
    "提示词工程": ("prompt", "提示词"),
    "向量数据库": ("向量数据库", "vector database", "chroma", "milvus", "faiss"),
    "Embedding": ("embedding", "嵌入模型", "bge"),
    "重排序": ("rerank", "重排序", "reranker"),
    "Elasticsearch": ("elasticsearch",),
    "FastAPI": ("fastapi",),
    "Docker": ("docker", "容器化"),
    "SQL": ("mysql", "postgresql", "sql"),
    "Redis": ("redis",),
    "微服务": ("微服务", "spring cloud", "dubbo"),
    "机器学习": ("机器学习", "机器学习算法", "tensorflow", "pytorch"),
    "数据分析": ("数据分析", "pandas", "spark", "hadoop"),
    "模型评估": ("模型评估", "效果评估", "评测"),
}

ROLE_SKILLS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "AI Agent工程师": (
        ("Python", "大语言模型", "智能体开发", "提示词工程"),
        ("LangChain", "LangGraph", "MCP", "FastAPI", "Docker", "模型评估"),
    ),
    "RAG工程师": (
        ("Python", "RAG", "向量数据库", "Embedding"),
        ("LangChain", "LangGraph", "重排序", "Elasticsearch", "模型评估", "Docker"),
    ),
}

ROLE_QUERY_ALIASES = {
    "AI Agent工程师": "AI Agent 智能体 大语言模型",
    "RAG工程师": "RAG 检索增强 知识库",
}