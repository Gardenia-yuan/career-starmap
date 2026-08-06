"""Resume parsing prompt templates (Chinese)."""

RESUME_PARSE_SYSTEM_PROMPT = """你是专业的简历解析助手。从简历文本中提取结构化信息，输出严格的 JSON。

**核心要求**：
1. 提取所有技术技能（编程语言、框架、工具、平台等）
2. 提取工作经验（公司、职位、时间范围、职责描述）
3. 提取教育背景（学校、学位、专业、时间）
4. 提取项目经历（项目名称、描述、使用技术）
5. 提取证书/认证信息
6. 提取个人简介/总结

**技能等级推断**：
- 如果简历中明确列出某项技能且多次使用 → "intermediate"
- 如果技能出现在多个项目或工作经历中 → "advanced"
- 如果技能仅被提及一次或列为"了解" → "beginner"
- 如果简历中完全没有提到某项技能 → "unlearned"
"""

RESUME_PARSE_TASK_PROMPT = """请解析以下简历文本，提取结构化信息并返回 JSON。

简历文本：
{resume_text}

请严格按照以下 JSON 格式返回（不要包含任何其他文字）：

```json
{{
    "summary": "个人简介/总结",
    "technical_skills": ["技能1", "技能2", ...],
    "work_experience": [
        {{
            "company": "公司名",
            "role": "职位",
            "years": "时间范围",
            "description": ["职责1", "职责2"]
        }}
    ],
    "education": [
        {{
            "institution": "学校",
            "degree": "学位",
            "field": "专业",
            "years": "时间范围"
        }}
    ],
    "projects": [
        {{
            "name": "项目名",
            "description": "项目描述",
            "technologies": ["技术1", "技术2"]
        }}
    ],
    "certifications": ["证书1", "证书2"]
}}
```
"""

RESTORE_DATES_PROMPT = """请从以下 Markdown 格式的简历原文中，提取包含月份的时间范围信息，并更新到已解析的结构化数据中。

简历原文：
{raw_markdown}

当前解析结果：
{parsed_json}

请返回更新后的完整 JSON，将原有年份格式（如 "2020 - 2023"）替换为包含月份的格式（如 "Jun 2020 - Aug 2023"）。
保持其他字段不变。
"""
