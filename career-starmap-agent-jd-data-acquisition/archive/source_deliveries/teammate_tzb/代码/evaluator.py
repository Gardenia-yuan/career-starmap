import pandas as pd
import numpy as np
from typing import Dict, List, Tuple, Set, Any
from collections import defaultdict
import json
import time

class NumpyEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, np.integer):
            return int(obj)
        elif isinstance(obj, np.floating):
            return float(obj)
        elif isinstance(obj, np.ndarray):
            return obj.tolist()
        return super().default(obj)

class JDEvaluator:
    POSITION_TYPES = ["研发", "算法", "产品", "测试", "运维", "架构", "数据", "销售", "设计", "管理", "其他"]
    SKILL_CATEGORIES = ["编程语言", "开发框架", "数据库", "大数据", "云原生", "AI算法", "前端技术", "运维工具", "测试工具", "其他"]
    
    def __init__(self):
        self.scores = {}
        self.year_scores = {}
        self.llm_vs_rule_scores = {}
        self.evolution_report = {}
        self.conflict_report = {}
    
    def _parse_skill_list(self, skill_str: str) -> Set[str]:
        if not skill_str or str(skill_str).strip() == "" or str(skill_str).strip() == ":":
            return set()
        skills = []
        for s in str(skill_str).split(","):
            s = s.strip()
            if s:
                if ":" in s:
                    s = s.split(":")[0].strip()
                skills.append(s)
        return set(skills)
    
    def _parse_position_type(self, type_str: str) -> str:
        if not type_str or str(type_str).strip() == "":
            return ""
        return str(type_str).strip()
    
    def compute_precision(self, predicted: Set[str], actual: Set[str]) -> float:
        if len(predicted) == 0:
            return 0.0
        intersection = predicted & actual
        return len(intersection) / len(predicted)
    
    def compute_recall(self, predicted: Set[str], actual: Set[str]) -> float:
        if len(actual) == 0:
            return 0.0
        intersection = predicted & actual
        return len(intersection) / len(actual)
    
    def compute_f1(self, precision: float, recall: float) -> float:
        if precision + recall == 0:
            return 0.0
        return 2 * precision * recall / (precision + recall)
    
    def evaluate_skills(self, predicted_skills: str, actual_skills: str) -> Dict[str, float]:
        pred_set = self._parse_skill_list(predicted_skills)
        actual_set = self._parse_skill_list(actual_skills)
        
        precision = self.compute_precision(pred_set, actual_set)
        recall = self.compute_recall(pred_set, actual_set)
        f1 = self.compute_f1(precision, recall)
        
        return {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "predicted_count": len(pred_set),
            "actual_count": len(actual_set),
            "correct_count": len(pred_set & actual_set),
            "predicted": sorted(list(pred_set)),
            "actual": sorted(list(actual_set)),
            "missed": sorted(list(actual_set - pred_set)),
            "extra": sorted(list(pred_set - actual_set))
        }
    
    def evaluate_position_type(self, predicted_type: str, actual_type: str) -> Dict[str, float]:
        pred_type = self._parse_position_type(predicted_type)
        actual_type = self._parse_position_type(actual_type)
        
        accuracy = 1.0 if pred_type == actual_type else 0.0
        
        return {
            "accuracy": accuracy,
            "predicted": pred_type,
            "actual": actual_type,
            "correct": pred_type == actual_type
        }
    
    def evaluate_single_record(self, row: pd.Series, pred_prefix: str = "", 
                              actual_prefix: str = "标注") -> Dict[str, Any]:
        results = {}
        
        pred_skills = row.get(f"{pred_prefix}提取技能", row.get("提取技能", ""))
        actual_skills = row.get(f"{actual_prefix}技能标签", "")
        results["skill_evaluation"] = self.evaluate_skills(pred_skills, actual_skills)
        
        pred_position = row.get(f"{pred_prefix}position_type", row.get("position_type", ""))
        actual_position = row.get(f"{actual_prefix}岗位类别", "")
        results["position_evaluation"] = self.evaluate_position_type(pred_position, actual_position)
        
        results["year"] = row.get("year", row.get("招聘发布年份", 2026))
        results["position_name"] = row.get("标准化岗位", "")
        results["data_quality"] = row.get("data_quality", "")
        results["llm_clean_flag"] = row.get("llm_clean_flag", "")
        results["conflict_types"] = row.get("conflict_types", "")
        
        return results
    
    def evaluate_batch(self, df: pd.DataFrame, pred_prefix: str = "", 
                       actual_prefix: str = "标注") -> Dict[str, Any]:
        print(f"\n📊 开始评测，共 {len(df)} 条记录")
        
        if len(df) == 0:
            return {
                "total_records": 0,
                "skill_metrics": {"precision": 0.0, "recall": 0.0, "f1": 0.0, "avg_predicted_count": 0.0, "avg_actual_count": 0.0, "avg_correct_count": 0.0, "zero_predicted": 0, "zero_actual": 0},
                "position_metrics": {"accuracy": 0.0, "correct_count": 0, "incorrect_count": 0},
                "per_record_skill": [],
                "per_record_position": []
            }
        
        skill_results = []
        position_results = []
        
        for _, row in df.iterrows():
            record_result = self.evaluate_single_record(row, pred_prefix, actual_prefix)
            skill_results.append(record_result["skill_evaluation"])
            position_results.append(record_result["position_evaluation"])
        
        skill_df = pd.DataFrame(skill_results)
        position_df = pd.DataFrame(position_results)
        
        overall = {
            "total_records": len(df),
            "skill_metrics": {
                "precision": float(skill_df["precision"].mean()),
                "recall": float(skill_df["recall"].mean()),
                "f1": float(skill_df["f1"].mean()),
                "avg_predicted_count": float(skill_df["predicted_count"].mean()),
                "avg_actual_count": float(skill_df["actual_count"].mean()),
                "avg_correct_count": float(skill_df["correct_count"].mean()),
                "zero_predicted": int((skill_df["predicted_count"] == 0).sum()),
                "zero_actual": int((skill_df["actual_count"] == 0).sum()),
            },
            "position_metrics": {
                "accuracy": float(position_df["accuracy"].mean()),
                "correct_count": int(position_df["correct"].sum()),
                "incorrect_count": int(len(df) - position_df["correct"].sum()),
            },
            "per_record_skill": skill_results,
            "per_record_position": position_results
        }
        
        self.scores = overall
        return overall
    
    def evaluate_by_year(self, df: pd.DataFrame, pred_prefix: str = "", 
                         actual_prefix: str = "标注") -> Dict[str, Any]:
        print(f"\n📅 按年份维度评测")
        
        year_scores = {}
        years = sorted(df["year"].unique()) if "year" in df.columns else [2026]
        
        for year in years:
            year_df = df[df["year"] == year] if "year" in df.columns else df
            if len(year_df) == 0:
                continue
            
            year_result = self.evaluate_batch(year_df, pred_prefix, actual_prefix)
            year_scores[year] = year_result
        
        self.year_scores = year_scores
        return year_scores
    
    def evaluate_by_position_type(self, df: pd.DataFrame, pred_prefix: str = "",
                                  actual_prefix: str = "标注") -> Dict[str, Any]:
        print(f"\n🏢 按岗位类型维度评测")
        
        type_scores = {}
        
        for pos_type in self.POSITION_TYPES:
            type_df = df[df.get(f"{actual_prefix}岗位类别", "") == pos_type]
            if len(type_df) == 0:
                continue
            
            type_result = self.evaluate_batch(type_df, pred_prefix, actual_prefix)
            type_scores[pos_type] = type_result
        
        return type_scores
    
    def evaluate_llm_vs_rule(self, df: pd.DataFrame, actual_prefix: str = "标注") -> Dict[str, Any]:
        print(f"\n🔄 LLM vs 规则抽取对比评测")
        
        if "llm_clean_flag" not in df.columns:
            df["llm_clean_flag"] = "rule_only"
        
        rule_df = df[df["llm_clean_flag"] != "llm_enhanced"].copy()
        llm_df = df[df["llm_clean_flag"] == "llm_enhanced"].copy()
        
        rule_result = self.evaluate_batch(rule_df, actual_prefix=actual_prefix)
        
        if len(llm_df) > 0:
            llm_result = self.evaluate_batch(llm_df, actual_prefix=actual_prefix)
        else:
            llm_result = {
                "total_records": 0,
                "skill_metrics": {"precision": 0.0, "recall": 0.0, "f1": 0.0, "avg_predicted_count": 0.0, "avg_actual_count": 0.0, "avg_correct_count": 0.0, "zero_predicted": 0, "zero_actual": 0},
                "position_metrics": {"accuracy": 0.0, "correct_count": 0, "incorrect_count": 0},
                "per_record_skill": [],
                "per_record_position": []
            }
        
        comparison = {
            "rule_based": {
                "records": len(rule_df),
                **rule_result
            },
            "llm_enhanced": {
                "records": len(llm_df),
                **llm_result
            },
            "comparison": {
                "skill_f1_improvement": float(llm_result["skill_metrics"]["f1"] - rule_result["skill_metrics"]["f1"]),
                "position_accuracy_improvement": float(llm_result["position_metrics"]["accuracy"] - rule_result["position_metrics"]["accuracy"]),
                "skill_precision_gap": float(llm_result["skill_metrics"]["precision"] - rule_result["skill_metrics"]["precision"]),
                "skill_recall_gap": float(llm_result["skill_metrics"]["recall"] - rule_result["skill_metrics"]["recall"]),
            }
        }
        
        self.llm_vs_rule_scores = comparison
        return comparison
    
    def evaluate_cleaning_dimensions(self, df: pd.DataFrame) -> Dict[str, Any]:
        print(f"\n🧹 清洗维度统计")
        
        def safe_sum(series):
            if isinstance(series, pd.Series):
                return int(series.sum())
            return 0
        
        def safe_mean(series):
            if isinstance(series, pd.Series):
                return float(series.mean())
            return 0.0
        
        stats = {
            "total_records": len(df),
            "expired_data": {
                "count": safe_sum(df["time_weight_label"] == "expired") if "time_weight_label" in df.columns else 0,
                "ratio": safe_mean(df["time_weight_label"] == "expired") if "time_weight_label" in df.columns else 0.0
            },
            "llm_clean_success": {
                "count": safe_sum(df["llm_clean_flag"] == "llm_enhanced") if "llm_clean_flag" in df.columns else 0,
                "ratio": safe_mean(df["llm_clean_flag"] == "llm_enhanced") if "llm_clean_flag" in df.columns else 0.0
            },
            "rule_clean_only": {
                "count": safe_sum(df["llm_clean_flag"] == "rule_only") if "llm_clean_flag" in df.columns else 0,
                "ratio": safe_mean(df["llm_clean_flag"] == "rule_only") if "llm_clean_flag" in df.columns else 0.0
            },
            "llm_fail_count": {
                "count": safe_sum(df["llm_clean_flag"] == "llm_fail") if "llm_clean_flag" in df.columns else 0,
                "ratio": safe_mean(df["llm_clean_flag"] == "llm_fail") if "llm_clean_flag" in df.columns else 0.0
            },
            "conflict_samples": {
                "position_conflict": safe_sum(df["extraction_conflicts"].str.contains("conflict_position", na=False)) if "extraction_conflicts" in df.columns else 0,
                "type_conflict": safe_sum(df["extraction_conflicts"].str.contains("conflict_position_type", na=False)) if "extraction_conflicts" in df.columns else 0,
                "education_conflict": safe_sum(df["extraction_conflicts"].str.contains("conflict_education", na=False)) if "extraction_conflicts" in df.columns else 0,
                "experience_conflict": safe_sum(df["extraction_conflicts"].str.contains("conflict_experience", na=False)) if "extraction_conflicts" in df.columns else 0,
                "any_conflict": safe_sum(df["extraction_conflicts"] != "") if "extraction_conflicts" in df.columns else 0
            },
            "noise_skills": {
                "count": safe_sum(df["data_quality"].str.contains("noise_skill", na=False)) if "data_quality" in df.columns else 0,
                "ratio": safe_mean(df["data_quality"].str.contains("noise_skill", na=False)) if "data_quality" in df.columns else 0.0
            },
            "short_jd": {
                "count": safe_sum(df["data_quality"].str.contains("short_jd", na=False)) if "data_quality" in df.columns else 0,
                "ratio": safe_mean(df["data_quality"].str.contains("short_jd", na=False)) if "data_quality" in df.columns else 0.0
            },
            "long_jd": {
                "count": safe_sum(df["data_quality"].str.contains("long_jd", na=False)) if "data_quality" in df.columns else 0,
                "ratio": safe_mean(df["data_quality"].str.contains("long_jd", na=False)) if "data_quality" in df.columns else 0.0
            },
            "year_outdated": {
                "count": safe_sum(df["data_quality"].str.contains("year_outdated", na=False)) if "data_quality" in df.columns else 0,
                "ratio": safe_mean(df["data_quality"].str.contains("year_outdated", na=False)) if "data_quality" in df.columns else 0.0
            },
            "year_distribution": {},
            "time_weight_distribution": {},
            "data_quality_distribution": {}
        }
        
        if "year" in df.columns:
            stats["year_distribution"] = {int(k): int(v) for k, v in dict(df["year"].value_counts().sort_index()).items()}
        
        if "time_weight" in df.columns:
            stats["time_weight_distribution"] = {float(k): int(v) for k, v in dict(df["time_weight"].value_counts().sort_index()).items()}
        
        if "data_quality" in df.columns:
            quality_counts = defaultdict(int)
            for val in df["data_quality"].dropna():
                flags = str(val).split(",")
                for flag in flags:
                    if flag.strip():
                        quality_counts[flag.strip()] += 1
            stats["data_quality_distribution"] = dict(quality_counts)
        
        return stats
    
    def evaluate_evolution(self, df: pd.DataFrame) -> Dict[str, Any]:
        print(f"\n📈 岗位技能演化分析")
        
        evolution = {
            "yearly_skills": {},
            "yearly_positions": {},
            "skill_growth": {},
            "position_growth": {},
            "skill_changes": {},
            "position_changes": {},
            "new_skills_by_year": {},
            "obsolete_skills_by_year": {},
            "skill_evolution_summary": {},
            "position_evolution_summary": {}
        }
        
        years = sorted(df["year"].unique()) if "year" in df.columns else [2026]
        
        all_skills_by_year = {}
        all_positions_by_year = {}
        
        for year in years:
            year_df = df[df["year"] == year] if "year" in df.columns else df
            
            skills_set = set()
            positions_set = set()
            
            for _, row in year_df.iterrows():
                skills = self._parse_skill_list(row.get("提取技能", ""))
                skills_set.update(skills)
                
                pos = str(row.get("标准化岗位", "")).strip()
                if pos:
                    positions_set.add(pos)
            
            all_skills_by_year[year] = skills_set
            all_positions_by_year[year] = positions_set
            
            evolution["yearly_skills"][year] = {
                "count": len(skills_set),
                "skills": list(skills_set)[:50]
            }
            
            evolution["yearly_positions"][year] = {
                "count": len(positions_set),
                "positions": list(positions_set)[:30]
            }
        
        for i in range(1, len(years)):
            prev_year = years[i-1]
            curr_year = years[i]
            
            prev_skills = all_skills_by_year.get(prev_year, set())
            curr_skills = all_skills_by_year.get(curr_year, set())
            
            new_skills = curr_skills - prev_skills
            removed_skills = prev_skills - curr_skills
            
            evolution["skill_changes"][f"{prev_year}_{curr_year}"] = {
                "new_skills": list(new_skills),
                "removed_skills": list(removed_skills),
                "new_count": len(new_skills),
                "removed_count": len(removed_skills)
            }
            
            prev_positions = all_positions_by_year.get(prev_year, set())
            curr_positions = all_positions_by_year.get(curr_year, set())
            
            new_positions = curr_positions - prev_positions
            removed_positions = prev_positions - curr_positions
            
            evolution["position_changes"][f"{prev_year}_{curr_year}"] = {
                "new_positions": list(new_positions),
                "removed_positions": list(removed_positions),
                "new_count": len(new_positions),
                "removed_count": len(removed_positions)
            }
        
        all_skills = set.union(*all_skills_by_year.values()) if all_skills_by_year else set()
        all_positions = set.union(*all_positions_by_year.values()) if all_positions_by_year else set()
        
        if len(years) >= 2:
            early_years = [y for y in years if y <= 2021]
            recent_years = [y for y in years if y >= 2024]
            
            for skill in all_skills:
                skill_years = set()
                for year, skills in all_skills_by_year.items():
                    if skill in skills:
                        skill_years.add(year)
                
                appears_in_early = any(y in skill_years for y in early_years)
                appears_in_recent = any(y in skill_years for y in recent_years)
                
                if appears_in_early and not appears_in_recent:
                    for year in early_years:
                        if year in skill_years:
                            if year not in evolution["obsolete_skills_by_year"]:
                                evolution["obsolete_skills_by_year"][year] = []
                            evolution["obsolete_skills_by_year"][year].append(skill)
                
                if appears_in_recent and not appears_in_early:
                    for year in recent_years:
                        if year in skill_years:
                            if year not in evolution["new_skills_by_year"]:
                                evolution["new_skills_by_year"][year] = []
                            evolution["new_skills_by_year"][year].append(skill)
        
        evolution["skill_evolution_summary"] = {
            "total_unique_skills": len(all_skills),
            "total_new_skills": sum(len(v) for v in evolution["new_skills_by_year"].values()),
            "total_obsolete_skills": sum(len(v) for v in evolution["obsolete_skills_by_year"].values()),
            "growth_rate": {}
        }
        
        evolution["position_evolution_summary"] = {
            "total_unique_positions": len(all_positions),
            "growth_rate": {}
        }
        
        for i in range(1, len(years)):
            prev_count = len(all_skills_by_year.get(years[i-1], set()))
            curr_count = len(all_skills_by_year.get(years[i], set()))
            if prev_count > 0:
                evolution["skill_evolution_summary"]["growth_rate"][f"{years[i-1]}_{years[i]}"] = (curr_count - prev_count) / prev_count
            
            prev_pos_count = len(all_positions_by_year.get(years[i-1], set()))
            curr_pos_count = len(all_positions_by_year.get(years[i], set()))
            if prev_pos_count > 0:
                evolution["position_evolution_summary"]["growth_rate"][f"{years[i-1]}_{years[i]}"] = (curr_pos_count - prev_pos_count) / prev_pos_count
        
        self.evolution_report = evolution
        return evolution
    
    def get_confusion_matrix(self, df: pd.DataFrame, actual_prefix: str = "标注",
                             year_filter: int = None, position_type_filter: str = None) -> pd.DataFrame:
        position_types = self.POSITION_TYPES
        
        if year_filter is not None and "year" in df.columns:
            df = df[df["year"] == year_filter]
        
        if position_type_filter is not None:
            df = df[df.get(f"{actual_prefix}岗位类别", "") == position_type_filter]
        
        matrix = pd.DataFrame(0, index=position_types, columns=position_types)
        
        for _, row in df.iterrows():
            pred = self._parse_position_type(row.get("position_type", ""))
            actual = self._parse_position_type(row.get(f"{actual_prefix}岗位类别", ""))
            
            if pred not in position_types:
                pred = "其他"
            if actual not in position_types:
                actual = "其他"
            
            matrix.loc[actual, pred] += 1
        
        return matrix
    
    def get_yearly_confusion_matrices(self, df: pd.DataFrame, actual_prefix: str = "标注") -> Dict[int, pd.DataFrame]:
        matrices = {}
        years = sorted(df["year"].unique()) if "year" in df.columns else [2026]
        
        for year in years:
            matrices[year] = self.get_confusion_matrix(df, actual_prefix, year_filter=year)
        
        return matrices
    
    def get_position_type_confusion_matrices(self, df: pd.DataFrame, actual_prefix: str = "标注") -> Dict[str, pd.DataFrame]:
        matrices = {}
        
        for pos_type in self.POSITION_TYPES:
            type_df = df[df.get(f"{actual_prefix}岗位类别", "") == pos_type]
            if len(type_df) > 0:
                matrices[pos_type] = self.get_confusion_matrix(df, actual_prefix, position_type_filter=pos_type)
        
        return matrices
    
    def print_confusion_matrix(self, df: pd.DataFrame, actual_prefix: str = "标注",
                               year_filter: int = None):
        matrix = self.get_confusion_matrix(df, actual_prefix, year_filter)
        
        if year_filter:
            print(f"\n🔍 岗位类型混淆矩阵 ({year_filter}年) (行=真实, 列=预测)")
        else:
            print("\n🔍 岗位类型混淆矩阵 (行=真实, 列=预测)")
        print(matrix.to_string())
        
        print("\n📊 各类别详细统计")
        for pos_type in matrix.index:
            total = matrix.loc[pos_type].sum()
            correct = matrix.loc[pos_type, pos_type]
            if total > 0:
                accuracy = correct / total
                print(f"   {pos_type}: 总数={total}, 正确={correct}, 准确率={accuracy:.2%}")
    
    def print_yearly_confusion_matrices(self, df: pd.DataFrame, actual_prefix: str = "标注"):
        matrices = self.get_yearly_confusion_matrices(df, actual_prefix)
        
        for year in sorted(matrices.keys()):
            print(f"\n{'='*60}")
            print(f"📅 {year}年岗位类型混淆矩阵")
            print(f"{'='*60}")
            
            matrix = matrices[year]
            print(matrix.to_string())
            
            print("\n📊 各类别准确率")
            for pos_type in matrix.index:
                total = matrix.loc[pos_type].sum()
                correct = matrix.loc[pos_type, pos_type]
                if total > 0:
                    accuracy = correct / total
                    print(f"   {pos_type}: {accuracy:.2%}")
    
    def evaluate_conflicts(self, df: pd.DataFrame) -> Dict[str, Any]:
        print(f"\n⚔️ 冲突分析")
        
        conflicts = {
            "total_conflicts": 0,
            "conflict_type_distribution": {},
            "conflict_by_year": {},
            "conflict_details": [],
            "conflict_position_pairs": []
        }
        
        conflict_type_map = {
            "conflict_position": "岗位名称冲突",
            "conflict_position_type": "岗位类型冲突",
            "conflict_education": "学历要求冲突",
            "conflict_experience": "经验要求冲突",
            "llm_vs_rule_position": "LLM与规则岗位冲突"
        }
        
        for _, row in df.iterrows():
            row_conflicts = []
            
            if "extraction_conflicts" in df.columns and pd.notna(row["extraction_conflicts"]):
                conflict_str = str(row["extraction_conflicts"])
                for c in conflict_str.split(","):
                    c = c.strip()
                    if c and c in conflict_type_map:
                        row_conflicts.append(c)
            
            if "conflict_types" in df.columns and pd.notna(row["conflict_types"]):
                for c in str(row["conflict_types"]).split(","):
                    c = c.strip()
                    if c and c not in row_conflicts:
                        row_conflicts.append(c)
            
            if row_conflicts:
                conflicts["total_conflicts"] += 1
                
                for c in row_conflicts:
                    conflicts["conflict_type_distribution"][c] = conflicts["conflict_type_distribution"].get(c, 0) + 1
                
                year = row.get("year", 2026)
                conflicts["conflict_by_year"][year] = conflicts["conflict_by_year"].get(year, 0) + 1
                
                conflicts["conflict_details"].append({
                    "year": year,
                    "企业名称": row.get("企业名称", ""),
                    "招聘岗位": row.get("招聘岗位", ""),
                    "标准化岗位": row.get("标准化岗位", ""),
                    "llm_position": row.get("llm_position", ""),
                    "conflict_types": row_conflicts,
                    "data_quality": row.get("data_quality", "")
                })
                
                if "conflict_position" in row_conflicts or "llm_vs_rule_position" in row_conflicts:
                    conflicts["conflict_position_pairs"].append({
                        "企业名称": row.get("企业名称", ""),
                        "招聘岗位": row.get("招聘岗位", ""),
                        "规则结果": row.get("标准化岗位", ""),
                        "LLM结果": row.get("llm_position", ""),
                        "年份": year
                    })
        
        conflicts["conflict_type_distribution"] = {conflict_type_map.get(k, k): v for k, v in conflicts["conflict_type_distribution"].items()}
        
        self.conflict_report = conflicts
        return conflicts
    
    def evaluate_new_skills(self, df: pd.DataFrame, dict_loader) -> Dict[str, Any]:
        print(f"\n🎯 新词挖掘评估")
        
        new_skills_report = {
            "total_new_candidates": 0,
            "new_candidates_by_year": {},
            "top_new_candidates": [],
            "yearly_new_skill_count": {}
        }
        
        years = sorted(df["year"].unique()) if "year" in df.columns else [2026]
        
        new_skill_freq = defaultdict(int)
        new_skill_year_dist = defaultdict(set)
        
        for _, row in df.iterrows():
            year = row.get("year", 2026)
            skills = self._parse_skill_list(row.get("提取技能", ""))
            
            for skill in skills:
                if skill and skill not in dict_loader.SKILL_MAP:
                    new_skill_freq[skill] += 1
                    new_skill_year_dist[skill].add(year)
        
        for year in years:
            year_df = df[df["year"] == year] if "year" in df.columns else df
            
            year_new_count = 0
            for _, row in year_df.iterrows():
                skills = self._parse_skill_list(row.get("提取技能", ""))
                for skill in skills:
                    if skill and skill not in dict_loader.SKILL_MAP:
                        year_new_count += 1
            
            new_skills_report["yearly_new_skill_count"][year] = year_new_count
            
            year_new_candidates = []
            for skill, freq in new_skill_freq.items():
                if year in new_skill_year_dist[skill]:
                    year_new_candidates.append({"skill": skill, "frequency": freq})
            
            year_new_candidates.sort(key=lambda x: -x["frequency"])
            new_skills_report["new_candidates_by_year"][year] = year_new_candidates[:20]
        
        sorted_new = sorted(new_skill_freq.items(), key=lambda x: -x[1])
        new_skills_report["total_new_candidates"] = len(sorted_new)
        new_skills_report["top_new_candidates"] = [{"skill": s, "frequency": f} for s, f in sorted_new[:30]]
        
        return new_skills_report
    
    def print_report(self, results: Dict[str, Any] = None, 
                     year_scores: Dict[str, Any] = None,
                     llm_vs_rule: Dict[str, Any] = None,
                     cleaning_stats: Dict[str, Any] = None,
                     evolution_report: Dict[str, Any] = None,
                     conflict_report: Dict[str, Any] = None,
                     type_scores: Dict[str, Any] = None):
        if results is None:
            results = self.scores
        
        print("\n" + "=" * 80)
        print("📈 JD抽取评测报告 - 多年份增强版")
        print("=" * 80)
        
        print(f"\n📋 总体统计")
        print(f"   测试记录数: {results['total_records']}")
        
        print(f"\n🔧 技能抽取指标")
        sm = results["skill_metrics"]
        print(f"   精确率(Precision): {sm['precision']:.4f}")
        print(f"   召回率(Recall):    {sm['recall']:.4f}")
        print(f"   F1分数:            {sm['f1']:.4f}")
        print(f"   平均预测技能数:     {sm['avg_predicted_count']:.2f}")
        print(f"   平均真实技能数:     {sm['avg_actual_count']:.2f}")
        print(f"   平均正确技能数:     {sm['avg_correct_count']:.2f}")
        
        print(f"\n🏢 岗位类型识别指标")
        pm = results["position_metrics"]
        print(f"   准确率(Accuracy):  {pm['accuracy']:.4f}")
        print(f"   正确数:            {pm['correct_count']}")
        print(f"   错误数:            {pm['incorrect_count']}")
        
        if type_scores:
            print(f"\n" + "-" * 80)
            print("🏢 按岗位类型维度评测")
            print("-" * 80)
            for pos_type, ts in sorted(type_scores.items()):
                print(f"\n   {pos_type} ({ts['total_records']} 条):")
                print(f"      技能F1: {ts['skill_metrics']['f1']:.4f}")
                print(f"      岗位准确率: {ts['position_metrics']['accuracy']:.4f}")
        
        if year_scores:
            print(f"\n" + "-" * 80)
            print("📅 按年份维度评测结果")
            print("-" * 80)
            for year in sorted(year_scores.keys()):
                ys = year_scores[year]
                print(f"\n   {year}年 ({ys['total_records']} 条):")
                print(f"      技能F1: {ys['skill_metrics']['f1']:.4f}")
                print(f"      岗位准确率: {ys['position_metrics']['accuracy']:.4f}")
        
        if llm_vs_rule:
            print(f"\n" + "-" * 80)
            print("🔄 LLM vs 规则抽取对比")
            print("-" * 80)
            rule = llm_vs_rule["rule_based"]
            llm = llm_vs_rule["llm_enhanced"]
            comp = llm_vs_rule["comparison"]
            
            print(f"\n   规则抽取 ({rule['records']} 条):")
            print(f"      技能F1: {rule['skill_metrics']['f1']:.4f}")
            print(f"      岗位准确率: {rule['position_metrics']['accuracy']:.4f}")
            
            print(f"\n   LLM增强 ({llm['records']} 条):")
            print(f"      技能F1: {llm['skill_metrics']['f1']:.4f}")
            print(f"      岗位准确率: {llm['position_metrics']['accuracy']:.4f}")
            
            print(f"\n   提升幅度:")
            print(f"      技能F1提升: {'+' if comp['skill_f1_improvement'] >= 0 else ''}{comp['skill_f1_improvement']:.4f}")
            print(f"      岗位准确率提升: {'+' if comp['position_accuracy_improvement'] >= 0 else ''}{comp['position_accuracy_improvement']:.4f}")
        
        if cleaning_stats:
            print(f"\n" + "-" * 80)
            print("🧹 清洗维度统计")
            print("-" * 80)
            
            print(f"\n   过期数据(2020-2021):")
            print(f"      数量: {cleaning_stats['expired_data']['count']}")
            print(f"      占比: {cleaning_stats['expired_data']['ratio']:.2%}")
            
            print(f"\n   LLM清洗成功率:")
            print(f"      数量: {cleaning_stats['llm_clean_success']['count']}")
            print(f"      占比: {cleaning_stats['llm_clean_success']['ratio']:.2%}")
            
            print(f"\n   LLM清洗失败:")
            print(f"      数量: {cleaning_stats['llm_fail_count']['count']}")
            print(f"      占比: {cleaning_stats['llm_fail_count']['ratio']:.2%}")
            
            print(f"\n   年份过期标记:")
            print(f"      数量: {cleaning_stats['year_outdated']['count']}")
            print(f"      占比: {cleaning_stats['year_outdated']['ratio']:.2%}")
            
            print(f"\n   冲突样本:")
            print(f"      岗位冲突: {cleaning_stats['conflict_samples']['position_conflict']}")
            print(f"      类型冲突: {cleaning_stats['conflict_samples']['type_conflict']}")
            print(f"      学历冲突: {cleaning_stats['conflict_samples']['education_conflict']}")
            print(f"      经验冲突: {cleaning_stats['conflict_samples']['experience_conflict']}")
            print(f"      任意冲突: {cleaning_stats['conflict_samples']['any_conflict']}")
            
            print(f"\n   噪声技能:")
            print(f"      数量: {cleaning_stats['noise_skills']['count']}")
            print(f"      占比: {cleaning_stats['noise_skills']['ratio']:.2%}")
            
            print(f"\n   年份分布:")
            for year, count in sorted(cleaning_stats['year_distribution'].items()):
                print(f"      {year}年: {count} 条")
            
            if cleaning_stats.get('data_quality_distribution'):
                print(f"\n   数据质量分布:")
                for flag, count in sorted(cleaning_stats['data_quality_distribution'].items()):
                    print(f"      {flag}: {count} 条")
        
        if evolution_report:
            print(f"\n" + "-" * 80)
            print("📈 岗位技能演化分析")
            print("-" * 80)
            
            print(f"\n   各年份技能数量:")
            for year in sorted(evolution_report["yearly_skills"].keys()):
                print(f"      {year}年: {evolution_report['yearly_skills'][year]['count']} 个技能")
            
            print(f"\n   各年份岗位数量:")
            for year in sorted(evolution_report["yearly_positions"].keys()):
                print(f"      {year}年: {evolution_report['yearly_positions'][year]['count']} 个岗位")
            
            print(f"\n   技能变化趋势:")
            for period, changes in evolution_report["skill_changes"].items():
                print(f"      {period}: 新增{changes['new_count']}个, 淘汰{changes['removed_count']}个")
            
            print(f"\n   岗位变化趋势:")
            for period, changes in evolution_report["position_changes"].items():
                print(f"      {period}: 新增{changes['new_count']}个, 淘汰{changes['removed_count']}个")
            
            if evolution_report["new_skills_by_year"]:
                print(f"\n   新增技能(近年出现):")
                for year, skills in evolution_report["new_skills_by_year"].items():
                    print(f"      {year}年: {len(skills)} 个")
            
            if evolution_report["obsolete_skills_by_year"]:
                print(f"\n   淘汰技能(仅旧年份):")
                for year, skills in evolution_report["obsolete_skills_by_year"].items():
                    print(f"      {year}年: {len(skills)} 个")
        
        if conflict_report:
            print(f"\n" + "-" * 80)
            print("⚔️ 冲突分析报告")
            print("-" * 80)
            
            print(f"\n   总冲突数: {conflict_report['total_conflicts']}")
            
            print(f"\n   冲突类型分布:")
            for ctype, count in conflict_report["conflict_type_distribution"].items():
                print(f"      {ctype}: {count} 条")
            
            print(f"\n   冲突按年份分布:")
            for year, count in sorted(conflict_report["conflict_by_year"].items()):
                print(f"      {year}年: {count} 条")
        
        print("\n" + "=" * 80)
    
    def _convert_numpy_keys(self, data):
        if isinstance(data, dict):
            return {self._convert_numpy_keys(k): self._convert_numpy_keys(v) for k, v in data.items()}
        elif isinstance(data, list):
            return [self._convert_numpy_keys(item) for item in data]
        elif isinstance(data, np.integer):
            return int(data)
        elif isinstance(data, np.floating):
            return float(data)
        else:
            return data
    
    def save_report(self, results: Dict[str, Any], output_path: str,
                    year_scores: Dict[str, Any] = None,
                    llm_vs_rule: Dict[str, Any] = None,
                    cleaning_stats: Dict[str, Any] = None,
                    evolution_report: Dict[str, Any] = None,
                    mining_report: Dict[str, Any] = None,
                    conflict_report: Dict[str, Any] = None,
                    type_scores: Dict[str, Any] = None):
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        
        if year_scores:
            year_scores = {int(k): v for k, v in year_scores.items()}
        
        if type_scores:
            type_scores = {str(k): v for k, v in type_scores.items()}
        
        if cleaning_stats and "year_distribution" in cleaning_stats:
            cleaning_stats["year_distribution"] = {int(k): int(v) for k, v in cleaning_stats["year_distribution"].items()}
        
        report_data = {
            "report_generated_at": timestamp,
            "summary": {
                "total_records": results["total_records"],
                "skill_precision": float(results["skill_metrics"]["precision"]),
                "skill_recall": float(results["skill_metrics"]["recall"]),
                "skill_f1": float(results["skill_metrics"]["f1"]),
                "position_accuracy": float(results["position_metrics"]["accuracy"]),
            },
            "detailed_results": results,
            "year_scores": year_scores,
            "position_type_scores": type_scores,
            "llm_vs_rule_comparison": llm_vs_rule,
            "cleaning_stats": cleaning_stats,
            "evolution_report": evolution_report,
            "conflict_report": conflict_report,
            "mining_report": mining_report
        }
        
        report_data = self._convert_numpy_keys(report_data)
        
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(report_data, f, ensure_ascii=False, indent=4, cls=NumpyEncoder)
        
        print(f"\n📄 评测报告已保存: {output_path}")
    
    def export_diff_samples(self, df: pd.DataFrame, output_path: str,
                            actual_prefix: str = "标注"):
        diff_samples = []
        
        for _, row in df.iterrows():
            pred_skills = self._parse_skill_list(row.get("提取技能", ""))
            actual_skills = self._parse_skill_list(row.get(f"{actual_prefix}技能标签", ""))
            
            missed = sorted(list(actual_skills - pred_skills))
            extra = sorted(list(pred_skills - actual_skills))
            
            if missed or extra:
                diff_samples.append({
                    "企业名称": row.get("企业名称", ""),
                    "招聘岗位": row.get("招聘岗位", ""),
                    "标准化岗位": row.get("标准化岗位", ""),
                    "year": row.get("year", ""),
                    "predicted_skills": sorted(list(pred_skills)),
                    "actual_skills": sorted(list(actual_skills)),
                    "missed_skills": missed,
                    "extra_skills": extra,
                    "position_type_pred": row.get("position_type", ""),
                    "position_type_actual": row.get(f"{actual_prefix}岗位类别", ""),
                    "data_quality": row.get("data_quality", ""),
                    "llm_clean_flag": row.get("llm_clean_flag", ""),
                    "time_weight": row.get("time_weight", "")
                })
        
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(diff_samples, f, ensure_ascii=False, indent=4, cls=NumpyEncoder)
        
        print(f"\n📄 差异样本已导出: {output_path}, 共 {len(diff_samples)} 条")

