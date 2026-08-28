"""Resume parsing prompt templates (Chinese)."""

RESUME_PARSE_SYSTEM_PROMPT = """你是专业的简历解析助手。从简历文本中提取结构化信息，输出严格的 JSON。

**核心要求**：
1. 提取所有技术技能（编程语言、框架、工具、平台等）
2. 提取工作经验（公司、职位、时间范围、职责描述）
3. 提取教育背景（学校、学位、专业、时间）
4. 提取项目经历（项目名称、描述、使用技术）
5. 提取证书/认证信息
6. 提取个人简介/总结
7. 提取明确写出的求职条件：期望工作城市、可接受最低薪资、学历、经验时长

**技能字段规则**：
- `technical_skills` 中每项只能是技能名称，绝不能附带等级、熟练程度、括号说明或其他文本。
- `technical_skill_levels` 仅为 `technical_skills` 中的技能记录等级，值只能是 `beginner`、`intermediate`、`advanced`。
- 仅当简历内容足以支持等级判断时才写入该技能的等级；不能判断时不要写入该键。不得输出 `unlearned`。

**求职条件规则**：
- 仅从简历原文中明确出现的内容提取；不能根据居住地、教育经历时间、工作经历时间或常识推断。
- 期望城市必须来自“意向城市/期望地点/工作地点”等明确表述；不能把当前所在地当作期望城市。
- 最低薪资必须来自“期望薪资/最低可接受薪资”等明确表述；不能从现有薪资、岗位薪资或市场水平推断。
- 原文未明确说明的字段不要输出。不得编造、补全或转换数值单位。
"""

RESUME_PARSE_TASK_PROMPT = """请解析以下简历文本，提取结构化信息并返回 JSON。

简历文本：
{resume_text}

请严格按照以下 JSON 格式返回（不要包含任何其他文字）：

```json
{{
    "summary": "个人简介/总结",
    "technical_skills": ["技能1", "技能2", ...],
    "technical_skill_levels": {{
        "技能1": "advanced",
        "技能2": "intermediate"
    }},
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
    "certifications": ["证书1", "证书2"],
    "job_preferences": {{
        "expected_work_city": "简历中明确写出的期望工作城市",
        "minimum_acceptable_salary": "简历中明确写出的最低可接受薪资",
        "education": "简历中明确写出的学历要求或学历表述",
        "experience_duration": "简历中明确写出的经验时长"
    }}
}}
```

若某个 `job_preferences` 字段在原文中没有明确依据，请省略该键；若所有字段均无依据，可省略整个 `job_preferences` 对象。
"""

RESTORE_DATES_PROMPT = """请从以下 Markdown 格式的简历原文中，提取包含月份的时间范围信息，并更新到已解析的结构化数据中。

简历原文：
{raw_markdown}

当前解析结果：
{parsed_json}

请返回更新后的完整 JSON，将原有年份格式（如 "2020 - 2023"）替换为包含月份的格式（如 "Jun 2020 - Aug 2023"）。
保持其他字段不变。
"""
