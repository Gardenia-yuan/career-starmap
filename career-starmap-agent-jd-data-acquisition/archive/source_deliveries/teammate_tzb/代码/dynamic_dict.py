import json
import os
import pandas as pd
from typing import Dict, List, Set, Tuple, Any
from collections import defaultdict
import time
import re

try:
    from spark_client import SparkLLMClient
    SPARKAI_AVAILABLE = True
except ImportError:
    SPARKAI_AVAILABLE = False

class DynamicDictMiner:
    GENERIC_WORDS = {
        "学习", "沟通", "团队", "协作", "能力", "经验", "技能",
        "良好", "优秀", "扎实", "精通", "熟练", "熟悉", "了解",
        "掌握", "开发", "设计", "实现", "维护", "优化", "分析",
        "项目", "工作", "负责", "参与", "独立", "主导", "协助",
        "完成", "解决", "处理", "提供", "支持", "保障", "推动",
        "改进", "提升", "创新", "研究", "探索", "持续", "快速",
        "高效", "主动", "积极", "认真", "细致", "严谨", "耐心",
        "责任心", "积极性", "主动性", "稳定性", "可靠性", "适应性",
        "抗压能力", "逻辑思维", "问题解决", "时间管理", "组织协调",
        "英语", "口语", "读写", "听说", "CET", "四级", "六级",
        "本科", "硕士", "博士", "学历", "专业", "毕业", "应届",
        "全日制", "统招", "本科及以上", "硕士及以上",
        "年", "月", "天", "小时", "以上", "以下", "左右",
        "优先", "加分", "bonus", "plus", "prefer", "advantage"
    }
    
    TECH_KEYWORDS = {
        "Java", "Python", "C++", "Go", "Rust", "JavaScript", "TypeScript",
        "SQL", "MySQL", "PostgreSQL", "MongoDB", "Redis", "Oracle",
        "Spark", "Flink", "Kafka", "Hadoop", "Elasticsearch",
        "Spring", "Django", "Flask", "Vue", "React", "Angular",
        "Docker", "Kubernetes", "AWS", "Azure", "GCP",
        "LLM", "GPT", "Transformer", "BERT", "NLP", "CV",
        "TensorFlow", "PyTorch", "MXNet", "PaddlePaddle",
        "RAG", "Agent", "Prompt", "Embedding", "Fine-tuning",
        "微服务", "分布式", "高并发", "缓存", "消息队列"
    }
    
    def __init__(self, dict_loader):
        self.dict_loader = dict_loader
        self.logger = self._get_logger()
        
        self.temp_new_positions = set()
        self.temp_new_skills = set()
        
    def _get_logger(self):
        def log(msg):
            timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
            print(f"[{timestamp}] [DynamicDictMiner] {msg}")
        return log
    
    def _parse_skill_list(self, skill_str: str) -> Set[str]:
        if not skill_str or str(skill_str).strip() == "" or str(skill_str).strip() == ":":
            return set()
        return set([s.strip() for s in str(skill_str).split(",") if s.strip()])
    
    def _parse_position_list(self, pos_str: str) -> Set[str]:
        if not pos_str or str(pos_str).strip() == "":
            return set()
        return set([s.strip() for s in str(pos_str).split(",") if s.strip()])
    
    def _is_meaningful_word(self, word: str) -> bool:
        if len(word) < 2:
            return False
        
        if word in self.GENERIC_WORDS:
            return False
        
        if word.lower() in [w.lower() for w in self.GENERIC_WORDS]:
            return False
        
        if word in self.dict_loader.GENERIC_BUSINESS_SKILLS:
            return False
        
        has_tech_character = any(c.isalpha() or c.isdigit() for c in word)
        if not has_tech_character:
            return False
        
        return True
    
    def _is_tech_skill(self, word: str) -> bool:
        word_lower = word.lower()
        
        for tech in self.TECH_KEYWORDS:
            if tech.lower() in word_lower:
                return True
        
        if any(c.isalpha() and c.isupper() for c in word):
            return True
        
        if any(char in word for char in ["+", "#", ".", "-", "_"]):
            return True
        
        return False
    
    def mine_new_candidates(self, df: pd.DataFrame, 
                           freq_threshold: int = 3,
                           recent_years: List[int] = None,
                           strict_mode: bool = True) -> Tuple[List[str], List[str]]:
        self.logger(f"开始挖掘动态新词与新兴岗位, 频次阈值: {freq_threshold}, 严格模式: {strict_mode}")
        
        if recent_years is None:
            recent_years = [2025, 2026]
        
        recent_df = df[df["year"].isin(recent_years)].copy()
        self.logger(f"   分析近两年数据: {len(recent_df)} 条")
        
        position_freq = defaultdict(int)
        skill_freq = defaultdict(int)
        
        for _, row in recent_df.iterrows():
            position = str(row.get("标准化岗位", "")).strip()
            if position and position not in self.dict_loader.POSITION_STANDARD:
                if not strict_mode or self._is_meaningful_word(position):
                    position_freq[position] += 1
            
            skills = self._parse_skill_list(row.get("提取技能", ""))
            for skill in skills:
                if skill and skill not in self.dict_loader.SKILL_MAP:
                    if strict_mode:
                        if self._is_meaningful_word(skill) and self._is_tech_skill(skill):
                            skill_freq[skill] += 1
                    else:
                        if self._is_meaningful_word(skill):
                            skill_freq[skill] += 1
        
        new_positions = [pos for pos, freq in position_freq.items() if freq >= freq_threshold]
        new_skills = [skill for skill, freq in skill_freq.items() if freq >= freq_threshold]
        
        new_positions.sort(key=lambda x: -position_freq[x])
        new_skills.sort(key=lambda x: -skill_freq[x])
        
        self.temp_new_positions = set(new_positions)
        self.temp_new_skills = set(new_skills)
        
        self.logger(f"   🎯 发现新兴岗位候选: {len(new_positions)} 个")
        if new_positions:
            self.logger(f"      Top 10: {new_positions[:10]}")
        
        self.logger(f"   🎯 发现新兴技能候选: {len(new_skills)} 个")
        if new_skills:
            self.logger(f"      Top 10: {new_skills[:10]}")
        
        return new_positions, new_skills
    
    def load_temp_to_memory(self):
        if self.temp_new_positions:
            for pos in self.temp_new_positions:
                if pos not in self.dict_loader.POSITION_STANDARD:
                    self.dict_loader.POSITION_STANDARD[pos] = [pos]
                    self.logger(f"   临时加载新兴岗位: {pos}")
        
        if self.temp_new_skills:
            for skill in self.temp_new_skills:
                if skill not in self.dict_loader.SKILL_MAP:
                    self.dict_loader.SKILL_MAP[skill] = {
                        "category": "新兴技术",
                        "layer": "ai",
                        "synonyms": [skill]
                    }
                    self.dict_loader.SKILL_SYNONYMS[skill] = [skill]
                    self.logger(f"   临时加载新兴技能: {skill}")
        
        self.logger(f"   ✅ 临时词典加载完成")
    
    def export_to_dict_files(self, position_file: str = None, 
                            skill_file: str = None) -> Dict[str, int]:
        result = {
            "new_positions_added": 0,
            "new_skills_added": 0
        }
        
        if position_file is None:
            position_file = os.path.join(os.path.dirname(__file__), "position_dict.json")
        if skill_file is None:
            skill_file = os.path.join(os.path.dirname(__file__), "skill_dict.json")
        
        if os.path.exists(position_file):
            with open(position_file, "r", encoding="utf-8") as f:
                position_data = json.load(f)
        else:
            position_data = {"standard_position": {}, "position_type": {}}
        
        new_pos_added = 0
        for pos in self.temp_new_positions:
            if pos not in position_data["standard_position"]:
                position_data["standard_position"][pos] = [pos]
                position_data["position_type"][pos] = "其他"
                new_pos_added += 1
        
        with open(position_file, "w", encoding="utf-8") as f:
            json.dump(position_data, f, ensure_ascii=False, indent=4)
        
        result["new_positions_added"] = new_pos_added
        self.logger(f"   ✅ 导出 {new_pos_added} 个新兴岗位到 {position_file}")
        
        if os.path.exists(skill_file):
            with open(skill_file, "r", encoding="utf-8") as f:
                skill_data = json.load(f)
        else:
            skill_data = {"skill_map": {}, "skill_synonyms": {}}
        
        new_skill_added = 0
        for skill in self.temp_new_skills:
            if skill not in skill_data["skill_map"]:
                skill_data["skill_map"][skill] = {
                    "category": "新兴技术",
                    "layer": "ai"
                }
                skill_data["skill_synonyms"][skill] = [skill]
                new_skill_added += 1
        
        with open(skill_file, "w", encoding="utf-8") as f:
            json.dump(skill_data, f, ensure_ascii=False, indent=4)
        
        result["new_skills_added"] = new_skill_added
        self.logger(f"   ✅ 导出 {new_skill_added} 个新兴技能到 {skill_file}")
        
        return result
    
    def export_for_human_review(self, output_path: str = None) -> str:
        if output_path is None:
            output_path = os.path.join(os.path.dirname(__file__), "new_candidates_for_review.csv")
        
        review_data = []
        
        for pos in self.temp_new_positions:
            review_data.append({
                "类型": "岗位",
                "候选词": pos,
                "建议分类": "其他",
                "是否采纳": "",
                "备注": ""
            })
        
        for skill in self.temp_new_skills:
            review_data.append({
                "类型": "技能",
                "候选词": skill,
                "建议分类": "新兴技术",
                "是否采纳": "",
                "备注": ""
            })
        
        review_df = pd.DataFrame(review_data)
        review_df.to_csv(output_path, index=False, encoding="utf-8-sig")
        
        self.logger(f"   ✅ 人工审核文件已导出: {output_path}, 共 {len(review_data)} 条")
        return output_path
    
    def get_yearly_trend(self, df: pd.DataFrame) -> Dict[str, Any]:
        trend = {
            "position_trend": {},
            "skill_trend": {},
            "yearly_stats": {}
        }
        
        years = sorted(df["year"].unique())
        
        for year in years:
            year_df = df[df["year"] == year]
            
            unique_positions = set()
            unique_skills = set()
            
            for _, row in year_df.iterrows():
                pos = str(row.get("标准化岗位", "")).strip()
                if pos:
                    unique_positions.add(pos)
                
                skills = self._parse_skill_list(row.get("提取技能", ""))
                unique_skills.update(skills)
            
            trend["position_trend"][year] = {
                "count": len(unique_positions),
                "sample_positions": list(unique_positions)[:20]
            }
            
            trend["skill_trend"][year] = {
                "count": len(unique_skills),
                "sample_skills": list(unique_skills)[:30]
            }
            
            trend["yearly_stats"][year] = {
                "records": len(year_df),
                "unique_positions": len(unique_positions),
                "unique_skills": len(unique_skills),
                "avg_skills_per_record": len(unique_skills) / max(len(year_df), 1)
            }
        
        return trend
    
    def get_mining_report(self, df: pd.DataFrame) -> Dict[str, Any]:
        report = {
            "total_records": len(df),
            "year_distribution": {},
            "new_positions": list(self.temp_new_positions),
            "new_skills": list(self.temp_new_skills),
            "statistics": {},
            "yearly_trend": self.get_yearly_trend(df)
        }
        
        year_counts = df["year"].value_counts().sort_index()
        report["year_distribution"] = dict(year_counts)
        
        for year in range(2020, 2027):
            year_df = df[df["year"] == year]
            if len(year_df) > 0:
                unique_positions = year_df["标准化岗位"].nunique()
                unique_skills = set()
                for _, row in year_df.iterrows():
                    unique_skills.update(self._parse_skill_list(row.get("提取技能", "")))
                
                report["statistics"][year] = {
                    "records": len(year_df),
                    "unique_positions": unique_positions,
                    "unique_skills": len(unique_skills)
                }
        
        return report
    
    def print_mining_report(self, df: pd.DataFrame):
        report = self.get_mining_report(df)
        
        print("\n" + "=" * 80)
        print("💡 动态新词与新兴岗位挖掘报告")
        print("=" * 80)
        
        print(f"\n📊 总体统计")
        print(f"   总记录数: {report['total_records']}")
        
        print(f"\n📅 年份分布")
        for year in sorted(report["year_distribution"].keys()):
            print(f"   {year}年: {report['year_distribution'][year]} 条")
        
        print(f"\n🎯 新兴岗位发现: {len(report['new_positions'])} 个")
        if report["new_positions"]:
            print("   候选岗位列表:")
            for i, pos in enumerate(report["new_positions"][:10], 1):
                print(f"      {i}. {pos}")
            if len(report["new_positions"]) > 10:
                print(f"      ... 还有 {len(report['new_positions']) - 10} 个")
        
        print(f"\n🎯 新兴技能发现: {len(report['new_skills'])} 个")
        if report["new_skills"]:
            print("   候选技能列表:")
            for i, skill in enumerate(report["new_skills"][:10], 1):
                print(f"      {i}. {skill}")
            if len(report["new_skills"]) > 10:
                print(f"      ... 还有 {len(report['new_skills']) - 10} 个")
        
        print(f"\n📈 各年份岗位技能统计")
        for year in sorted(report["statistics"].keys()):
            stats = report["statistics"][year]
            print(f"   {year}年: {stats['records']}条记录, {stats['unique_positions']}个岗位, {stats['unique_skills']}个技能")
        
        print(f"\n📈 逐年趋势分析")
        trend = report["yearly_trend"]
        for year in sorted(trend["yearly_stats"].keys()):
            stats = trend["yearly_stats"][year]
            print(f"   {year}年: 记录={stats['records']}, 岗位数={stats['unique_positions']}, 技能数={stats['unique_skills']}, 平均技能数={stats['avg_skills_per_record']:.2f}")
        
        print("\n" + "-" * 80)

