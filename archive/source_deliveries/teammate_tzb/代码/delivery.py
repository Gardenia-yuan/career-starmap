import os
import json
import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Any
from datetime import datetime
import shutil

class DeliveryManager:
    
    DEFAULT_OUTPUT_DIR = "交付物"
    
    OUTPUT_FILES = {
        "main_data": "岗位能力抽取结果.csv",
        "skill_evolution": "技能演化日志.json",
        "new_candidates": "新兴岗位技能候选.csv",
        "confidence_report": "可信度评估报告.json",
        "dictionary_update": "词典更新建议.json",
        "quality_summary": "数据质量汇总.csv",
        "position_statistics": "岗位统计报表.csv",
        "skill_statistics": "技能统计报表.csv"
    }
    
    MAIN_OUTPUT_COLUMNS = [
        "企业名称", "招聘岗位", "标准化岗位", "position_type",
        "工作城市", "最低月薪", "最高月薪", "平均月薪",
        "清洗后职位描述", "提取技能", "技能级别", "技能分类", "技术分层",
        "学历要求", "要求经验", "招聘人数", "year",
        "time_weight", "time_weight_label", "data_source", "data_quality",
        "matching_support", "llm_clean_flag", "conflict_types"
    ]
    
    def __init__(self, output_dir: str = None):
        self.output_dir = output_dir or os.path.join(os.path.dirname(os.path.dirname(__file__)), self.DEFAULT_OUTPUT_DIR)
        self._ensure_output_dir()
    
    def _ensure_output_dir(self):
        os.makedirs(self.output_dir, exist_ok=True)
        print(f"📁 交付物输出目录: {self.output_dir}")
    
    def get_output_path(self, file_key: str) -> str:
        return os.path.join(self.output_dir, self.OUTPUT_FILES[file_key])
    
    def deliver_main_data(self, df: pd.DataFrame) -> str:
        print("\n📤 交付主数据文件...")
        
        output_df = df.copy()
        
        for col in self.MAIN_OUTPUT_COLUMNS:
            if col not in output_df.columns:
                output_df[col] = ""
        
        output_df = output_df[self.MAIN_OUTPUT_COLUMNS]
        
        output_path = self.get_output_path("main_data")
        output_df.to_csv(output_path, index=False, encoding="utf-8-sig")
        
        print(f"   ✅ 主数据文件已保存: {output_path}")
        print(f"   📊 记录数: {len(output_df)}")
        print(f"   📋 字段数: {len(self.MAIN_OUTPUT_COLUMNS)}")
        
        return output_path
    
    def deliver_skill_evolution(self, evolution_data: Dict[str, Any]) -> str:
        print("\n📤 交付技能演化日志...")
        
        evolution_report = {
            "generated_at": datetime.now().isoformat(),
            "description": "岗位技能年度演化分析日志，包含新增技能、淘汰技能、技能权重变化",
            "data": evolution_data
        }
        
        output_path = self.get_output_path("skill_evolution")
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(evolution_report, f, ensure_ascii=False, indent=4)
        
        print(f"   ✅ 技能演化日志已保存: {output_path}")
        
        if "skill_evolution" in evolution_data:
            years = list(evolution_data["skill_evolution"].keys())
            print(f"   📅 覆盖年份: {years}")
        
        if "new_skills" in evolution_data:
            print(f"   🆕 新增技能: {len(evolution_data['new_skills'])} 个")
        
        if "obsolete_skills" in evolution_data:
            print(f"   🗑️ 淘汰技能: {len(evolution_data['obsolete_skills'])} 个")
        
        return output_path
    
    def deliver_new_candidates(self, new_positions: List[str], new_skills: List[str], 
                               mining_report: Dict[str, Any] = None) -> str:
        print("\n📤 交付新兴岗位技能候选...")
        
        candidate_data = []
        
        for pos in new_positions:
            candidate_data.append({
                "类型": "岗位",
                "候选词": pos,
                "频次": mining_report.get("position_frequencies", {}).get(pos, 0) if mining_report else 0,
                "首次出现年份": "2025-2026",
                "状态": "待审核",
                "建议操作": "纳入岗位词典"
            })
        
        for skill in new_skills:
            candidate_data.append({
                "类型": "技能",
                "候选词": skill,
                "频次": mining_report.get("skill_frequencies", {}).get(skill, 0) if mining_report else 0,
                "首次出现年份": "2025-2026",
                "状态": "待审核",
                "建议操作": "纳入技能词典"
            })
        
        df = pd.DataFrame(candidate_data)
        output_path = self.get_output_path("new_candidates")
        df.to_csv(output_path, index=False, encoding="utf-8-sig")
        
        print(f"   ✅ 新兴候选文件已保存: {output_path}")
        print(f"   🆕 新兴岗位候选: {len(new_positions)} 个")
        print(f"   🆕 新兴技能候选: {len(new_skills)} 个")
        
        return output_path
    
    def deliver_confidence_report(self, df: pd.DataFrame) -> str:
        print("\n📤 交付可信度评估报告...")
        
        confidence_report = {
            "generated_at": datetime.now().isoformat(),
            "description": "数据可信度评估报告，包含时序权重、数据质量、冲突检测结果",
            "overall_statistics": {
                "total_records": len(df),
                "years_covered": sorted(df["year"].unique().tolist()) if "year" in df.columns else []
            },
            "time_weight_distribution": {},
            "data_quality_distribution": {},
            "conflict_statistics": {},
            "source_distribution": {}
        }
        
        if "time_weight" in df.columns:
            weight_counts = df["time_weight"].value_counts().to_dict()
            confidence_report["time_weight_distribution"] = {
                "1.0(近两年)": weight_counts.get(1.0, 0),
                "0.6(中间年份)": weight_counts.get(0.6, 0),
                "0.2(老旧数据)": weight_counts.get(0.2, 0),
                "percentage": {
                    "1.0(近两年)": f"{weight_counts.get(1.0, 0) / len(df) * 100:.1f}%",
                    "0.6(中间年份)": f"{weight_counts.get(0.6, 0) / len(df) * 100:.1f}%",
                    "0.2(老旧数据)": f"{weight_counts.get(0.2, 0) / len(df) * 100:.1f}%"
                }
            }
        
        if "data_quality" in df.columns:
            quality_counts = df["data_quality"].value_counts().to_dict()
            confidence_report["data_quality_distribution"] = quality_counts
        
        if "conflict_types" in df.columns:
            conflict_counts = df["conflict_types"].value_counts().to_dict()
            confidence_report["conflict_statistics"] = {
                "total_conflicts": sum(conflict_counts.values()),
                "conflict_details": conflict_counts
            }
        
        if "data_source" in df.columns:
            source_counts = df["data_source"].value_counts().to_dict()
            confidence_report["source_distribution"] = source_counts
        
        output_path = self.get_output_path("confidence_report")
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(confidence_report, f, ensure_ascii=False, indent=4)
        
        print(f"   ✅ 可信度评估报告已保存: {output_path}")
        
        return output_path
    
    def deliver_dictionary_update(self, new_positions: List[str], new_skills: List[str],
                                  obsolete_positions: List[str] = None, 
                                  obsolete_skills: List[str] = None) -> str:
        print("\n📤 交付词典更新建议...")
        
        update_suggestion = {
            "generated_at": datetime.now().isoformat(),
            "description": "词典更新建议，包含新增词条和待淘汰词条",
            "new_positions": {
                "count": len(new_positions),
                "items": new_positions,
                "suggested_action": "追加到position_dict.json"
            },
            "new_skills": {
                "count": len(new_skills),
                "items": new_skills,
                "suggested_action": "追加到skill_dict.json，分类默认'新兴技术'"
            },
            "obsolete_positions": {
                "count": len(obsolete_positions) if obsolete_positions else 0,
                "items": obsolete_positions or [],
                "suggested_action": "标记为待删除，人工确认后移除"
            },
            "obsolete_skills": {
                "count": len(obsolete_skills) if obsolete_skills else 0,
                "items": obsolete_skills or [],
                "suggested_action": "标记为过时技能，保留但降低权重"
            },
            "update_notes": [
                "新增词条需人工审核确认后再写入正式词典",
                "淘汰词条建议保留历史记录，用于时序分析",
                "建议每季度更新一次词典"
            ]
        }
        
        output_path = self.get_output_path("dictionary_update")
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(update_suggestion, f, ensure_ascii=False, indent=4)
        
        print(f"   ✅ 词典更新建议已保存: {output_path}")
        
        return output_path
    
    def deliver_quality_summary(self, df: pd.DataFrame) -> str:
        print("\n📤 交付数据质量汇总...")
        
        quality_records = []
        
        for year in sorted(df["year"].unique()):
            year_df = df[df["year"] == year]
            
            record = {
                "年份": year,
                "总记录数": len(year_df),
                "有效薪资记录": len(year_df[~year_df["平均月薪"].isna()]),
                "完整技能记录": len(year_df[year_df["提取技能"].astype(str).str.strip() != ""]),
                "标准化岗位记录": len(year_df[year_df["标准化岗位"].astype(str).str.strip() != ""]),
                "LLM清洗成功": len(year_df[year_df.get("llm_clean_flag", "") == "llm_enhanced"]),
                "规则清洗": len(year_df[year_df.get("llm_clean_flag", "") == "rule_only"]),
                "冲突记录": len(year_df[year_df.get("conflict_types", "") != ""]),
                "噪声技能记录": len(year_df[year_df.get("data_quality", "").str.contains("noise_skill")]),
                "平均时序权重": year_df["time_weight"].mean() if "time_weight" in year_df.columns else 0,
                "数据质量评分": self._calculate_quality_score(year_df)
            }
            
            quality_records.append(record)
        
        summary_df = pd.DataFrame(quality_records)
        output_path = self.get_output_path("quality_summary")
        summary_df.to_csv(output_path, index=False, encoding="utf-8-sig")
        
        print(f"   ✅ 数据质量汇总已保存: {output_path}")
        
        return output_path
    
    def _calculate_quality_score(self, df: pd.DataFrame) -> float:
        score = 0.0
        total_checks = 0
        
        if "time_weight" in df.columns:
            avg_weight = df["time_weight"].mean()
            score += avg_weight * 30
            total_checks += 30
        
        if "提取技能" in df.columns:
            skill_coverage = len(df[df["提取技能"].astype(str).str.strip() != ""]) / len(df)
            score += skill_coverage * 30
            total_checks += 30
        
        if "标准化岗位" in df.columns:
            pos_coverage = len(df[df["标准化岗位"].astype(str).str.strip() != ""]) / len(df)
            score += pos_coverage * 20
            total_checks += 20
        
        if "conflict_types" in df.columns:
            conflict_rate = len(df[df["conflict_types"] != ""]) / len(df)
            score += (1 - conflict_rate) * 20
            total_checks += 20
        
        return round(score / total_checks * 100, 2) if total_checks > 0 else 0.0
    
    def deliver_position_statistics(self, df: pd.DataFrame) -> str:
        print("\n📤 交付岗位统计报表...")
        
        pos_stats = []
        
        for pos_type in df["position_type"].unique():
            type_df = df[df["position_type"] == pos_type]
            
            stats = {
                "岗位类型": pos_type,
                "记录数": len(type_df),
                "涉及企业数": type_df["企业名称"].nunique(),
                "涉及岗位数": type_df["标准化岗位"].nunique(),
                "平均薪资": round(type_df["平均月薪"].mean(), 0) if not type_df["平均月薪"].isna().all() else 0,
                "最低薪资": round(type_df["最低月薪"].min(), 0) if not type_df["最低月薪"].isna().all() else 0,
                "最高薪资": round(type_df["最高月薪"].max(), 0) if not type_df["最高月薪"].isna().all() else 0,
                "平均经验要求": type_df["要求经验"].astype(str).str.extract(r'(\d+)').astype(float).mean().round(1) if "要求经验" in type_df.columns else 0,
                "平均技能数": type_df["提取技能"].astype(str).apply(lambda x: len([s for s in x.split(",") if s.strip()])).mean().round(1),
                "主要技能": self._get_top_skills(type_df, 5)
            }
            
            pos_stats.append(stats)
        
        stats_df = pd.DataFrame(pos_stats)
        output_path = self.get_output_path("position_statistics")
        stats_df.to_csv(output_path, index=False, encoding="utf-8-sig")
        
        print(f"   ✅ 岗位统计报表已保存: {output_path}")
        
        return output_path
    
    def deliver_skill_statistics(self, df: pd.DataFrame) -> str:
        print("\n📤 交付技能统计报表...")
        
        skill_freq = {}
        skill_type_freq = {}
        
        for _, row in df.iterrows():
            skills = str(row.get("提取技能", "")).split(",") if pd.notna(row["提取技能"]) else []
            categories = str(row.get("技能分类", "")).split(",") if pd.notna(row["技能分类"]) else []
            
            for i, skill in enumerate(skills):
                skill_clean = skill.strip()
                if skill_clean:
                    skill_freq[skill_clean] = skill_freq.get(skill_clean, 0) + 1
                    cat = categories[i] if i < len(categories) else "其他"
                    skill_type_freq[cat] = skill_type_freq.get(cat, 0) + 1
        
        skill_stats = []
        for skill, freq in sorted(skill_freq.items(), key=lambda x: -x[1]):
            skill_stats.append({
                "技能名称": skill,
                "出现频次": freq,
                "覆盖率(%)": round(freq / len(df) * 100, 2)
            })
        
        stats_df = pd.DataFrame(skill_stats)
        output_path = self.get_output_path("skill_statistics")
        stats_df.to_csv(output_path, index=False, encoding="utf-8-sig")
        
        print(f"   ✅ 技能统计报表已保存: {output_path}")
        print(f"   📊 统计技能数: {len(skill_freq)}")
        
        return output_path
    
    def _get_top_skills(self, df: pd.DataFrame, top_n: int = 5) -> str:
        skill_freq = {}
        for _, row in df.iterrows():
            skills = str(row.get("提取技能", "")).split(",") if pd.notna(row["提取技能"]) else []
            for skill in skills:
                skill_clean = skill.strip()
                if skill_clean:
                    skill_freq[skill_clean] = skill_freq.get(skill_clean, 0) + 1
        
        top_skills = sorted(skill_freq.items(), key=lambda x: -x[1])[:top_n]
        return "; ".join([f"{s}({f})" for s, f in top_skills])
    
    def deliver_all(self, df: pd.DataFrame, 
                   evolution_data: Dict[str, Any] = None,
                   new_positions: List[str] = None,
                   new_skills: List[str] = None,
                   mining_report: Dict[str, Any] = None) -> Dict[str, str]:
        print("\n" + "=" * 80)
        print("🚀 开始批量交付所有输出物")
        print("=" * 80)
        
        new_positions = new_positions or []
        new_skills = new_skills or []
        
        delivered = {}
        
        delivered["main_data"] = self.deliver_main_data(df)
        delivered["quality_summary"] = self.deliver_quality_summary(df)
        delivered["position_statistics"] = self.deliver_position_statistics(df)
        delivered["skill_statistics"] = self.deliver_skill_statistics(df)
        
        if evolution_data:
            delivered["skill_evolution"] = self.deliver_skill_evolution(evolution_data)
        
        if new_positions or new_skills:
            delivered["new_candidates"] = self.deliver_new_candidates(new_positions, new_skills, mining_report)
            delivered["dictionary_update"] = self.deliver_dictionary_update(new_positions, new_skills)
        
        delivered["confidence_report"] = self.deliver_confidence_report(df)
        
        print("\n" + "=" * 80)
        print("✅ 交付完成！")
        print("=" * 80)
        
        for name, path in delivered.items():
            print(f"   {self.OUTPUT_FILES[name]}: {os.path.basename(path)}")
        
        print(f"\n📂 交付物目录: {self.output_dir}")
        
        return delivered
    
    def print_delivery_manifest(self):
        print("\n" + "=" * 80)
        print("📦 交付物清单")
        print("=" * 80)
        
        manifest = [
            {"文件": "岗位能力抽取结果.csv", "类型": "CSV", "用途": "标准化岗位和技能抽取结果，供下游直接使用"},
            {"文件": "技能演化日志.json", "类型": "JSON", "用途": "年度技能增减分析，支持新岗位发现"},
            {"文件": "新兴岗位技能候选.csv", "类型": "CSV", "用途": "新兴岗位/技能候选列表，待人工审核"},
            {"文件": "可信度评估报告.json", "类型": "JSON", "用途": "数据可信度评估，包含权重、质量、冲突统计"},
            {"文件": "词典更新建议.json", "类型": "JSON", "用途": "词典更新建议，支持既有能力更新"},
            {"文件": "数据质量汇总.csv", "类型": "CSV", "用途": "按年份统计的数据质量报表"},
            {"文件": "岗位统计报表.csv", "类型": "CSV", "用途": "各岗位类型的详细统计"},
            {"文件": "技能统计报表.csv", "类型": "CSV", "用途": "技能出现频次和覆盖率统计"}
        ]
        
        df = pd.DataFrame(manifest)
        print(df.to_string(index=False))
        
        print("\n📋 使用说明:")
        print("   1. 新岗位发现: 使用 新兴岗位技能候选.csv + 技能演化日志.json")
        print("   2. 能力更新: 使用 词典更新建议.json + 技能统计报表.csv")
        print("   3. 数据筛选: 使用 可信度评估报告.json + 数据质量汇总.csv")
        print("   4. 主数据消费: 使用 岗位能力抽取结果.csv")