class CrossSourceValidator:
    def __init__(self):
        pass
    
    def validate_cross_source_consistency(self, df: pd.DataFrame, 
                                         group_by_columns: List[str] = ["企业名称", "招聘岗位"]) -> Dict[str, Any]:
        grouped = df.groupby(group_by_columns)
        
        inconsistent_groups = []
        consistent_count = 0
        
        for name, group in grouped:
            if len(group) <= 1:
                consistent_count += 1
                continue
            
            skill_sets = []
            position_types = []
            
            for _, row in group.iterrows():
                skills = set([s.strip() for s in str(row.get("提取技能", "")).split(",") if s.strip()])
                skill_sets.append(skills)
                position_types.append(str(row.get("position_type", "")).strip())
            
            all_skills = set.union(*skill_sets) if skill_sets else set()
            common_skills = set.intersection(*skill_sets) if len(skill_sets) > 1 else skill_sets[0]
            
            skill_consistency = len(common_skills) / len(all_skills) if all_skills else 1.0
            
            position_consistent = len(set(position_types)) == 1
            
            if skill_consistency < 0.7 or not position_consistent:
                inconsistent_groups.append({
                    "group_key": name,
                    "source_count": len(group),
                    "sources": list(group["data_source"].unique()) if "data_source" in group.columns else [],
                    "skill_consistency": skill_consistency,
                    "position_consistent": position_consistent,
                    "skill_sets": [sorted(list(s)) for s in skill_sets],
                    "position_types": position_types,
                    "years": sorted(list(group["year"].unique())) if "year" in group.columns else [],
                    "conflict_level": "high" if skill_consistency < 0.5 else "medium"
                })
            else:
                consistent_count += 1
        
        total_groups = len(grouped)
        inconsistency_rate = len(inconsistent_groups) / total_groups if total_groups > 0 else 0
        
        return {
            "total_groups": total_groups,
            "consistent_groups": consistent_count,
            "inconsistent_groups": len(inconsistent_groups),
            "inconsistency_rate": inconsistency_rate,
            "inconsistent_details": inconsistent_groups,
            "high_conflict_groups": [g for g in inconsistent_groups if g["conflict_level"] == "high"],
            "medium_conflict_groups": [g for g in inconsistent_groups if g["conflict_level"] == "medium"]
        }
    
    def validate_cross_year_consistency(self, df: pd.DataFrame) -> Dict[str, Any]:
        print(f"\n🔄 跨年份一致性校验")
        
        grouped = df.groupby(["企业名称", "标准化岗位"])
        
        cross_year_conflicts = []
        consistent_groups = 0
        
        for name, group in grouped:
            if len(group) <= 1:
                consistent_groups += 1
                continue
            
            years = sorted(group["year"].unique())
            if len(years) < 2:
                consistent_groups += 1
                continue
            
            year_skill_sets = {}
            year_position_types = {}
            
            for year in years:
                year_df = group[group["year"] == year]
                skills = set()
                for _, row in year_df.iterrows():
                    skills.update([s.strip() for s in str(row.get("提取技能", "")).split(",") if s.strip()])
                year_skill_sets[year] = skills
                
                position_types = set()
                for _, row in year_df.iterrows():
                    position_types.add(str(row.get("position_type", "")).strip())
                year_position_types[year] = position_types
            
            skill_changes = {}
            for i in range(1, len(years)):
                prev_year = years[i-1]
                curr_year = years[i]
                prev_skills = year_skill_sets.get(prev_year, set())
                curr_skills = year_skill_sets.get(curr_year, set())
                
                skill_changes[f"{prev_year}_{curr_year}"] = {
                    "added": sorted(list(curr_skills - prev_skills)),
                    "removed": sorted(list(prev_skills - curr_skills)),
                    "added_count": len(curr_skills - prev_skills),
                    "removed_count": len(prev_skills - curr_skills)
                }
            
            has_type_conflict = len(set.union(*year_position_types.values())) > 1
            
            if has_type_conflict or any(c["added_count"] > 5 or c["removed_count"] > 5 for c in skill_changes.values()):
                cross_year_conflicts.append({
                    "企业名称": name[0],
                    "标准化岗位": name[1],
                    "years": years,
                    "skill_changes": skill_changes,
                    "position_type_conflict": has_type_conflict,
                    "position_types": {y: list(v) for y, v in year_position_types.items()},
                    "severity": "high" if has_type_conflict else "medium"
                })
            else:
                consistent_groups += 1
        
        return {
            "total_groups": len(grouped),
            "consistent_groups": consistent_groups,
            "conflict_groups": len(cross_year_conflicts),
            "conflict_details": cross_year_conflicts
        }
    
    def print_cross_source_report(self, results: Dict[str, Any]):
        print("\n" + "=" * 80)
        print("🔄 多源数据交叉校验报告")
        print("=" * 80)
        
        print(f"\n📊 总体统计")
        print(f"   总组数: {results['total_groups']}")
        print(f"   一致组数: {results['consistent_groups']}")
        print(f"   不一致组数: {results['inconsistent_groups']}")
        print(f"   不一致率: {results['inconsistency_rate']:.2%}")
        
        if results.get("high_conflict_groups"):
            print(f"\n⚠️ 高冲突组 ({len(results['high_conflict_groups'])} 个):")
            for i, detail in enumerate(results["high_conflict_groups"][:5], 1):
                print(f"\n   {i}. 岗位: {detail['group_key']}")
                print(f"      来源数: {detail['source_count']}")
                print(f"      年份: {detail.get('years', [])}")
                print(f"      技能一致性: {detail['skill_consistency']:.2%}")
        
        if results.get("medium_conflict_groups"):
            print(f"\n⚠️ 中冲突组 ({len(results['medium_conflict_groups'])} 个):")
            for i, detail in enumerate(results["medium_conflict_groups"][:5], 1):
                print(f"\n   {i}. 岗位: {detail['group_key']}")
                print(f"      来源数: {detail['source_count']}")
                print(f"      年份: {detail.get('years', [])}")
                print(f"      技能一致性: {detail['skill_consistency']:.2%}")
        
        if results["inconsistent_details"]:
            print(f"\n📋 不一致组详情 (前5个):")
            for i, detail in enumerate(results["inconsistent_details"][:5], 1):
                print(f"\n   {i}. 岗位: {detail['group_key']}")
                print(f"      来源数: {detail['source_count']}")
                print(f"      年份: {detail.get('years', [])}")
                print(f"      技能一致性: {detail['skill_consistency']:.2%}")
                print(f"      岗位类型一致: {'是' if detail['position_consistent'] else '否'}")

