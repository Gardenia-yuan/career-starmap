"""
词典自动更新模块
"""
import json
import os
from typing import List, Dict, Any
from datetime import datetime

class DictUpdater:
    def __init__(self, dict_dir: str = None):
        if dict_dir is None:
            project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            dict_dir = os.path.join(project_root, "词典")
        self.dict_dir = dict_dir
        
        # 四份词典路径
        self.skill_path = os.path.join(dict_dir, "skill_dict.reviewed.json")
        self.position_path = os.path.join(dict_dir, "position_dict.reviewed.json")
        self.scenario_path = os.path.join(dict_dir, "scenario_dict.reviewed.json")
        self.responsibility_path = os.path.join(dict_dir, "responsibility_dict.reviewed.json")
    
    def add_skills(self, skills: List[Dict[str, Any]]) -> Dict[str, int]:
        """添加新技能到词典"""
        if not skills:
            return {"added": 0, "skipped": 0}
        
        with open(self.skill_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        # 确保数据结构存在
        if "skills" not in data:
            data["skills"] = {}
        if "skill_synonyms" not in data:
            data["skill_synonyms"] = {}
        
        added = 0
        skipped = 0
        
        for skill in skills:
            name = skill.get("standard_name", skill.get("skill", ""))
            if not name:
                continue
            
            if name in data["skills"]:
                skipped += 1
                continue
            
            # 添加新技能
            data["skills"][name] = {
                "category": skill.get("category", "新兴技术"),
                "layer": skill.get("layer", "tools")
            }
            
            # 添加同义词
            synonyms = skill.get("synonyms", [name.lower()])
            data["skill_synonyms"][name] = synonyms
            added += 1
            
            print(f"   ✅ 新增技能: {name} (分类: {skill.get('category', '新兴技术')})")
        
        # 保存
        with open(self.skill_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        
        return {"added": added, "skipped": skipped}
    
    def add_positions(self, positions: List[Dict[str, Any]]) -> Dict[str, int]:
        """添加新岗位到词典"""
        if not positions:
            return {"added": 0, "skipped": 0}
        
        with open(self.position_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        if "position_standard" not in data:
            data["position_standard"] = {}
        if "position_type_map" not in data:
            data["position_type_map"] = {}
        
        added = 0
        skipped = 0
        
        for pos in positions:
            name = pos.get("standard_name", pos.get("position", ""))
            if not name:
                continue
            
            if name in data["position_standard"]:
                skipped += 1
                continue
            
            synonyms = pos.get("synonyms", [name])
            category = pos.get("category", "其他")
            
            data["position_standard"][name] = synonyms
            
            # 更新岗位类型映射
            if category not in data["position_type_map"]:
                data["position_type_map"][category] = []
            if name not in data["position_type_map"][category]:
                data["position_type_map"][category].append(name)
            
            added += 1
            print(f"   ✅ 新增岗位: {name} (类型: {category})")
        
        with open(self.position_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        
        return {"added": added, "skipped": skipped}
    
    def add_scenarios(self, scenarios: List[Dict[str, Any]]) -> Dict[str, int]:
        """添加新场景到词典"""
        if not scenarios:
            return {"added": 0, "skipped": 0}
        
        with open(self.scenario_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        if "scenario_dictionary" not in data:
            data["scenario_dictionary"] = []
        
        # 获取已有场景名
        existing = {item.get("standard_name", "") for item in data["scenario_dictionary"]}
        
        added = 0
        skipped = 0
        
        for sc in scenarios:
            name = sc.get("standard_name", sc.get("scenario", ""))
            if not name or name in existing:
                skipped += 1
                continue
            
            new_item = {
                "scenario_id": f"SCENE_{len(data['scenario_dictionary']) + 1:03d}",
                "standard_name": name,
                "aliases": sc.get("synonyms", [name]),
                "definition": sc.get("desc", ""),
                "confidence": 0.8
            }
            data["scenario_dictionary"].append(new_item)
            added += 1
            print(f"   ✅ 新增场景: {name}")
        
        with open(self.scenario_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        
        return {"added": added, "skipped": skipped}
    
    def add_responsibilities(self, responsibilities: List[Dict[str, Any]]) -> Dict[str, int]:
        """添加新职责到词典"""
        if not responsibilities:
            return {"added": 0, "skipped": 0}
        
        with open(self.responsibility_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        if "responsibility_taxonomy" not in data:
            data["responsibility_taxonomy"] = []
        
        existing = {item.get("standard_name", "") for item in data["responsibility_taxonomy"]}
        
        added = 0
        skipped = 0
        
        for resp in responsibilities:
            name = resp.get("standard_name", resp.get("responsibility", ""))
            if not name or name in existing:
                skipped += 1
                continue
            
            new_item = {
                "responsibility_id": f"RESP_{len(data['responsibility_taxonomy']) + 1:03d}",
                "standard_name": name,
                "definition": resp.get("definition", ""),
                "aliases": resp.get("synonyms", [name]),
                "category": resp.get("category", "其他")
            }
            data["responsibility_taxonomy"].append(new_item)
            added += 1
            print(f"   ✅ 新增职责: {name}")
        
        with open(self.responsibility_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        
        return {"added": added, "skipped": skipped}


def update_from_extraction_result(result: Dict[str, Any], dict_dir: str = None):
    """从抽取结果更新词典"""
    updater = DictUpdater(dict_dir)
    
    results = {}
    
    # 从 result 中提取新词候选
    # 注意：这需要你的 Agent 能输出 new_candidate 数据
    
    # 示例：如果有新技能
    new_skills = result.get("new_skills", [])
    if new_skills:
        results["skills"] = updater.add_skills(new_skills)
    
    # 示例：如果有新岗位
    new_positions = result.get("new_positions", [])
    if new_positions:
        results["positions"] = updater.add_positions(new_positions)
    
    return results


if __name__ == "__main__":
    # 测试用
    updater = DictUpdater()
    
    # 模拟新增
    test_skills = [
        {"standard_name": "多模态大模型", "category": "AI算法", "layer": "ai", "synonyms": ["多模态", "多模态模型"]},
        {"standard_name": "Prompt Engineering", "category": "AI算法", "layer": "ai", "synonyms": ["提示工程", "Prompt"]}
    ]
    result = updater.add_skills(test_skills)
    print(f"更新结果: {result}")