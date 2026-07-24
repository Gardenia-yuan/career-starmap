import os
import argparse
import json
import pandas as pd
from dict_loader import DictLoader

def read_csv_auto_encoding(file_path: str) -> pd.DataFrame:
    encodings = ['utf-8-sig', 'gbk', 'gb2312', 'utf-8']
    for enc in encodings:
        try:
            return pd.read_csv(file_path, encoding=enc)
        except (UnicodeDecodeError, Exception):
            continue
    raise ValueError(f"无法识别文件编码: {file_path}")
from agent_core import CentralAgent, JDCleanerAgent, BasicInfoExtractorAgent, SkillExtractorAgent, ValidatorAgent
from pipeline import MultiAgentPipeline
from evaluator import JDEvaluator, CrossSourceValidator
from dynamic_dict import DynamicDictMiner
from delivery import DeliveryManager, create_delivery_package

try:
    from spark_client import SparkLLMClient, is_sparkai_available
    SPARKAI_AVAILABLE = is_sparkai_available()
except ImportError:
    class SparkLLMClient:
        def __init__(self, *args, **kwargs):
            self.initialized = False
        def generate(self, *args, **kwargs):
            return ""
    SPARKAI_AVAILABLE = False

if not SPARKAI_AVAILABLE:
    print("⚠️ sparkai库未安装，星火大模型功能不可用")
    print("   安装命令: pip install sparkai")