if __name__ == "__main__":
    from dict_loader import DictLoader
    
    loader = DictLoader()
    miner = DynamicDictMiner(loader)
    
    test_df = pd.DataFrame({
        "year": [2026, 2026, 2026, 2025, 2025, 2024],
        "标准化岗位": ["大模型工程师", "大模型工程师", "大模型工程师", 
                      "AI安全工程师", "AI安全工程师", "传统岗位"],
        "提取技能": ["LLM,Prompt Engineering,RAG", 
                    "LLM,Prompt Engineering", 
                    "LLM,RAG",
                    "AI Security,LLM",
                    "AI Security",
                    "Java,MySQL"]
    })
    
    new_positions, new_skills = miner.mine_new_candidates(test_df, freq_threshold=2)
    miner.print_mining_report(test_df)
    
    export_result = miner.export_to_dict_files()
    print(f"\n📦 导出结果: {export_result}")
    
    review_file = miner.export_for_human_review()
    print(f"\n📝 人工审核文件: {review_file}")


class LLMDictBuilder:
    """
    使用LLM自动构建和扩展词典
    
    功能：
    1. 从JD文本中提取新的技术技能和岗位名称
    2. 对提取出的技能进行智能分类
    3. 发现技能的同义词和别名
    4. 自动更新词典文件
    """
    
    SKILL_CATEGORIES = ["编程语言", "开发框架", "数据库", "大数据", "云原生", 
                        "AI算法", "前端技术", "运维工具", "测试工具", "硬件开发", "其他"]
    
    SKILL_LAYERS = {"编程语言": "language", "开发框架": "framework", 
                    "数据库": "database", "大数据": "bigdata", "云原生": "cloud",
                    "AI算法": "ai", "前端技术": "frontend", "运维工具": "devops",
                    "测试工具": "tools", "硬件开发": "tools", "其他": "tools"}
    
    POSITION_TYPES = ["研发", "算法", "产品", "测试", "运维", "架构", 
                      "数据", "销售", "设计", "管理", "其他"]
    
    def __init__(self, dict_loader, llm_client=None):
        self.dict_loader = dict_loader
        self.llm_client = llm_client or SparkLLMClient() if SPARKAI_AVAILABLE else None
        self.logger = self._get_logger()
        self._ensure_llm_available()
        
        self.extracted_skills = set()
        self.extracted_positions = set()
        self.skill_classifications = {}
        self.skill_synonyms = {}
    
    def _get_logger(self):
        def log(msg):
            timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
            print(f"[{timestamp}] [LLMDictBuilder] {msg}")
        return log
    
    def _ensure_llm_available(self):
        if self.llm_client is None:
            self.logger("⚠️ LLM客户端未初始化，功能受限")
            return False
        if hasattr(self.llm_client, 'initialized') and not self.llm_client.initialized:
            self.logger("⚠️ LLM客户端未正确初始化，请检查API密钥")
            return False
        return True
    
    def _parse_json_response(self, response: str) -> Dict:
        try:
            json_match = re.search(r'\{[\s\S]*\}', response)
            if json_match:
                json_str = json_match.group()
                return json.loads(json_str)
            return json.loads(response)
        except Exception:
            self.logger(f"⚠️ JSON解析失败: {response[:100]}")
            return {}
    
    def extract_terms_from_jd(self, jd_text: str) -> Dict[str, List[str]]:
        """
        使用LLM从JD文本中提取技能和岗位
        
        Args:
            jd_text: 职位描述文本
        
        Returns:
            包含skills和positions的字典
        """
        if not self._ensure_llm_available():
            return {"skills": [], "positions": []}
        
        if not jd_text or str(jd_text).strip() == "":
            return {"skills": [], "positions": []}
        
        prompt = """
你是一个技术招聘信息分析专家。请严格按照以下规则分析JD文本：

【技能提取规则】
1. 只提取具体的技术技能名称（如Python、Java、MySQL、Spring Boot等）
2. 不提取通用能力（如沟通能力、团队协作、学习能力等）
3. 不提取形容词或程度词（如精通、熟练、掌握等）
4. 不提取工作经验要求（如3年经验）

【岗位名称提取规则】
1. 只提取标准的岗位名称（如算法工程师、后端开发工程师、产品经理等）
2. 不提取职责描述（如负责项目开发、参与需求分析等）
3. 不提取能力要求（如分析能力、逻辑思维等）
4. 不提取公司名称、行业名称、业务名称
5. 岗位名称必须是一个完整的职业称谓，通常以"工程师"、"经理"、"设计师"、"分析师"、"架构师"、"专员"、"专家"等结尾

【输出格式】
请返回JSON格式：
{
    "skills": ["技能1", "技能2", "..."],
    "positions": ["岗位1", "岗位2", "..."]
}

注意：如果没有找到符合条件的技能或岗位，请返回空数组。不要强行编造。
"""
        
        try:
            response = self.llm_client.generate(prompt, str(jd_text), max_tokens=1024, temperature=0.5)
            result = self._parse_json_response(response)
            
            skills = [s.strip() for s in result.get("skills", []) if s.strip()]
            positions = [p.strip() for p in result.get("positions", []) if p.strip()]
            
            self.extracted_skills.update(skills)
            self.extracted_positions.update(positions)
            
            self.logger(f"   从JD提取: {len(skills)}个技能, {len(positions)}个岗位")
            
            return {"skills": skills, "positions": positions}
        except Exception as e:
            self.logger(f"❌ 提取失败: {str(e)[:50]}")
            return {"skills": [], "positions": []}
    
    def extract_terms_batch(self, df: pd.DataFrame, max_records: int = 100) -> Dict[str, List[str]]:
        """
        批量从DataFrame中提取技能和岗位
        
        Args:
            df: 包含职位描述的数据表
            max_records: 最大处理记录数（避免LLM调用过多）
        
        Returns:
            汇总的skills和positions列表
        """
        if not self._ensure_llm_available():
            return {"skills": [], "positions": []}
        
        self.logger(f"开始批量提取，最多处理 {max_records} 条记录")
        
        all_skills = set()
        all_positions = set()
        
        jd_col = "职位描述" if "职位描述" in df.columns else "清洗后职位描述"
        
        count = 0
        for _, row in df.iterrows():
            if count >= max_records:
                break
            
            jd_text = str(row.get(jd_col, ""))
            if jd_text.strip():
                result = self.extract_terms_from_jd(jd_text)
                all_skills.update(result["skills"])
                all_positions.update(result["positions"])
                count += 1
                
                if count % 10 == 0:
                    self.logger(f"   已处理 {count} 条，累计技能: {len(all_skills)}，岗位: {len(all_positions)}")
        
        self.extracted_skills = all_skills
        self.extracted_positions = all_positions
        
        self.logger(f"✅ 批量提取完成，共 {count} 条记录")
        self.logger(f"   提取技能: {len(all_skills)} 个")
        self.logger(f"   提取岗位: {len(all_positions)} 个")
        
        return {"skills": list(all_skills), "positions": list(all_positions)}
    
    def classify_skills(self, skills: List[str]) -> Dict[str, Dict]:
        """
        使用LLM对技能进行智能分类
        
        Args:
            skills: 待分类的技能列表
        
        Returns:
            技能分类结果字典
        """
        if not self._ensure_llm_available():
            return {}
        
        self.logger(f"开始对 {len(skills)} 个技能进行分类")
        
        classifications = {}
        batch_size = 10
        
        for i in range(0, len(skills), batch_size):
            batch = skills[i:i+batch_size]
            
            prompt = f"""
你是一个技术分类专家。请对以下技能进行分类。

可选分类：{', '.join(self.SKILL_CATEGORIES)}

请返回JSON格式：
{{
    "技能名称": {{"category": "分类", "layer": "技术分层", "description": "技能描述"}}
}}

待分类技能：
{json.dumps(batch, ensure_ascii=False)}
"""
            
            try:
                response = self.llm_client.generate(prompt, "", max_tokens=2048, temperature=0.3)
                result = self._parse_json_response(response)
                
                for skill, info in result.items():
                    category = info.get("category", "其他")
                    layer = info.get("layer", self.SKILL_LAYERS.get(category, "tools"))
                    
                    classifications[skill] = {
                        "category": category,
                        "layer": layer,
                        "description": info.get("description", "")
                    }
                    self.skill_classifications[skill] = classifications[skill]
                
                self.logger(f"   已分类 {min(i+batch_size, len(skills))}/{len(skills)} 个技能")
            except Exception as e:
                self.logger(f"❌ 分类失败: {str(e)[:50]}")
        
        self.logger(f"✅ 技能分类完成")
        return classifications
    
    def discover_synonyms(self, skills: List[str]) -> Dict[str, List[str]]:
        """
        使用LLM发现技能的同义词和别名
        
        Args:
            skills: 待发现同义词的技能列表
        
        Returns:
            同义词字典
        """
        if not self._ensure_llm_available():
            return {}
        
        self.logger(f"开始发现 {len(skills)} 个技能的同义词")
        
        synonyms_dict = {}
        batch_size = 10
        
        for i in range(0, len(skills), batch_size):
            batch = skills[i:i+batch_size]
            
            prompt = f"""
你是一个技术术语专家。请列出以下技术技能的常见同义词和别名。

请返回JSON格式：
{{
    "技能名称": ["同义词1", "同义词2", "..."]
}}

待分析技能：
{json.dumps(batch, ensure_ascii=False)}
"""
            
            try:
                response = self.llm_client.generate(prompt, "", max_tokens=1024, temperature=0.3)
                result = self._parse_json_response(response)
                
                for skill, synonyms in result.items():
                    if isinstance(synonyms, list):
                        valid_synonyms = [s.strip() for s in synonyms if s.strip() and s.strip() != skill]
                        synonyms_dict[skill] = valid_synonyms
                        self.skill_synonyms[skill] = valid_synonyms
                
                self.logger(f"   已发现 {min(i+batch_size, len(skills))}/{len(skills)} 个技能的同义词")
            except Exception as e:
                self.logger(f"❌ 同义词发现失败: {str(e)[:50]}")
        
        self.logger(f"✅ 同义词发现完成")
        return synonyms_dict
    
    def update_dictionary(self, new_skills: Dict = None, new_positions: List[str] = None):
        """
        更新词典文件
        
        Args:
            new_skills: 新技能字典，格式: {技能名: {"category": "", "layer": ""}}
            new_positions: 新岗位列表
        """
        project_root = os.path.dirname(os.path.dirname(__file__))
        
        skill_dict_path = os.path.join(project_root, "词典", "skill_dict.json")
        position_dict_path = os.path.join(project_root, "词典", "position_dict.json")
        
        if new_skills:
            if os.path.exists(skill_dict_path):
                with open(skill_dict_path, 'r', encoding='utf-8') as f:
                    skill_data = json.load(f)
            else:
                skill_data = {"skills": {}, "skill_synonyms": {}, "skill_categories": self.SKILL_CATEGORIES}
            
            added_skills = 0
            for skill, info in new_skills.items():
                if skill not in skill_data["skills"]:
                    skill_data["skills"][skill] = {
                        "category": info.get("category", "其他"),
                        "layer": info.get("layer", "tools")
                    }
                    if skill not in skill_data["skill_synonyms"]:
                        skill_data["skill_synonyms"][skill] = self.skill_synonyms.get(skill, [])
                    added_skills += 1
            
            with open(skill_dict_path, 'w', encoding='utf-8') as f:
                json.dump(skill_data, f, ensure_ascii=False, indent=4)
            
            self.logger(f"✅ 更新技能词典: {added_skills} 个新技能")
        
        if new_positions:
            if os.path.exists(position_dict_path):
                with open(position_dict_path, 'r', encoding='utf-8') as f:
                    position_data = json.load(f)
            else:
                position_data = {"position_standard": {}, "position_type_map": {}, "position_types": self.POSITION_TYPES}
            
            added_positions = 0
            for pos in new_positions:
                if pos not in position_data["position_standard"]:
                    position_data["position_standard"][pos] = [pos]
                    added_positions += 1
            
            with open(position_dict_path, 'w', encoding='utf-8') as f:
                json.dump(position_data, f, ensure_ascii=False, indent=4)
            
            self.logger(f"✅ 更新岗位词典: {added_positions} 个新岗位")
    
    def build_dict_from_data(self, df: pd.DataFrame, max_records: int = 100, 
                            auto_update: bool = True) -> Dict[str, Any]:
        """
        从数据中完整构建词典
        
        Args:
            df: 数据源
            max_records: 最大处理记录数
            auto_update: 是否自动更新词典文件
        
        Returns:
            构建结果汇总
        """
        self.logger("=" * 80)
        self.logger("🚀 LLM词典构建开始")
        self.logger("=" * 80)
        
        if not self._ensure_llm_available():
            self.logger("❌ LLM不可用，无法构建词典")
            return {"success": False, "error": "LLM不可用"}
        
        result = {
            "success": True,
            "extracted_skills": [],
            "extracted_positions": [],
            "new_skills": [],
            "new_positions": [],
            "classifications": {},
            "synonyms": {}
        }
        
        self.logger("\n📥 步骤1: 从JD文本中提取术语")
        extracted = self.extract_terms_batch(df, max_records)
        result["extracted_skills"] = extracted["skills"]
        result["extracted_positions"] = extracted["positions"]
        
        self.logger("\n🔍 步骤2: 筛选词典中不存在的新词")
        new_skills = [s for s in extracted["skills"] if s not in self.dict_loader.SKILL_MAP]
        new_positions = [p for p in extracted["positions"] if p not in self.dict_loader.POSITION_STANDARD]
        result["new_skills"] = new_skills
        result["new_positions"] = new_positions
        
        self.logger(f"   发现新技能: {len(new_skills)} 个")
        self.logger(f"   发现新岗位: {len(new_positions)} 个")
        
        classifications = {}
        if new_skills:
            self.logger("\n📊 步骤3: 对新技能进行智能分类")
            classifications = self.classify_skills(new_skills)
            result["classifications"] = classifications
            
            self.logger("\n🔗 步骤4: 发现技能同义词")
            synonyms = self.discover_synonyms(new_skills)
            result["synonyms"] = synonyms
        
        if auto_update and (new_skills or new_positions):
            self.logger("\n💾 步骤5: 更新词典文件")
            skills_to_add = {skill: info for skill, info in classifications.items()} if classifications else {}
            self.update_dictionary(skills_to_add, new_positions)
        
        self.logger("\n" + "=" * 80)
        self.logger("✅ LLM词典构建完成")
        self.logger("=" * 80)
        
        return result
    
    def print_build_report(self, result: Dict):
        """打印构建报告"""
        if not result.get("success"):
            print("\n❌ 构建失败:", result.get("error"))
            return
        
        print("\n" + "=" * 80)
        print("📋 LLM词典构建报告")
        print("=" * 80)
        
        print(f"\n📥 提取结果")
        print(f"   提取技能总数: {len(result['extracted_skills'])}")
        print(f"   提取岗位总数: {len(result['extracted_positions'])}")
        
        print(f"\n🎯 新词发现")
        print(f"   新技能: {len(result['new_skills'])} 个")
        if result['new_skills']:
            print(f"   列表: {result['new_skills'][:10]}")
        
        print(f"   新岗位: {len(result['new_positions'])} 个")
        if result['new_positions']:
            print(f"   列表: {result['new_positions'][:10]}")
        
        if result['classifications']:
            print(f"\n📊 技能分类")
            category_counts = defaultdict(int)
            for skill, info in result['classifications'].items():
                category_counts[info['category']] += 1
            
            for category, count in category_counts.items():
                print(f"   {category}: {count} 个")
        
        if result['synonyms']:
            print(f"\n🔗 同义词发现")
            for skill, synonyms in list(result['synonyms'].items())[:5]:
                print(f"   {skill}: {synonyms}")


if __name__ == "__main__" and "__main__" not in __file__:
    from dict_loader import DictLoader
    
    loader = DictLoader()
    builder = LLMDictBuilder(loader)
    
    test_df = pd.DataFrame({
        "职位描述": [
            "负责LLM应用开发，熟练掌握Python、LangChain、RAG技术",
            "要求精通Java、Spring Boot、MySQL，有微服务架构经验",
            "熟悉Vue、React、TypeScript，有前端工程化经验"
        ]
    })
    
    result = builder.build_dict_from_data(test_df, max_records=3)
    builder.print_build_report(result)