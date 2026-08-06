import os

# 定义目录和文件结构
structure = {
    "app": {
        "__init__.py": "",
        "main.py": "",
        "config.py": "",
        "models.py": "",
        "database.py": "",
        "routers": {
            "__init__.py": "",
            "resume.py": "",
            "match.py": "",
            "analysis.py": "",
            "learning.py": ""
        },
        "services": {
            "__init__.py": "",
            "parser.py": "",
            "matcher.py": "",
            "gap_analyzer.py": "",
            "learning_planner.py": "",
            "ats_scorer.py": ""
        },
        "agents": {
            "__init__.py": "",
            "base_agent.py": "",
            "llm_factory.py": "",
            "skill_requirement_mapper.py": "",
            "skill_gap_identifier.py": "",
            "learning_path_scheduler.py": ""
        },
        "prompts": {
            "__init__.py": "",
            "resume_parse.py": "",
            "job_rerank.py": "",
            "skill_gap.py": "",
            "learning_path.py": ""
        }
    },
    "frontend": {
        "__init__.py": "",
        "main.py": "",
        "config.py": "",
        "pages": {
            "__init__.py": "",
            "match.py": "",
            "gap_analysis.py": "",
            "learning_path.py": "",
            "skill_graph.py": ""
        },
        "components": {
            "__init__.py": "",
            "resume_upload.py": "",
            "job_card.py": "",
            "gap_chart.py": "",
            "skill_tree.py": ""
        },
        "utils": {
            "__init__.py": "",
            "api_client.py": "",
            "viz.py": ""
        }
    },
    "data": {
        "resume_uploads": {}
    }
}

def create_structure(base_path, struct):
    for name, content in struct.items():
        path = os.path.join(base_path, name)
        if isinstance(content, dict):
            # 如果是字典，创建目录并递归
            os.makedirs(path, exist_ok=True)
            create_structure(path, content)
        else:
            # 如果是文件，创建空文件
            with open(path, 'w', encoding='utf-8') as f:
                f.write(content)

if __name__ == "__main__":
    # 在项目根目录执行
    create_structure(".", structure)
    print("✅ 目录结构创建完成！")