class JDMultiAgentSystem:
    def __init__(self, use_llm: bool = False, llm_client=None):
        self.dict_loader = DictLoader()
        self.pipeline = MultiAgentPipeline(self.dict_loader)
        self.evaluator = JDEvaluator()
        self.cross_validator = CrossSourceValidator()
        self.miner = DynamicDictMiner(self.dict_loader)
        self.use_llm = use_llm
        self.llm_client = llm_client or SparkLLMClient()
        
        self._init_agents()
    
    def _init_agents(self):
        self.central_agent = CentralAgent(self.dict_loader)
        self.central_agent.register_agent("jd_cleaner", JDCleanerAgent(self.dict_loader))
        self.central_agent.register_agent("basic_extractor", BasicInfoExtractorAgent(self.dict_loader))
        self.central_agent.register_agent("skill_extractor", SkillExtractorAgent(self.dict_loader))
        self.central_agent.register_agent("validator", ValidatorAgent(self.dict_loader))
    
    def run_extraction(self, input_path: str, output_path: str, 
                       years: list = None) -> pd.DataFrame:
        print("\n" + "=" * 80)
        print("🚀 JD智能抽取系统 - 多智能体模式")
        print("=" * 80)
        
        if years:
            print(f"   指定年份: {years}")
        
        result_df = self.pipeline.run_pipeline(input_path, output_path, years)
        
        if len(result_df) > 0:
            print("\n📋 抽取结果概览")
            print(f"   处理记录数: {len(result_df)}")
            print(f"   岗位类型分布:")
            type_dist = result_df["position_type"].value_counts()
            for pos_type, count in type_dist.items():
                print(f"      {pos_type}: {count}")
            
            year_dist = result_df["year"].value_counts().sort_index()
            print(f"\n   年份分布:")
            for year, count in year_dist.items():
                print(f"      {year}年: {count} 条")
        
        return result_df
    
    def run_mining(self, input_path: str, output_path: str = None,
                   export_to_files: bool = False):
        print("\n" + "=" * 80)
        print("💡 JD智能抽取系统 - 动态新词挖掘模式")
        print("=" * 80)
        
        if os.path.exists(input_path):
            df = read_csv_auto_encoding(input_path)
        else:
            print(f"❌ 输入文件不存在: {input_path}")
            return {}
        
        print(f"   加载数据: {len(df)} 条记录")
        
        new_positions, new_skills = self.miner.mine_new_candidates(df)
        
        self.miner.print_mining_report(df)
        
        mining_report = self.miner.get_mining_report(df)
        
        if export_to_files:
            export_result = self.miner.export_to_dict_files()
            print(f"\n📦 导出结果: {export_result}")
        
        if output_path:
            with open(output_path, 'w', encoding='utf-8') as f:
                import json
                json.dump(mining_report, f, ensure_ascii=False, indent=4)
            print(f"\n📄 挖掘报告已保存: {output_path}")
        
        return {
            "new_positions": new_positions,
            "new_skills": new_skills,
            "mining_report": mining_report
        }
    
    def run_evaluation(self, test_set_path: str, output_report: str = None,
                       output_diff: str = None) -> dict:
        print("\n" + "=" * 80)
        print("📊 JD智能抽取系统 - 评测模式")
        print("=" * 80)
        
        if not os.path.exists(test_set_path):
            print(f"❌ 测试集文件不存在: {test_set_path}")
            return {}
        
        df = read_csv_auto_encoding(test_set_path)
        if "year" not in df.columns:
            df["year"] = 2026
        print(f"   加载测试集: {len(df)} 条记录")
        
        results = self.evaluator.evaluate_batch(df)
        year_scores = self.evaluator.evaluate_by_year(df)
        llm_vs_rule = self.evaluator.evaluate_llm_vs_rule(df)
        cleaning_stats = self.evaluator.evaluate_cleaning_dimensions(df)
        
        self.evaluator.print_report(results, year_scores, llm_vs_rule, cleaning_stats)
        self.evaluator.print_confusion_matrix(df)
        
        if output_report:
            self.evaluator.save_report(results, output_report, year_scores, llm_vs_rule, cleaning_stats)
        
        if output_diff:
            self.evaluator.export_diff_samples(df, output_diff)
        
        cross_results = self.cross_validator.validate_cross_source_consistency(df)
        self.cross_validator.print_cross_source_report(cross_results)
        
        return {
            "evaluation_results": results,
            "year_scores": year_scores,
            "llm_vs_rule": llm_vs_rule,
            "cleaning_stats": cleaning_stats,
            "cross_source_results": cross_results
        }
    
    def run_single(self, jd_text: str, post_name: str = "", year: int = 2026) -> dict:
        print("\n" + "=" * 80)
        print("🎯 JD智能抽取系统 - 单条模式")
        print("=" * 80)
        
        record = {
            "招聘岗位": post_name,
            "职位描述": jd_text,
            "工作城市": "未知",
            "最低月薪": 0,
            "最高月薪": 0,
            "year": year
        }
        
        result = self.central_agent.execute(record)
        
        print("\n📋 抽取结果:")
        print(f"   年份: {year}")
        print(f"   原始岗位: {result.get('招聘岗位', '')}")
        print(f"   标准化岗位: {result.get('标准化岗位', '')}")
        print(f"   岗位类型: {result.get('position_type', '')}")
        print(f"   学历要求: {result.get('学历要求', '')}")
        print(f"   经验要求: {result.get('要求经验', '')}")
        print(f"   提取技能: {result.get('提取技能', '')}")
        print(f"   技能级别: {result.get('技能级别', '')}")
        print(f"   技能分类: {result.get('技能分类', '')}")
        print(f"   技术分层: {result.get('技术分层', '')}")
        print(f"   数据质量: {result.get('data_quality', '')}")
        print(f"   matching_support: {result.get('matching_support', '')}")
        print(f"   时序权重: {result.get('time_weight', '')}")
        print(f"   清洗方式: {result.get('llm_clean_flag', '')}")
        
        return result
    
    def run_full_pipeline(self, input_path: str, output_path: str,
                          years: list = None, run_mining: bool = False,
                          export_new_words: bool = False,
                          run_delivery: bool = False):
        print("\n" + "=" * 80)
        print("🎯 JD智能抽取系统 - 全流程模式")
        print("=" * 80)
        print("   包含: 数据读取 -> 清洗 -> 抽取 -> 校验 -> 融合 -> 新词挖掘 -> 交付")
        print("=" * 80)
        
        result_df = self.run_extraction(input_path, output_path, years)
        
        mining_result = None
        new_positions = []
        new_skills = []
        
        if len(result_df) > 0 and run_mining:
            mining_result = self.run_mining(output_path, 
                                            export_to_files=export_new_words)
            new_positions = mining_result.get("new_positions", [])
            new_skills = mining_result.get("new_skills", [])
        
        if len(result_df) > 0 and run_delivery:
            self.run_delivery(result_df, new_positions, new_skills)
        
        return {
            "result_df": result_df,
            "mining_result": mining_result,
            "new_positions": new_positions,
            "new_skills": new_skills
        }
    
    def run_delivery(self, df: pd.DataFrame = None, 
                     new_positions: list = None, 
                     new_skills: list = None,
                     output_path: str = None):
        print("\n" + "=" * 80)
        print("📦 JD智能抽取系统 - 交付模式")
        print("=" * 80)
        
        if df is None:
            project_root = os.path.dirname(os.path.dirname(__file__))
            default_path = os.path.join(project_root, "人工智能招聘大数据2020_2026_能力图谱_multiagent.csv")
            if os.path.exists(default_path):
                df = read_csv_auto_encoding(default_path)
            else:
                print(f"❌ 默认输出文件不存在: {default_path}")
                return
        
        evolution_data = {}
        if "conflict_log" in df.columns and not df["conflict_log"].isna().all():
            try:
                evolution_data = json.loads(df["conflict_log"].iloc[0])
            except:
                pass
        
        dm = DeliveryManager(output_path)
        dm.deliver_all(df, evolution_data, new_positions or [], new_skills or [])
    
    def run_comparison(self, input_path: str, baseline_path: str):
        print("\n" + "=" * 80)
        print("🔄 JD智能抽取系统 - 对比模式")
        print("=" * 80)
        
        if not os.path.exists(input_path):
            print(f"❌ 输入文件不存在: {input_path}")
            return
        
        if not os.path.exists(baseline_path):
            print(f"❌ 基准文件不存在: {baseline_path}")
            return
        
        df_multiagent = read_csv_auto_encoding(input_path)
        df_baseline = read_csv_auto_encoding(baseline_path)
        
        merged = df_multiagent.merge(df_baseline, on=["企业名称", "招聘岗位"], how="inner", suffixes=("_multiagent", "_baseline"))
        
        print(f"\n📊 对比统计")
        print(f"   匹配记录数: {len(merged)}")
        
        skill_diff = []
        for _, row in merged.iterrows():
            skills_multi = set([s.strip() for s in str(row.get("提取技能_multiagent", "")).split(",") if s.strip()])
            skills_base = set([s.strip() for s in str(row.get("提取技能_baseline", "")).split(",") if s.strip()])
            
            diff_count = len(skills_multi.symmetric_difference(skills_base))
            skill_diff.append({
                "企业名称": row["企业名称"],
                "招聘岗位": row["招聘岗位"],
                "multiagent_count": len(skills_multi),
                "baseline_count": len(skills_base),
                "diff_count": diff_count,
                "only_multiagent": sorted(list(skills_multi - skills_base)),
                "only_baseline": sorted(list(skills_base - skills_multi))
            })
        
        diff_df = pd.DataFrame(skill_diff)
        avg_diff = diff_df["diff_count"].mean()
        max_diff = diff_df["diff_count"].max()
        
        print(f"   平均技能差异数: {avg_diff:.2f}")
        print(f"   最大技能差异数: {max_diff}")
        
        large_diff = diff_df[diff_df["diff_count"] > 5]
        print(f"   差异数>5的记录数: {len(large_diff)}")
        
        if len(large_diff) > 0:
            print(f"\n⚠️ 差异较大的记录 (前3个):")
            for _, row in large_diff.head(3).iterrows():
                print(f"\n   企业: {row['企业名称']}")
                print(f"   岗位: {row['招聘岗位']}")
                print(f"   多智能体技能数: {row['multiagent_count']}")
                print(f"   基准技能数: {row['baseline_count']}")
                print(f"   仅多智能体: {row['only_multiagent']}")
                print(f"   仅基准: {row['only_baseline']}")

