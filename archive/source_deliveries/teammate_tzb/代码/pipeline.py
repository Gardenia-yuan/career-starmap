import pandas as pd
import numpy as np
import hashlib
import os
import time
import json
import re
import signal
from typing import Dict, List, Optional, Any
from collections import defaultdict
from dict_loader import DictLoader
from agent_core import CentralAgent, JDCleanerAgent, BasicInfoExtractorAgent, SkillExtractorAgent, ValidatorAgent, ScenarioExtractorAgent, ResponsibilityExtractorAgent

TIME_WEIGHT_RULES = {
    "2025-2026": {"weight": 1.0, "label": "fresh"},
    "2022-2024": {"weight": 0.6, "label": "normal"},
    "2020-2021": {"weight": 0.2, "label": "expired"}
}

def calculate_time_weight(year):
    if year >= 2025:
        return TIME_WEIGHT_RULES["2025-2026"]
    elif year >= 2022:
        return TIME_WEIGHT_RULES["2022-2024"]
    else:
        return TIME_WEIGHT_RULES["2020-2021"]

class MultiAgentPipeline:
    def __init__(self, dict_loader: Optional[DictLoader] = None):
        self.dict_loader = dict_loader or DictLoader()
        self._init_agents()
        self.processed_count = 0
        self.failed_count = 0
        self.start_time = None
        self.processing_stats = {
            "total_input": 0,
            "total_output": 0,
            "duplicates_removed": 0,
            "cross_year_duplicates": 0,
            "invalid_rows": 0,
            "llm_clean_success": 0,
            "expired_data_count": 0,
            "dict_updated": 0,
            "new_skills_found": 0
        }
    
    def _init_agents(self):
        """初始化6个Agent（含场景和职责）"""
        self.central_agent = CentralAgent(self.dict_loader)
        self.central_agent.register_agent("jd_cleaner", JDCleanerAgent(self.dict_loader))
        self.central_agent.register_agent("basic_extractor", BasicInfoExtractorAgent(self.dict_loader))
        self.central_agent.register_agent("skill_extractor", SkillExtractorAgent(self.dict_loader))
        self.central_agent.register_agent("scenario_extractor", ScenarioExtractorAgent(self.dict_loader))
        self.central_agent.register_agent("responsibility_extractor", ResponsibilityExtractorAgent(self.dict_loader))
        self.central_agent.register_agent("validator", ValidatorAgent(self.dict_loader))
        
        # 更新处理步骤
        self.central_agent.processing_steps = [
            ("jd_cleaner", "JD清洗Agent"),
            ("basic_extractor", "基础信息抽取Agent"),
            ("skill_extractor", "技能抽取Agent"),
            ("scenario_extractor", "行业场景抽取Agent"),
            ("responsibility_extractor", "岗位职责抽取Agent"),
            ("validator", "校验防幻觉Agent")
        ]
    
    def _parse_salary(self, sal_value) -> float:
        if pd.isna(sal_value) or str(sal_value).strip() == "":
            return np.nan
        text = str(sal_value).strip().replace(",", "").replace(" ", "")
        nums = [float(n) for n in re.findall(r"\d+\.?\d*", text)]
        if nums:
            val = nums[0]
            if val > 0:
                return val
        return np.nan
    
    def _generate_record_hash(self, row) -> str:
        key_str = f"{row.get('企业名称', '')}_{row.get('招聘岗位', '')}_{row.get('职位描述', '')}"
        return hashlib.md5(key_str.encode('utf-8')).hexdigest()
    
    def _mark_data_source(self, source_value) -> str:
        if pd.isna(source_value):
            return "未知"
        source = str(source_value).strip()
        if "平台1" in source or "平台一" in source:
            return "平台1"
        elif "平台2" in source or "平台二" in source:
            return "平台2"
        elif "平台3" in source or "平台三" in source:
            return "平台3"
        return source
    
    def process_single_record(self, record: Dict[str, Any]) -> Dict[str, Any]:
        try:
            result = self.central_agent.execute(record)
            self.processed_count += 1
            return result
        except Exception as e:
            self.failed_count += 1
            record["error"] = str(e)
            return record
    
    def process_batch(self, df: pd.DataFrame, output_path: str = None) -> pd.DataFrame:
        self.start_time = time.time()
        self.processed_count = 0
        self.failed_count = 0
        self._interrupted = False
        
        print(f"\n🚀 开始批量处理，共 {len(df)} 条数据")
        print(f"   ⚠️ 按 Ctrl+C 可中断并保存已处理数据")
        
        def signal_handler(signum, frame):
            print("\n\n⚠️ 检测到 Ctrl+C 中断！正在保存已处理数据...")
            self._interrupted = True
        
        original_handler = signal.signal(signal.SIGINT, signal_handler)
        
        results = []
        try:
            for _, row in df.iterrows():
                if self._interrupted:
                    break
                record = row.to_dict()
                result = self.process_single_record(record)
                results.append(result)
                
                if self.processed_count % 50 == 0 and self.processed_count > 0:
                    elapsed = time.time() - self.start_time
                    rate = self.processed_count / elapsed
                    remaining = (len(df) - self.processed_count) / rate
                    print(f"  已处理: {self.processed_count}/{len(df)}, 耗时: {elapsed:.1f}s, 速度: {rate:.1f}条/s, 预计剩余: {remaining:.1f}s")
        finally:
            signal.signal(signal.SIGINT, original_handler)
        
        result_df = pd.DataFrame(results)
        elapsed = time.time() - self.start_time
        
        if self._interrupted:
            print(f"\n⏸️ 批量处理已中断")
            print(f"   已处理: {self.processed_count} 条")
            print(f"   已保存: {len(result_df)} 条")
            print(f"   耗时: {elapsed:.1f}s")
            
            if output_path:
                result_df.to_csv(output_path, index=False, encoding='utf-8-sig')
                print(f"\n💾 已处理数据已保存到: {output_path}")
        else:
            print(f"\n✅ 批量处理完成")
            print(f"   成功: {self.processed_count} 条")
            print(f"   失败: {self.failed_count} 条")
            print(f"   耗时: {elapsed:.1f}s")
            print(f"   平均速度: {len(df)/elapsed:.1f} 条/s")
        
        return result_df
    
    def _find_year_files(self, input_dir):
        year_pattern = re.compile(r'202[0-6]')
        files = []
        
        for filename in os.listdir(input_dir):
            if filename.endswith(('.xlsx', '.csv')) and '人工智能招聘大数据' in filename:
                # 排除输出文件，仅读取原始数据源文件
                if '能力图谱' in filename or 'multiagent' in filename:
                    continue
                match = year_pattern.search(filename)
                if match:
                    year = int(match.group())
                    if 2020 <= year <= 2026:
                        files.append({
                            'path': os.path.join(input_dir, filename),
                            'year': year,
                            'filename': filename
                        })
        
        files.sort(key=lambda x: x['year'])
        return files
    
    def _load_year_file(self, file_info):
        path = file_info['path']
        year = file_info['year']
        
        try:
            if path.endswith('.xlsx'):
                df = pd.read_excel(path)
            else:
                df = pd.read_csv(path, encoding='utf-8-sig', low_memory=False)
            
            df['year'] = year
            
            if '招聘发布年份' not in df.columns or df['招聘发布年份'].isna().all():
                df['招聘发布年份'] = year
            
            print(f"   ✅ 加载 {file_info['filename']}: {len(df)} 条")
            return df
        except Exception as e:
            print(f"   ❌ 加载 {file_info['filename']} 失败: {str(e)[:50]}")
            return None
    
    def preprocess_data(self, input_path: str, years: Optional[List[int]] = None) -> pd.DataFrame:
        print(f"\n📥 读取数据: {input_path}")
        
        if os.path.isdir(input_path):
            files = self._find_year_files(input_path)
            print(f"   发现 {len(files)} 个年份文件: {[f['year'] for f in files]}")
            
            dfs = []
            for file_info in files:
                if years and file_info['year'] not in years:
                    continue
                df = self._load_year_file(file_info)
                if df is not None:
                    dfs.append(df)
            
            if not dfs:
                print("   ❌ 未加载到任何数据")
                return pd.DataFrame()
            
            df = pd.concat(dfs, ignore_index=True)
            print(f"   📦 合并完成: {len(df)} 条")
        else:
            if input_path.endswith(".xlsx"):
                df = pd.read_excel(input_path)
            elif input_path.endswith(".csv"):
                df = pd.read_csv(input_path, encoding="utf-8-sig", low_memory=False)
            else:
                raise ValueError(f"不支持的文件格式: {input_path}")
            
            match = re.search(r'202[0-6]', input_path)
            year = int(match.group()) if match else 2026
            df['year'] = year
            if '招聘发布年份' not in df.columns:
                df['招聘发布年份'] = year
        
        self.processing_stats["total_input"] = len(df)
        print(f"   原始数据: {len(df)} 条, {df.shape[1]} 列")
        
        mask_valid_post = df["招聘岗位"].astype(str).str.strip() != ""
        mask_valid_jd = df["职位描述"].astype(str).str.strip() != ""
        mask_valid_city = df["工作城市"].astype(str).str.strip() != ""
        df = df[mask_valid_post & mask_valid_jd & mask_valid_city].copy()
        self.processing_stats["invalid_rows"] = self.processing_stats["total_input"] - len(df)
        print(f"   过滤无效行后: {len(df)} 条")
        
        df['time_weight'] = df['year'].apply(lambda y: calculate_time_weight(y)['weight'])
        df['time_weight_label'] = df['year'].apply(lambda y: calculate_time_weight(y)['label'])
        weight_dist = df['time_weight'].value_counts()
        print(f"   时序权重分布: {dict(weight_dist)}")
        
        if "来源" in df.columns:
            df["data_source"] = df["来源"].apply(self._mark_data_source)
        else:
            df["data_source"] = "未知"
        
        df["record_hash"] = df.apply(self._generate_record_hash, axis=1)
        duplicate_count = df.duplicated(subset=["record_hash"]).sum()
        df = df.drop_duplicates(subset=["record_hash"], keep="first")
        self.processing_stats["duplicates_removed"] = duplicate_count
        print(f"   去重后: {len(df)} 条 (删除 {duplicate_count} 条重复)")
        
        df = df.sort_values('year', ascending=False)
        original_after_dedup = len(df)
        df = df.drop_duplicates(subset=["企业名称", "招聘岗位"], keep="first")
        cross_year_dup = original_after_dedup - len(df)
        self.processing_stats["cross_year_duplicates"] = cross_year_dup
        print(f"   跨年份去重后: {len(df)} 条 (删除 {cross_year_dup} 条跨年份重复)")
        
        if "最低月薪" in df.columns:
            df["最低月薪"] = df["最低月薪"].apply(self._parse_salary)
        else:
            df["最低月薪"] = np.nan
        
        if "最高月薪" in df.columns:
            df["最高月薪"] = df["最高月薪"].apply(self._parse_salary)
        else:
            df["最高月薪"] = np.nan
        
        mask_salary_valid = ~df["最低月薪"].isna() | ~df["最高月薪"].isna()
        df = df[mask_salary_valid].copy()
        print(f"   保留有效薪资: {len(df)} 条")
        
        df["最低月薪"] = df["最低月薪"].fillna(df["最高月薪"])
        df["最高月薪"] = df["最高月薪"].fillna(df["最低月薪"])
        
        mask_swap = df["最低月薪"] > df["最高月薪"]
        swap_count = mask_swap.sum()
        if swap_count > 0:
            df.loc[mask_swap, ["最低月薪", "最高月薪"]] = df.loc[mask_swap, ["最高月薪", "最低月薪"]].values
            print(f"   修正薪资顺序: {swap_count} 条")
        
        df["平均月薪"] = (df["最低月薪"] + df["最高月薪"]) / 2
        
        self.processing_stats["expired_data_count"] = (df["time_weight_label"] == "expired").sum()
        
        return df
    
    def _weighted_skill_fusion(self, df: pd.DataFrame) -> pd.DataFrame:
        print("\n🔄 多源多年份技能加权融合...")
        
        all_years = sorted(df["year"].unique())
        print(f"   📅 覆盖年份: {all_years}")
        
        skill_weights = defaultdict(float)
        skill_year_dist = defaultdict(set)
        skill_source_dist = defaultdict(set)
        skill_year_weights = defaultdict(lambda: defaultdict(float))
        
        for _, row in df.iterrows():
            weight = row.get("time_weight", 0.5)
            year = row.get("year", 2026)
            source = row.get("data_source", "未知")
            skills = str(row.get("提取技能", "")).split(",") if pd.notna(row["提取技能"]) else []
            
            for skill in skills:
                if skill.strip():
                    skill_clean = skill.strip()
                    skill_weights[skill_clean] += weight
                    skill_year_dist[skill_clean].add(year)
                    skill_source_dist[skill_clean].add(source)
                    skill_year_weights[skill_clean][year] += weight
        
        THRESHOLD = 1.0
        final_skills = {skill: weight for skill, weight in skill_weights.items() if weight >= THRESHOLD}
        
        noise_skills = []
        for skill, years in skill_year_dist.items():
            if len(years) == 1 and min(years) < 2023:
                noise_skills.append(skill)
        
        single_source_skills = []
        for skill, sources in skill_source_dist.items():
            if len(sources) == 1:
                single_source_skills.append(skill)
        
        new_skills = []
        obsolete_skills = []
        
        if len(all_years) >= 2:
            recent_years = [y for y in all_years if y >= 2024]
            old_years = [y for y in all_years if y <= 2021]
            
            for skill, years in skill_year_dist.items():
                if recent_years and all(y in years for y in recent_years) and not any(y in years for y in old_years):
                    new_skills.append(skill)
                
                if old_years and all(y in years for y in old_years) and not any(y in years for y in recent_years):
                    obsolete_skills.append(skill)
        
        skill_evolution = {}
        for year in sorted(all_years):
            year_skills = []
            for skill, years in skill_year_dist.items():
                if year in years:
                    year_skills.append(skill)
            skill_evolution[year] = {
                "skill_count": len(year_skills),
                "skills": year_skills[:50]
            }
        
        conflict_log = {
            "total_skills": len(skill_weights),
            "final_skills": len(final_skills),
            "noise_skills": noise_skills,
            "single_source_skills": single_source_skills,
            "new_skills": new_skills,
            "obsolete_skills": obsolete_skills,
            "skill_evolution": skill_evolution,
            "top_weight_skills": dict(sorted(skill_weights.items(), key=lambda x: -x[1])[:20]),
            "year_distribution": {y: len([s for s, ys in skill_year_dist.items() if y in ys]) for y in sorted(all_years)}
        }
        
        print(f"   📊 技能加权融合: {len(skill_weights)} -> {len(final_skills)} 个技能")
        print(f"   ⚠️ 噪声技能(仅旧年份): {len(noise_skills)} 个")
        print(f"   ⚠️ 单源技能: {len(single_source_skills)} 个")
        print(f"   🆕 新增技能(近年出现): {len(new_skills)} 个")
        print(f"   🗑️ 淘汰技能(仅旧年份): {len(obsolete_skills)} 个")
        
        def fix_numpy_dict(obj):
            if isinstance(obj, dict):
                new_dict = {}
                for k, v in obj.items():
                    if isinstance(k, np.integer):
                        new_key = int(k)
                    else:
                        new_key = k
                    new_dict[new_key] = fix_numpy_dict(v)
                return new_dict
            elif isinstance(obj, list):
                return [fix_numpy_dict(item) for item in obj]   
            elif isinstance(obj, np.integer):
                return int(obj)
            elif isinstance(obj, np.floating):
                return float(obj)
            elif isinstance(obj, np.ndarray):
                return obj.tolist()
            else:
                return obj

        fixed_log = fix_numpy_dict(conflict_log)
        df["conflict_log"] = json.dumps(fixed_log, ensure_ascii=False)
        df["new_skills"] = ",".join(new_skills)
        df["obsolete_skills"] = ",".join(obsolete_skills)
        
        for idx, row in df.iterrows():
            skills = str(row.get("提取技能", "")).split(",") if pd.notna(row["提取技能"]) else []
            filtered_skills = []
            filtered_levels = []
            filtered_categories = []
            filtered_layers = []
            
            levels = str(row.get("技能级别", "")).split(",") if pd.notna(row["技能级别"]) else []
            categories = str(row.get("技能分类", "")).split(",") if pd.notna(row["技能分类"]) else []
            layers = str(row.get("技术分层", "")).split(",") if pd.notna(row["技术分层"]) else []
            
            for i, skill in enumerate(skills):
                skill_clean = skill.strip()
                if skill_clean and skill_clean in final_skills:
                    filtered_skills.append(skill_clean)
                    filtered_levels.append(levels[i] if i < len(levels) else "familiar")
                    filtered_categories.append(categories[i] if i < len(categories) else "其他")
                    filtered_layers.append(layers[i] if i < len(layers) else "tools")
            
            df.loc[idx, "提取技能"] = ",".join(filtered_skills)
            df.loc[idx, "技能级别"] = ",".join(filtered_levels)
            df.loc[idx, "技能分类"] = ",".join(filtered_categories)
            df.loc[idx, "技术分层"] = ",".join(filtered_layers)
            
            quality_flags = str(row.get("data_quality", "")).split(",")
            for ns in noise_skills:
                if ns in filtered_skills and "noise_skill" not in quality_flags:
                    quality_flags.append("noise_skill")
            df.loc[idx, "data_quality"] = ",".join([f for f in quality_flags if f])
        
        return df
    
    def postprocess_results(self, df: pd.DataFrame) -> pd.DataFrame:
        print("\n📝 结果后处理")
        
        df = self._weighted_skill_fusion(df)
        
        OUTPUT_COLUMNS = [
            "人工智能关键词", "企业名称", "招聘岗位", "标准化岗位", "position_type",
            "工作城市", "工作区域", "最低月薪", "最高月薪", "平均月薪",
            "职位描述", "清洗后职位描述",
            "提取技能", "技能级别", "技能分类", "技术分层", "技能类型",
            "主要行业场景", "次要行业场景", "场景关键词", "场景描述",
            "提取职责", "职责关键词", "职责分类",
            "学历要求", "要求经验", "招聘人数", "招聘类别",
            "初级分类", "工作地点", "招聘发布年份",
            "data_source", "data_quality", "matching_support",
            "year", "time_weight", "time_weight_label", "llm_clean_flag", "conflict_log",
            "new_skills", "obsolete_skills", "new_candidate_skills", "outdated_skills",
            "noise_skills", "extraction_conflicts", "conflict_types", "llm_position",
            "llm_position_type", "llm_education", "llm_experience"
        ]
        
        for col in OUTPUT_COLUMNS:
            if col not in df.columns:
                df[col] = ""
        
        result_df = df[OUTPUT_COLUMNS].copy()
        self.processing_stats["total_output"] = len(result_df)
        print(f"   输出列数: {len(result_df.columns)}")
        
        return result_df
    
    def _update_dictionaries_from_results(self, df: pd.DataFrame):
        """从抽取结果中提取新词并更新词典"""
        from dict_updater import DictUpdater
        
        print("\n" + "=" * 60)
        print("📝 自动更新词典")
        print("=" * 60)
        
        all_new_skills = set()
        all_new_positions = set()
        all_new_scenarios = set()
        all_new_responsibilities = set()
        
        for _, row in df.iterrows():
            # 获取新技能候选
            skills = str(row.get("new_candidate_skills", "")).split(",")
            for s in skills:
                if s.strip():
                    all_new_skills.add(s.strip())
        
        # 更新技能词典
        if all_new_skills:
            updater = DictUpdater()
            skill_items = [
                {
                    "standard_name": s,
                    "category": "新兴技术",
                    "layer": "ai",
                    "synonyms": [s]
                }
                for s in all_new_skills
            ]
            result = updater.add_skills(skill_items)
            self.processing_stats["dict_updated"] = result["added"]
            self.processing_stats["new_skills_found"] = len(all_new_skills)
            print(f"   ✅ 新增 {result['added']} 个技能到词典")
            print(f"   ⏭️ 跳过 {result['skipped']} 个已存在技能")
        else:
            print("   ℹ️ 没有发现新技能候选")
        
        return all_new_skills
    
    def _generate_deliverables(self, df: pd.DataFrame):
        """生成八个交付物"""
        from delivery import DeliveryManager
        
        print("\n" + "=" * 60)
        print("📦 生成八个交付物")
        print("=" * 60)
        
        # 提取新词
        new_skills = set()
        for _, row in df.iterrows():
            skills = str(row.get("new_candidate_skills", "")).split(",")
            for s in skills:
                if s.strip():
                    new_skills.add(s.strip())
        
        # 技能演化数据
        evolution_data = {}
        if "year" in df.columns:
            evolution_data["skill_evolution"] = {}
            for year in sorted(df["year"].unique()):
                year_df = df[df["year"] == year]
                skills = set()
                for _, row in year_df.iterrows():
                    skills.update([s.strip() for s in str(row.get("提取技能", "")).split(",") if s.strip()])
                evolution_data["skill_evolution"][str(year)] = {
                    "count": len(skills),
                    "skills": list(skills)
                }
        
        # 生成全部交付物
        dm = DeliveryManager()
        dm.deliver_all(df, evolution_data, [], list(new_skills))
        
        print(f"   ✅ 交付物目录: {dm.output_dir}")
        print(f"   📁 包含文件:")
        for name, path in dm.OUTPUT_FILES.items():
            print(f"      - {path}")
    
    def run_pipeline(self, input_path: str, output_path: str, years: Optional[List[int]] = None) -> pd.DataFrame:
        print("=" * 80)
        print("🎯 MultiAgent JD抽取流水线 - 多年份增强版（含词典更新+交付物）")
        print("=" * 80)
        
        df = self.preprocess_data(input_path, years)
        if len(df) == 0:
            print("❌ 无数据可处理")
            return pd.DataFrame()
        
        df = self.process_batch(df, output_path)
        
        if len(df) == 0:
            print("❌ 无数据可处理")
            return pd.DataFrame()
        
        result_df = self.postprocess_results(df)
        
        # 保存主结果
        if not getattr(self, '_interrupted', False):
            result_df.to_csv(output_path, index=False, encoding="utf-8-sig")
            print(f"\n📦 结果已保存: {output_path}")
            print(f"   最终记录数: {len(result_df)}")
        else:
            result_df.to_csv(output_path, index=False, encoding="utf-8-sig")
            print(f"\n📦 中断后结果已保存: {output_path}")
            print(f"   已处理记录数: {len(result_df)}")
        
        self._print_processing_stats()
        
        # ========== 新增：自动更新词典 + 生成交付物 ==========
        if len(result_df) > 0:
            self._update_dictionaries_from_results(result_df)
            self._generate_deliverables(result_df)
        # ======================================================
        
        return result_df
    
    def _print_processing_stats(self):
        print("\n" + "=" * 60)
        print("📊 处理统计报告")
        print("=" * 60)
        print(f"  输入记录数: {self.processing_stats['total_input']}")
        print(f"  输出记录数: {self.processing_stats['total_output']}")
        print(f"  删除无效行: {self.processing_stats['invalid_rows']}")
        print(f"  删除重复行: {self.processing_stats['duplicates_removed']}")
        print(f"  删除跨年份重复: {self.processing_stats['cross_year_duplicates']}")
        print(f"  过期数据(2020-2021): {self.processing_stats['expired_data_count']}")
        print(f"  LLM清洗成功: {self.processing_stats['llm_clean_success']}")
        print(f"  新增词典词条: {self.processing_stats['dict_updated']}")
        print(f"  发现新技能候选: {self.processing_stats['new_skills_found']}")
        print("=" * 60)


if __name__ == "__main__":
    pipeline = MultiAgentPipeline()
    
    # ✅ 修改：指向原始数据目录
    project_root = os.path.dirname(os.path.dirname(__file__))
    input_dir = os.path.join(project_root, "原始数据")
    output_file = os.path.join(project_root, "人工智能招聘大数据2020_2026_能力图谱_multiagent.csv")
    
    result_df = pipeline.run_pipeline(input_dir, output_file)
    
    print("\n" + "=" * 80)
    print("✅ 完整流水线执行完成！")
    print("=" * 80)
    print("\n📁 输出文件:")
    print(f"   主数据: {output_file}")
    print(f"   交付物: 交付物/ 目录")
    print(f"   词典: 已自动更新")
    print("=" * 80)