def create_delivery_package(input_df_path: str = None, 
                            evolution_path: str = None,
                            output_dir: str = None) -> Dict[str, str]:
    """
    创建完整的交付包
    
    Args:
        input_df_path: 抽取结果CSV文件路径
        evolution_path: 技能演化日志JSON路径
        output_dir: 输出目录
    
    Returns:
        交付文件路径字典
    """
    dm = DeliveryManager(output_dir)
    
    if input_df_path and os.path.exists(input_df_path):
        df = pd.read_csv(input_df_path, encoding="utf-8-sig")
    else:
        raise ValueError("输入文件不存在")
    
    evolution_data = {}
    if evolution_path and os.path.exists(evolution_path):
        with open(evolution_path, 'r', encoding='utf-8') as f:
            evolution_data = json.load(f)
    
    new_positions = []
    new_skills = []
    mining_report = {}
    
    if "new_candidate_skills" in df.columns:
        for _, row in df.iterrows():
            skills = str(row.get("new_candidate_skills", "")).split(",") if pd.notna(row["new_candidate_skills"]) else []
            new_skills.extend([s.strip() for s in skills if s.strip()])
    
    if "new_candidate_positions" in df.columns:
        for _, row in df.iterrows():
            positions = str(row.get("new_candidate_positions", "")).split(",") if pd.notna(row["new_candidate_positions"]) else []
            new_positions.extend([p.strip() for p in positions if p.strip()])
    
    new_positions = list(set(new_positions))
    new_skills = list(set(new_skills))
    
    return dm.deliver_all(df, evolution_data, new_positions, new_skills, mining_report)

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="岗位能力抽取结果交付工具")
    parser.add_argument("--input", "-i", type=str, help="输入CSV文件路径")
    parser.add_argument("--evolution", "-e", type=str, help="技能演化日志JSON路径")
    parser.add_argument("--output-dir", "-o", type=str, help="输出目录")
    
    args = parser.parse_args()
    
    if args.input:
        create_delivery_package(args.input, args.evolution, args.output_dir)
    else:
        dm = DeliveryManager()
        dm.print_delivery_manifest()