if __name__ == "__main__":
    import os
    
    test_set_path = os.path.join(os.path.dirname(__file__), "人工标注测试集.csv")
    
    if os.path.exists(test_set_path):
        df = pd.read_csv(test_set_path, encoding="utf-8-sig")
        df["year"] = 2026
        
        evaluator = JDEvaluator()
        
        results = evaluator.evaluate_batch(df)
        year_scores = evaluator.evaluate_by_year(df)
        type_scores = evaluator.evaluate_by_position_type(df)
        llm_vs_rule = evaluator.evaluate_llm_vs_rule(df)
        cleaning_stats = evaluator.evaluate_cleaning_dimensions(df)
        evolution_report = evaluator.evaluate_evolution(df)
        conflict_report = evaluator.evaluate_conflicts(df)
        
        evaluator.print_report(results, year_scores, llm_vs_rule, cleaning_stats, evolution_report, conflict_report, type_scores)
        evaluator.print_confusion_matrix(df)
        
        report_path = os.path.join(os.path.dirname(__file__), "evaluation_report.json")
        evaluator.save_report(results, report_path, year_scores, llm_vs_rule, cleaning_stats, evolution_report, None, conflict_report, type_scores)
        
        diff_path = os.path.join(os.path.dirname(__file__), "diff_samples.json")
        evaluator.export_diff_samples(df, diff_path)
        
        validator = CrossSourceValidator()
        cross_results = validator.validate_cross_source_consistency(df)
        validator.print_cross_source_report(cross_results)
    else:
        print(f"❌ 测试集文件不存在: {test_set_path}")