def main():
    parser = argparse.ArgumentParser(description="JD智能抽取系统 - 多智能体数据清洗与抽取（多年份增强版）")
    parser.add_argument("--mode", "-m", choices=["extract", "evaluate", "single", "compare", "mine", "full", "delivery", "build_dict"], 
                        default="extract", help="运行模式")
    parser.add_argument("--input", "-i", type=str, help="输入文件/目录路径")
    parser.add_argument("--output", "-o", type=str, help="输出文件路径")
    parser.add_argument("--test-set", "-t", type=str, help="测试集文件路径")
    parser.add_argument("--baseline", "-b", type=str, help="基准文件路径（对比模式）")
    parser.add_argument("--years", "-y", type=str, help="指定年份，逗号分隔，如: 2025,2026")
    parser.add_argument("--use-llm", action="store_true", default=True, help="启用LLM增强抽取")
    parser.add_argument("--export-new-words", action="store_true", help="导出新词到词典文件")
    parser.add_argument("--export-diff", action="store_true", help="导出差异样本")
    parser.add_argument("--run-delivery", action="store_true", help="全流程模式中启用交付")
    parser.add_argument("--run-mining", action="store_true", help="全流程模式中启用新词挖掘")
    parser.add_argument("--max-records", type=int, default=100, help="LLM词典构建时最大处理记录数")
    
    args = parser.parse_args()
    
    years = None
    if args.years:
        years = [int(y.strip()) for y in args.years.split(",") if y.strip()]
        print(f"指定年份: {years}")
    
    project_root = os.path.dirname(os.path.dirname(__file__))
    system = JDMultiAgentSystem(use_llm=args.use_llm)
    
    if args.mode == "extract":
        input_path = args.input or os.path.join(project_root, "原始数据")
        output_file = args.output or os.path.join(project_root, "人工智能招聘大数据2020_2026_能力图谱_multiagent.csv")
        system.run_extraction(input_path, output_file, years)
    
    elif args.mode == "evaluate":
        test_file = args.test_set or os.path.join(project_root, "人工标注测试集.csv")
        report_file = args.output or os.path.join(project_root, "测评报告与差异明细", "evaluation_report.json")
        diff_file = os.path.join(project_root, "测评报告与差异明细", "diff_samples.json") if args.export_diff else None
        system.run_evaluation(test_file, report_file, diff_file)
    
    elif args.mode == "single":
        jd_example = """
        岗位职责：
        1. 负责核心业务系统的架构设计与开发
        2. 精通Java/Python，熟悉Spring Cloud、Dubbo、MySQL、Redis等技术
        3. 具备微服务架构设计经验
        
        任职要求：
        1. 本科及以上学历，计算机相关专业
        2. 5年以上开发经验
        3. 精通Java，熟悉Python
        """
        system.run_single(jd_example, "Java开发工程师", year=2026)
    
    elif args.mode == "compare":
        input_file = args.input or os.path.join(project_root, "人工智能招聘大数据2026_能力图谱_multiagent.csv")
        baseline_file = args.baseline or os.path.join(project_root, "人工智能招聘大数据2026_能力图谱.csv")
        system.run_comparison(input_file, baseline_file)
    
    elif args.mode == "mine":
        input_file = args.input or os.path.join(project_root, "人工智能招聘大数据2020_2026_能力图谱_multiagent.csv")
        mining_report_file = args.output or os.path.join(project_root, "mining_report.json")
        system.run_mining(input_file, mining_report_file, export_to_files=args.export_new_words)
    
    elif args.mode == "full":
        input_path = args.input or os.path.join(project_root, "原始数据")
        output_file = args.output or os.path.join(project_root, "人工智能招聘大数据2020_2026_能力图谱_multiagent.csv")
        system.run_full_pipeline(input_path, output_file, years, 
                                run_mining=args.run_mining, export_new_words=args.export_new_words,
                                run_delivery=args.run_delivery)
    
    elif args.mode == "delivery":
        system.run_delivery()
    
    elif args.mode == "build_dict":
        from dynamic_dict import LLMDictBuilder
        
        input_path = args.input or os.path.join(project_root, "原始数据")
        
        if os.path.isdir(input_path):
            files = []
            for filename in os.listdir(input_path):
                if filename.endswith(('.csv', '.xlsx')):
                    files.append(os.path.join(input_path, filename))
            
            if files:
                dfs = []
                for f in files:
                    try:
                        if f.endswith('.xlsx'):
                            df = pd.read_excel(f)
                        else:
                            df = read_csv_auto_encoding(f)
                        dfs.append(df)
                    except Exception as e:
                        print(f"❌ 加载文件失败: {f} - {str(e)[:50]}")
                
                if dfs:
                    df = pd.concat(dfs, ignore_index=True)
                    print(f"📥 加载数据完成: {len(df)} 条记录")
                else:
                    print("❌ 未加载到任何数据")
                    return
        elif os.path.exists(input_path):
            if input_path.endswith('.xlsx'):
                df = pd.read_excel(input_path)
            else:
                df = read_csv_auto_encoding(input_path)
            print(f"📥 加载数据完成: {len(df)} 条记录")
        else:
            print(f"❌ 输入路径不存在: {input_path}")
            return
        
        builder = LLMDictBuilder(system.dict_loader, system.llm_client)
        result = builder.build_dict_from_data(df, max_records=args.max_records)
        builder.print_build_report(result)

if __name__ == "__main__":
    main()