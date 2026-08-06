import re
import hashlib
import json
import time
from typing import Dict, List, Optional, Any, Tuple
from dict_loader import DictLoader, SCHEMA

try:
    from spark_client import SparkLLMClient, is_sparkai_available
    SPARKAI_AVAILABLE = is_sparkai_available()
except ImportError:
    SPARKAI_AVAILABLE = False

class BaseAgent:
    def __init__(self, agent_name: str, dict_loader: DictLoader):
        self.agent_name = agent_name
        self.dict_loader = dict_loader
        self.logger = self._get_logger()
    
    def _get_logger(self):
        def log(msg):
            timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
            print(f"[{timestamp}] [{self.agent_name}] {msg}")
        return log
    
    def execute(self, data: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError("子类必须实现execute方法")

class CentralAgent(BaseAgent):
    PROMPT = """
你是JD智能抽取系统的中控调度Agent，负责协调整个抽取流程。

你的职责：
1. 接收原始招聘数据，检查数据完整性
2. 按照预定流程依次调用：JD清洗Agent -> 基础信息抽取Agent -> 技能抽取Agent -> 行业场景抽取Agent -> 岗位职责抽取Agent -> 校验防幻觉Agent
3. 监控每个Agent的执行状态，处理异常情况
4. 汇总所有Agent的输出，生成最终结构化数据

数据流转规则：
- 只有通过清洗的数据才能进入抽取阶段
- 技能抽取必须在基础信息抽取完成后进行
- 场景和职责抽取在技能抽取之后进行
- 所有抽取结果必须经过校验Agent验证才能输出

请严格按照上述规则调度各Agent。
"""
    
    def __init__(self, dict_loader: DictLoader):
        super().__init__("CentralAgent", dict_loader)
        self.agents = {}
    
    def register_agent(self, agent_name: str, agent: BaseAgent):
        self.agents[agent_name] = agent
        self.logger(f"已注册Agent: {agent_name}")
    
    def execute(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self.logger("开始调度多智能体流水线")
        
        # ✅ 6个Agent的完整流程
        processing_steps = [
            ("jd_cleaner", "JD清洗Agent"),
            ("basic_extractor", "基础信息抽取Agent"),
            ("skill_extractor", "技能抽取Agent"),
            ("scenario_extractor", "行业场景抽取Agent"),
            ("responsibility_extractor", "岗位职责抽取Agent"),
            ("validator", "校验防幻觉Agent")
        ]
        
        result = data.copy()
        
        for agent_key, agent_name in processing_steps:
            if agent_key not in self.agents:
                self.logger(f"⚠️ 未注册Agent: {agent_key}，跳过")
                continue
            
            try:
                self.logger(f"调用 {agent_name}")
                result = self.agents[agent_key].execute(result)
                self.logger(f"{agent_name} 执行完成")
            except Exception as e:
                self.logger(f"❌ {agent_name} 执行失败: {str(e)}")
                result[f"{agent_key}_error"] = str(e)
        
        self.logger("多智能体流水线调度完成")
        return result
    
class JDCleanerAgent(BaseAgent):
    PROMPT = """
你是JD清洗Agent，负责对招聘职位描述进行全面清洗。

清洗规则：
1. 移除特殊字符：删除控制字符、不可见字符
2. 格式化文本：统一换行符为空格，压缩多余空格
3. 移除水印：删除所有"马克数据"、"macrodatas.cn"、"微信公众号"等水印信息
4. 移除冗余信息：删除职位编号、招聘编号等无关内容
5. 移除广告信息：删除公司介绍、福利待遇等非JD核心内容
6. 保留核心内容：岗位职责、任职要求、技能要求等必须保留
7. 长度限制：清洗后文本长度应在合理范围内（50-5000字）

请输出清洗后的纯文本JD内容。
"""
    
    LLM_CLEAN_PROMPT = """
你是一个专业的JD文本清洗助手。请对以下招聘职位描述进行深度语义清洗：

任务要求：
1. 只保留核心内容：岗位职责、任职硬性要求、技能要求
2. 删除所有冗余信息：企业宣传、福利待遇、公司介绍、发展前景描述
3. 删除客套话、广告话术、无关内容
4. 保留关键的技术技能名称和要求描述
5. 输出格式：纯文本，简洁清晰，不要分点，不要使用markdown

请直接输出清洗后的JD文本：
"""
    
    def __init__(self, dict_loader: DictLoader):
        super().__init__("JDCleanerAgent", dict_loader)
        self._llm_client = None
    
    def _get_llm_client(self):
        if self._llm_client is None and SPARKAI_AVAILABLE:
            self._llm_client = SparkLLMClient()
        return self._llm_client
    
    def _clean_text(self, text: str) -> str:
        if not text or str(text).strip() == "":
            return ""
        text = str(text)
        
        text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', "", text)
        text = re.sub(r'[\n\r\t]', " ", text)
        text = re.sub(r"\s+", " ", text)
        
        watermark_patterns = [
            r"马\s*克\s*数\s*据", r"macrodatas\.cn", r"微信公众号.*数据",
            r"数据由.*整理", r"来源：.*数据网", r"更多数据：.*数据",
            r"搜索.*数据网", r"关注公众号.*数据", r"来自.*数据官网",
            r"该数据由.*整理", r"更多数据.*搜索.*数据网"
        ]
        for pattern in watermark_patterns:
            text = re.sub(pattern, "", text, flags=re.IGNORECASE)
        
        text = re.sub(r"职位编号[:：]\s*\d+", "", text)
        text = re.sub(r"招聘编号[:：]\s*\d+", "", text)
        text = re.sub(r"[（(][A-Za-z0-9_\-]{1,20}[）)]", "", text)
        
        return text.strip()
    
    def _extract_core_jd(self, text: str) -> str:
        if not text:
            return ""
        
        sections_to_keep = [
            r"岗位职责[：:]?.*?(?=任职要求|岗位要求|任职资格|岗位说明|$)",
            r"任职要求[：:]?.*?(?=岗位职责|岗位说明|加分项|$)",
            r"岗位要求[：:]?.*?(?=岗位职责|任职资格|加分项|$)",
            r"任职资格[：:]?.*?(?=岗位职责|岗位要求|加分项|$)",
            r"技能要求[：:]?.*?(?=岗位职责|岗位要求|$)",
            r"专业技能[：:]?.*?(?=岗位职责|岗位要求|$)",
            r"核心技能[：:]?.*?(?=岗位职责|岗位要求|$)"
        ]
        
        core_parts = []
        for pattern in sections_to_keep:
            matches = re.findall(pattern, text, re.DOTALL | re.IGNORECASE)
            core_parts.extend([m.strip() for m in matches if len(m.strip()) > 20])
        
        if core_parts:
            return " ".join(core_parts)
        return text
    
    def _llm_enhanced_clean(self, text: str) -> Tuple[str, str]:
        if not SPARKAI_AVAILABLE or not text or len(str(text).strip()) < 100:
            return "", "rule_only"
        
        try:
            llm_client = self._get_llm_client()
            if not llm_client or not llm_client.initialized:
                return "", "rule_only"
            
            short_text = str(text)[:1500]
            result = llm_client.generate(self.LLM_CLEAN_PROMPT, short_text, max_tokens=512)
            
            if result and len(result.strip()) >= 30:
                return result.strip(), "llm_enhanced"
            else:
                return "", "rule_only"
        except Exception as e:
            self.logger(f"⚠️ LLM清洗失败: {str(e)[:50]}")
            return "", "rule_only"
    
    def execute(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self.logger("开始JD清洗")
        
        jd_text = data.get("职位描述", "")
        cleaned_text = self._clean_text(jd_text)
        core_text = self._extract_core_jd(cleaned_text)
        
        llm_cleaned, llm_flag = self._llm_enhanced_clean(core_text)
        
        if llm_flag == "llm_enhanced" and llm_cleaned:
            final_text = llm_cleaned
        else:
            final_text = core_text
            llm_flag = "rule_only"
        
        data["清洗后职位描述"] = final_text
        data["jd_cleaned_length"] = len(final_text)
        data["llm_clean_flag"] = llm_flag
        
        if len(final_text) < 50:
            data["data_quality"] = data.get("data_quality", "") + ",short_jd"
            self.logger(f"⚠️ JD过短: {len(final_text)} 字符")
        else:
            self.logger(f"清洗完成: {len(final_text)} 字符, 清洗方式: {llm_flag}")
        
        return data

class BasicInfoExtractorAgent(BaseAgent):
    PROMPT = """
你是基础信息抽取Agent，负责从JD中提取岗位基础信息。

提取规则：
1. 岗位名称标准化：将原始岗位名称映射到标准岗位名称
2. 岗位类型识别：判断岗位属于研发/算法/产品/测试/运维/架构/数据/销售/设计/管理/其他
3. 学历要求：提取学历要求（博士/硕士/本科/大专/不限）
4. 经验要求：提取经验年限要求
5. 薪资范围：提取最低/最高月薪

请严格按照词典进行标准化，不要虚构信息。
"""
    
    LLM_EXTRACT_PROMPT = """
你是一个专业的招聘信息分析助手。请从以下JD文本中提取结构化信息：

任务要求：
1. 标准岗位名称：从给定词典中匹配最接近的标准岗位名称，也可以根据语义识别新兴岗位
2. 岗位类型：研发/算法/产品/测试/运维/架构/数据/销售/设计/管理/其他
3. 学历要求：博士/硕士/本科/大专/不限（注意"大专优先"表示最低大专，"本科以上"表示本科及以上）
4. 经验要求：如"3年及以上"、"1-3年"、"应届生"、"不限"（注意"3年左右"表示3年及以上）

词典参考（请从中选择最匹配的）：
{position_dict}

请以JSON格式输出，不要包含其他内容：
{{
    "standard_position": "",
    "position_type": "",
    "education": "",
    "experience": ""
}}
"""
    
    def __init__(self, dict_loader: DictLoader):
        super().__init__("BasicInfoExtractorAgent", dict_loader)
        self._llm_client = None
    
    def _get_llm_client(self):
        if self._llm_client is None and SPARKAI_AVAILABLE:
            self._llm_client = SparkLLMClient()
        return self._llm_client
    
    def _standardize_position(self, post_name: str) -> str:
        if not post_name or str(post_name).strip() == "":
            return "其他"
        
        name = str(post_name).strip()
        name_clean = re.sub(r"[（(【\[][^）)】\]]*[）)】\]]", "", name)
        name_clean = re.sub(r"[\-#]\s*\d+\s*$", "", name_clean)
        name_clean = re.sub(r"[\|｜·•■◆★☆]", " ", name_clean)
        name_clean = re.sub(r"\s+", " ", name_clean).strip()
        
        for prefix in self.dict_loader.POSITION_LEVEL_PREFIXES:
            if name_clean.startswith(prefix):
                name_clean = name_clean[len(prefix):].strip()
                break
        
        name_clean = name_clean.replace(" ", "").replace("-", "")
        name_low = name_clean.lower()
        
        keyword_rules = [
            (lambda x: "java" in x or "jdk" in x, "Java开发工程师"),
            (lambda x: "python" in x or "py" in x, "Python开发工程师"),
            (lambda x: "golang" in x or "go语言" in x, "Go开发工程师"),
            (lambda x: "大模型" in x or "llm" in x or "大型语言模型" in x, "大模型工程师"),
            (lambda x: "rag" in x or "检索增强" in x, "RAG工程师"),
            (lambda x: "agent" in x or "智能体" in x, "AI Agent工程师"),
            (lambda x: "prompt" in x or "提示词" in x, "提示词工程师"),
            (lambda x: "aigc" in x or "生成式" in x, "AIGC开发工程师"),
            (lambda x: "算法" in x and ("ai" in x or "人工智能" in x or "深度学习" in x or "大模型" in x or "nlp" in x or "机器学习" in x), "算法工程师"),
            (lambda x: "算法" in x and ("图像" in x or "视觉" in x or "cv" in x), "图像算法工程师"),
            (lambda x: "算法" in x, "算法工程师"),
            (lambda x: "架构" in x or "architect" in x, "系统架构师"),
            (lambda x: "全栈" in x or "fullstack" in x, "全栈开发工程师"),
            (lambda x: "前端" in x or "frontend" in x or "vue" in x or "react" in x, "前端开发工程师"),
            (lambda x: "后端" in x or "backend" in x, "后端开发工程师"),
            (lambda x: "数据" in x and ("分析" in x or "analyst" in x), "数据分析师"),
            (lambda x: "数据" in x and ("开发" in x or "engineer" in x), "大数据开发工程师"),
            (lambda x: "测试" in x or "qa" in x, "测试工程师"),
            (lambda x: "运维" in x or "devops" in x, "运维工程师"),
            (lambda x: "产品" in x, "产品经理"),
            (lambda x: "ai" in x or "人工智能" in x, "AI开发工程师"),
            (lambda x: "机器学习" in x, "算法工程师"),
            (lambda x: "深度学习" in x, "算法工程师"),
            (lambda x: "nlp" in x or "自然语言处理" in x, "算法工程师"),
            (lambda x: "视觉" in x or "vision" in x, "视觉工程师"),
            (lambda x: "嵌入式" in x, "嵌入式开发工程师"),
            (lambda x: "爬虫" in x, "爬虫工程师"),
            (lambda x: "etl" in x, "ETL工程师"),
            (lambda x: "bi" in x, "BI工程师"),
            (lambda x: "数据库" in x or "dba" in x, "数据库工程师"),
            (lambda x: "大数据" in x, "大数据开发工程师"),
            (lambda x: "云计算" in x or "云原生" in x, "云计算工程师"),
            (lambda x: "网络" in x, "网络工程师"),
            (lambda x: "安全" in x, "安全工程师"),
            (lambda x: "销售" in x, "销售工程师"),
            (lambda x: "售前" in x, "售前工程师"),
            (lambda x: "解决方案" in x, "解决方案工程师"),
            (lambda x: "项目" in x, "项目经理"),
            (lambda x: "机械" in x, "机械工程师"),
            (lambda x: "电气" in x, "电气工程师"),
            (lambda x: "硬件" in x, "硬件工程师"),
            (lambda x: "电子" in x, "电子工程师"),
            (lambda x: "自动化" in x, "自动化工程师"),
            (lambda x: "机器人" in x, "机器人工程师"),
            (lambda x: "ui" in x or "ux" in x or "交互" in x or "设计" in x, "UI设计师"),
            (lambda x: "运营" in x, "运营"),
            (lambda x: "市场" in x, "市场专员"),
            (lambda x: "财务" in x, "财务经理"),
            (lambda x: "研发" in x, "研发工程师"),
            (lambda x: "专家" in x, "专家"),
            (lambda x: "总监" in x or "cto" in x, "总监"),
            (lambda x: "经理" in x, "经理"),
            (lambda x: "主管" in x, "主管"),
            (lambda x: "专员" in x, "专员"),
            (lambda x: "开发" in x and "工程师" in x, "软件开发工程师"),
            (lambda x: "工程师" in x, "工程师"),
        ]
        
        for condition, standard_name in keyword_rules:
            if condition(name_low):
                return standard_name
        
        for standard_name, synonyms in self.dict_loader.POSITION_STANDARD.items():
            for synonym in synonyms:
                if synonym.lower() in name_low:
                    return standard_name
        
        return name_clean
    
    def _normalize_education(self, edu_text: str) -> str:
        if not edu_text:
            return ""
        
        edu_text = str(edu_text).strip()
        
        edu_map = {
            "博士": "博士",
            "硕士": "硕士",
            "研究生": "硕士",
            "本科": "本科",
            "大学": "本科",
            "大专": "大专",
            "专科": "大专",
            "中专": "大专",
            "高中": "高中",
            "不限": "不限",
        }
        
        for pattern, target in edu_map.items():
            if pattern in edu_text:
                return target
        
        return ""
    
    def _normalize_experience(self, exp_text: str) -> str:
        if not exp_text:
            return ""
        
        exp_text = str(exp_text).strip()
        
        if "应届" in exp_text:
            return "应届生"
        if "不限" in exp_text or "无" in exp_text:
            return "经验不限"
        
        match = re.search(r"(\d+)年", exp_text)
        if match:
            years = int(match.group(1))
            if "以上" in exp_text or "及以上" in exp_text or "左右" in exp_text:
                return f"{years}年及以上"
            elif "以下" in exp_text:
                return f"{years}年以下"
            else:
                return f"{years}年经验"
        
        return ""
    
    def _extract_education(self, jd_text: str) -> str:
        if not jd_text:
            return ""
        
        edu_patterns = [
            (r"博士", "博士"),
            (r"硕士", "硕士"),
            (r"研究生", "硕士"),
            (r"本科", "本科"),
            (r"大学", "本科"),
            (r"大专", "大专"),
            (r"专科", "大专"),
            (r"中专", "大专"),
            (r"高中", "高中"),
        ]
        
        for pattern, result in edu_patterns:
            if re.search(pattern, jd_text):
                return result
        
        return ""
    
    def _extract_experience(self, jd_text: str) -> str:
        if not jd_text:
            return ""
        
        exp_patterns = [
            (r"应届生|在校生|应届毕业生", "应届生"),
            (r"经验不限|不限经验|无经验要求", "经验不限"),
            (r"(\d+)年及以上|(\d+)年以上", lambda m: f"{m.group(1) or m.group(2)}年及以上"),
            (r"(\d+)-(\d+)年", lambda m: f"{m.group(1)}-{m.group(2)}年"),
            (r"(\d+)年以下", lambda m: f"{m.group(1)}年以下"),
            (r"(\d+)年经验", lambda m: f"{m.group(1)}年经验"),
            (r"(\d+)年左右", lambda m: f"{m.group(1)}年及以上"),
        ]
        
        for pattern, result in exp_patterns:
            match = re.search(pattern, jd_text)
            if match:
                if callable(result):
                    return result(match)
                return result
        
        return ""
    
    def _llm_extract_basic_info(self, jd_text: str, post_name: str) -> Dict[str, str]:
        if not SPARKAI_AVAILABLE or not jd_text:
            return {}
        
        try:
            llm_client = self._get_llm_client()
            if not llm_client or not llm_client.initialized:
                return {}
            
            position_dict_str = ", ".join(self.dict_loader.POSITION_STANDARD.keys())
            prompt = self.LLM_EXTRACT_PROMPT.format(position_dict=position_dict_str)
            
            short_text = f"岗位名称：{post_name}\nJD内容：{jd_text[:1000]}"
            result = llm_client.generate(prompt, short_text, max_tokens=256)
            
            if result:
                try:
                    json_str = re.search(r'\{[\s\S]*\}', result)
                    if json_str:
                        try:
                            return json.loads(json_str.group())
                        except json.JSONDecodeError:
                            pass
                except Exception:
                    pass
            
            return {}
        except Exception as e:
            self.logger(f"⚠️ LLM基础信息抽取失败: {str(e)[:50]}")
            return {}
    
    def execute(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self.logger("开始基础信息抽取")
        
        post_name = data.get("招聘岗位", "")
        jd_text = data.get("清洗后职位描述", "") or data.get("职位描述", "")
        
        dict_position = self._standardize_position(post_name)
        dict_position_type = self.dict_loader.get_position_type(dict_position)
        dict_education = self._extract_education(jd_text)
        dict_experience = self._extract_experience(jd_text)
        
        llm_result = self._llm_extract_basic_info(jd_text, post_name)
        
        llm_position = llm_result.get("standard_position", "")
        llm_position_type = llm_result.get("position_type", "")
        llm_education = llm_result.get("education", "")
        llm_experience = llm_result.get("experience", "")
        
        llm_education = self._normalize_education(llm_education)
        llm_experience = self._normalize_experience(llm_experience)
        
        conflict_flags = []
        
        if llm_position and llm_position != dict_position:
            conflict_flags.append("conflict_position")
            self.logger(f"⚠️ 岗位名称冲突: 规则={dict_position}, LLM={llm_position}")
        
        if llm_position_type and llm_position_type != dict_position_type:
            conflict_flags.append("conflict_position_type")
            self.logger(f"⚠️ 岗位类型冲突: 规则={dict_position_type}, LLM={llm_position_type}")
        
        if llm_education and dict_education and llm_education != dict_education:
            conflict_flags.append("conflict_education")
            self.logger(f"⚠️ 学历冲突: 规则={dict_education}, LLM={llm_education}")
        
        if llm_experience and dict_experience and llm_experience != dict_experience:
            conflict_flags.append("conflict_experience")
            self.logger(f"⚠️ 经验冲突: 规则={dict_experience}, LLM={llm_experience}")
        
        final_position = dict_position
        final_position_type = dict_position_type
        final_education = dict_education
        final_experience = dict_experience
        
        if llm_position:
            data["llm_position"] = llm_position
        if llm_position_type:
            data["llm_position_type"] = llm_position_type
        if llm_education:
            data["llm_education"] = llm_education
        if llm_experience:
            data["llm_experience"] = llm_experience
        
        if llm_education and not dict_education:
            final_education = llm_education
        if llm_experience and not dict_experience:
            final_experience = llm_experience
        
        data["标准化岗位"] = final_position
        data["position_type"] = final_position_type
        data["学历要求_extracted"] = final_education
        data["经验要求_extracted"] = final_experience
        data["extraction_conflicts"] = ",".join(conflict_flags)
        
        if not data.get("学历要求"):
            data["学历要求"] = final_education
        if not data.get("要求经验"):
            data["要求经验"] = final_experience
        
        self.logger(f"岗位: {final_position}, 类型: {final_position_type}, 学历: {data['学历要求']}, 经验: {data['要求经验']}")
        
        return data

class SkillExtractorAgent(BaseAgent):
    PROMPT = """
你是技能抽取Agent，负责从JD中提取技能信息。

提取规则：
1. 必备技能(required)：JD中明确要求的、必须具备的技能
2. 加分技能(bonus)：JD中列为"加分项"、"优先"、"有经验者优先"等的技能
3. 技能级别：根据描述判断掌握程度（expert/proficient/skilled/familiar/aware）
4. 技能分类：按照词典分类（编程语言/开发框架/数据库/大数据/云原生/AI算法/前端技术/运维工具/测试工具）
5. 技术分层：按照技术分层（language/framework/database/bigdata/cloud/ai/frontend/devops/tools）

特殊处理：
- 如果JD中未提到任何技术技能，自动填充通用业务能力（沟通能力、团队协作、逻辑思维等）
- 技能级别判断标准：
  - expert：精通、熟练掌握、深入理解、源码级、深入研究、深入实践
  - proficient：熟练、熟练使用、熟练掌握、熟练运用、扎实掌握
  - skilled：掌握、良好掌握、熟练运用、灵活运用、能够熟练使用
  - familiar：熟悉、有经验、了解基本、基本了解、有一定了解
  - aware：了解、接触过、基础、初步了解、略懂

请严格按照词典进行提取，不要虚构技能。
"""
    
    LLM_SKILL_PROMPT = """
你是一个专业的技能提取助手。请从以下JD文本中提取所有技能信息：

任务要求：
1. 提取所有技术技能和软能力
2. 区分必备技能(required)和加分技能(bonus)：
   - required：必须具备、要求掌握、精通、熟悉、掌握
   - bonus：优先考虑、加分项、有经验者优先、具备更佳、如有则加分
3. 标注掌握程度：精通/expert、熟练/proficient、掌握/skilled、熟悉/familiar、了解/aware
4. 分类：编程语言、开发框架、数据库、大数据、云原生、AI算法、前端技术、运维工具、测试工具、通用能力

词典参考（技能必须在此词典中或合理的技术技能）：
{skill_dict}

请以JSON格式输出，不要包含其他内容：
{{
    "skills": [
        {{
            "skill": "",
            "level": "",
            "category": "",
            "skill_type": "required/bonus"
        }}
    ]
}}
"""
    
    LEVEL_PRIORITY = {"expert": 4, "proficient": 3, "skilled": 2, "familiar": 1, "aware": 0}
    
    BONUS_KEYWORDS = [
        r"优先", r"加分项", r"prefer", r"plus", r"bonus",
        r"有.*经验.*优先", r"具备.*更佳", r"如有.*加分",
        r"优先考虑", r"优先录取", r"加分考虑", r"额外加分",
        r"nice to have", r"good to have", r"advantage", r"benefit"
    ]
    
    def __init__(self, dict_loader: DictLoader):
        super().__init__("SkillExtractorAgent", dict_loader)
        self._llm_client = None
    
    def _get_llm_client(self):
        if self._llm_client is None and SPARKAI_AVAILABLE:
            self._llm_client = SparkLLMClient()
        return self._llm_client
    
    def _normalize_skill_name(self, skill_name: str) -> str:
        normalized = re.sub(r'[\s\-_\.\/\\]', '', skill_name.lower())
        return normalized
    
    def _fuzzy_match_skill(self, skill_name: str, text: str) -> bool:
        normalized_skill = self._normalize_skill_name(skill_name)
        normalized_text = self._normalize_skill_name(text)
        return normalized_skill in normalized_text
    
    def _extract_skills_with_level(self, jd_text: str) -> Dict[str, Any]:
        if not jd_text:
            return {"skills": [], "levels": [], "categories": [], "layers": [], "skill_types": []}
        
        text = str(jd_text)
        
        extended_level_words = {
            "精通": "expert", "熟练掌握": "expert", "深入理解": "expert", 
            "源码级": "expert", "深入研究": "expert", "深入实践": "expert",
            "熟练": "proficient", "熟练使用": "proficient", "熟练掌握": "proficient",
            "熟练运用": "proficient", "扎实掌握": "proficient",
            "掌握": "skilled", "良好掌握": "skilled", "熟练运用": "skilled",
            "灵活运用": "skilled", "能够熟练使用": "skilled",
            "熟悉": "familiar", "有经验": "familiar", "了解基本": "familiar",
            "基本了解": "familiar", "有一定了解": "familiar",
            "了解": "aware", "接触过": "aware", "基础": "aware",
            "初步了解": "aware", "略懂": "aware"
        }
        
        bonus_pattern = re.compile("|".join(self.BONUS_KEYWORDS), re.IGNORECASE)
        has_bonus_section = bool(bonus_pattern.search(text))
        
        skill_map = {}
        
        for skill, info in self.dict_loader.SKILL_MAP.items():
            synonyms = self.dict_loader.SKILL_SYNONYMS.get(skill, [skill])
            found = False
            found_pos = -1
            
            for syn in synonyms:
                if self._fuzzy_match_skill(syn, text):
                    match = re.search(re.escape(syn), text, re.IGNORECASE)
                    if match:
                        found = True
                        found_pos = match.start()
                        break
            
            if not found:
                continue
            
            is_bonus = False
            if has_bonus_section:
                bonus_matches = list(bonus_pattern.finditer(text))
                for bm in bonus_matches:
                    if bm.start() < found_pos:
                        is_bonus = True
                        break
            
            best_level = "familiar"
            for level_word, level_code in extended_level_words.items():
                if re.search(re.escape(level_word) + r".*?" + re.escape(skill), text, re.IGNORECASE):
                    if self.LEVEL_PRIORITY[level_code] > self.LEVEL_PRIORITY[best_level]:
                        best_level = level_code
            
            if re.search(r"精通.*?" + re.escape(skill), text, re.IGNORECASE):
                best_level = "expert"
            elif re.search(r"熟练.*?" + re.escape(skill), text, re.IGNORECASE):
                best_level = "proficient"
            
            skill_map[skill] = {
                "skill": skill,
                "level": best_level,
                "category": info["category"],
                "layer": info["layer"],
                "skill_type": "bonus" if is_bonus else "required"
            }
        
        all_results = list(skill_map.values())
        
        if not all_results:
            for skill_name in self.dict_loader.GENERIC_BUSINESS_SKILLS:
                all_results.append({
                    "skill": skill_name,
                    "level": "familiar",
                    "category": "通用能力",
                    "layer": "tools",
                    "skill_type": "required"
                })
        
        skills = [r["skill"] for r in all_results]
        levels = [r["level"] for r in all_results]
        categories = [r["category"] for r in all_results]
        layers = [r["layer"] for r in all_results]
        skill_types = [r["skill_type"] for r in all_results]
        
        return {
            "skills": skills,
            "levels": levels,
            "categories": categories,
            "layers": layers,
            "skill_types": skill_types
        }
    
    def _llm_extract_skills(self, jd_text: str) -> List[Dict[str, str]]:
        if not SPARKAI_AVAILABLE or not jd_text:
            return []
        
        try:
            llm_client = self._get_llm_client()
            if not llm_client or not llm_client.initialized:
                return []
            
            skill_dict_str = ", ".join(self.dict_loader.SKILL_MAP.keys())
            prompt = self.LLM_SKILL_PROMPT.format(skill_dict=skill_dict_str)
            
            short_text = jd_text[:1200]
            result = llm_client.generate(prompt, short_text, max_tokens=512)
            
            if result:
                try:
                    json_str = re.search(r'\{.*\}', result, re.DOTALL)
                    if json_str:
                        data = json.loads(json_str.group())
                        return data.get("skills", [])
                except json.JSONDecodeError:
                    pass
                except Exception:
                    pass
            
            return []
        except Exception as e:
            self.logger(f"⚠️ LLM技能抽取失败: {str(e)[:50]}")
            return []
    
    def _generate_matching_template(self, skills: List[str], levels: List[str]) -> str:
        template = []
        for i, skill in enumerate(skills):
            level = levels[i] if i < len(levels) else "familiar"
            template.append(f"{skill}:{level}")
        return ",".join(template)
    
    def execute(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self.logger("开始技能抽取")
        
        jd_text = data.get("清洗后职位描述", "") or data.get("职位描述", "")
        
        dict_results = self._extract_skills_with_level(jd_text)
        llm_skills = self._llm_extract_skills(jd_text)
        
        skill_map = {}
        
        for i, skill in enumerate(dict_results["skills"]):
            skill_map[skill] = {
                "level": dict_results["levels"][i],
                "category": dict_results["categories"][i],
                "layer": dict_results["layers"][i],
                "skill_type": dict_results["skill_types"][i],
                "source": "rule"
            }
        
        new_candidate_skills = []
        
        for skill_info in llm_skills:
            skill_name = skill_info.get("skill", "").strip()
            if not skill_name:
                continue
            
            llm_level = skill_info.get("level", "familiar").lower()
            llm_category = skill_info.get("category", "其他")
            llm_skill_type = skill_info.get("skill_type", "required")
            
            if llm_level not in self.LEVEL_PRIORITY:
                llm_level = "familiar"
            
            if skill_name in skill_map:
                if self.LEVEL_PRIORITY[llm_level] > self.LEVEL_PRIORITY[skill_map[skill_name]["level"]]:
                    skill_map[skill_name]["level"] = llm_level
                    skill_map[skill_name]["source"] = "llm_override"
                
                if llm_skill_type != skill_map[skill_name]["skill_type"]:
                    if llm_skill_type == "required":
                        skill_map[skill_name]["skill_type"] = "required"
                
                if llm_category and llm_category != "其他":
                    skill_map[skill_name]["category"] = llm_category
                    skill_map[skill_name]["layer"] = self._get_layer_from_category(llm_category)
            else:
                if skill_name not in self.dict_loader.SKILL_MAP:
                    new_candidate_skills.append(skill_name)
                
                skill_map[skill_name] = {
                    "level": llm_level,
                    "category": llm_category,
                    "layer": self._get_layer_from_category(llm_category),
                    "skill_type": llm_skill_type,
                    "source": "llm_new"
                }
        
        skills = []
        levels = []
        categories = []
        layers = []
        skill_types = []
        
        for skill_name, info in skill_map.items():
            skills.append(skill_name)
            levels.append(info["level"])
            categories.append(info["category"])
            layers.append(info["layer"])
            skill_types.append(info["skill_type"])
        
        data["提取技能"] = ",".join(skills)
        data["技能级别"] = ",".join(levels)
        data["技能分类"] = ",".join(categories)
        data["技术分层"] = ",".join(layers)
        data["技能类型"] = ",".join(skill_types)
        data["new_candidate_skills"] = ",".join(new_candidate_skills)
        
        data["matching_support"] = self._generate_matching_template(skills, levels)
        
        override_count = sum(1 for info in skill_map.values() if info["source"] == "llm_override")
        new_count = sum(1 for info in skill_map.values() if info["source"] == "llm_new")
        
        self.logger(f"提取技能: {len(skills)} 个, LLM覆盖: {override_count} 个, LLM新增: {new_count} 个, 新增候选: {len(new_candidate_skills)} 个")
        
        return data
    
    def _get_layer_from_category(self, category: str) -> str:
        category_map = {
            "编程语言": "language",
            "开发框架": "framework",
            "数据库": "database",
            "大数据": "bigdata",
            "云原生": "cloud",
            "AI算法": "ai",
            "前端技术": "frontend",
            "运维工具": "devops",
            "测试工具": "tools",
            "通用能力": "tools"
        }
        return category_map.get(category, "tools")

class ValidatorAgent(BaseAgent):
    PROMPT = """
你是校验防幻觉Agent，负责验证抽取结果的准确性和一致性。

校验规则：
1. 词典一致性校验：检查所有提取的技能是否在技能词典中
2. 逻辑一致性校验：检查抽取结果是否合理
   - 技能级别与技能分类是否匹配
   - 岗位类型与技能是否匹配
3. 多源交叉校验：如果有多个数据源，检查同一岗位的抽取结果是否一致
4. 空值检测：检查关键字段是否为空，如果为空则标记并填充默认值
5. 幻觉检测：检查是否存在明显的幻觉（如不存在的技能、不合理的技能组合）

三层幻觉防控机制：
- L1：词典匹配校验 - 确保所有技能都在词典中
- L2：逻辑规则校验 - 确保技能组合符合常识
- L3：置信度评估 - 对不确定的抽取结果进行标记

时序幻觉防控：
- 检测仅早年存在、近几年无需求的淘汰技能
- 根据数据年份评估技能时效性

请输出校验结果和修正建议。
"""
    
    OUTDATED_SKILL_LIST = [
        "Hadoop", "MapReduce", "Storm", "HBase", "Cassandra",
        "Spark Streaming", "Kafka 0.8", "ZooKeeper", "Solr",
        "Lucene", "ActiveMQ", "RabbitMQ 2.x", "MongoDB 2.x",
        "MySQL 5.6", "PHP", "JSP", "Struts", "Hibernate 3.x",
        "WebLogic", "WebSphere", "JBoss", "IIS", ".NET Framework",
        "Silverlight", "Flash", "Flex", "ActionScript",
        "Objective-C", "Swift 3.x", "Cordova", "PhoneGap",
        "Knockout.js", "Backbone.js", "AngularJS 1.x",
        "jQuery Mobile", "Sencha Touch", "Dojo",
        "R programming", "SAS", "SPSS", "MATLAB"
    ]
    
    def __init__(self, dict_loader: DictLoader):
        super().__init__("ValidatorAgent", dict_loader)
    
    def _validate_skills(self, skills: str) -> Tuple[List[str], List[str]]:
        if not skills:
            return [], []
        
        skill_list = [s.strip() for s in skills.split(",") if s.strip()]
        valid_skills = []
        invalid_skills = []
        
        for skill in skill_list:
            if self.dict_loader.is_valid_skill(skill) or skill in self.dict_loader.GENERIC_BUSINESS_SKILLS:
                valid_skills.append(skill)
            else:
                invalid_skills.append(skill)
        
        return valid_skills, invalid_skills
    
    def _validate_position_type(self, position_name: str, position_type: str) -> bool:
        expected_type = self.dict_loader.get_position_type(position_name)
        return position_type == expected_type or expected_type == "其他"
    
    def _validate_skill_level_consistency(self, skills: str, levels: str) -> List[str]:
        skill_list = [s.strip() for s in skills.split(",") if s.strip()]
        level_list = [l.strip() for l in levels.split(",") if l.strip()]
        
        errors = []
        valid_levels = SCHEMA["proficiency_level"]["values"]
        
        if len(skill_list) != len(level_list):
            errors.append(f"技能与级别数量不匹配: {len(skill_list)} vs {len(level_list)}")
        
        for i, level in enumerate(level_list):
            if level not in valid_levels:
                errors.append(f"技能级别非法: {level} (技能: {skill_list[i] if i < len(skill_list) else '未知'})")
        
        return errors
    
    def _validate_empty_fields(self, data: Dict[str, Any]) -> Dict[str, Any]:
        empty_fields = {}
        missing_reasons = {}
        
        jd_text = str(data.get("清洗后职位描述", "")).strip()
        raw_jd = str(data.get("职位描述", "")).strip()
        
        if not jd_text and not raw_jd:
            missing_reasons["清洗后职位描述"] = "原始JD为空"
        elif not jd_text and raw_jd:
            missing_reasons["清洗后职位描述"] = "清洗失败"
        
        critical_fields = [
            ("标准化岗位", "其他"),
            ("position_type", "其他"),
            ("提取技能", ",".join(self.dict_loader.GENERIC_BUSINESS_SKILLS[:3])),
            ("技能级别", ",".join(["familiar"] * 3)),
            ("技能分类", ",".join(["通用能力"] * 3)),
            ("技术分层", ",".join(["tools"] * 3)),
            ("matching_support", ",".join([f"{s}:familiar" for s in self.dict_loader.GENERIC_BUSINESS_SKILLS[:3]])),
        ]
        
        for field, default_value in critical_fields:
            if not data.get(field) or str(data[field]).strip() == "" or data[field] == ":":
                empty_fields[field] = default_value
                data[field] = default_value
        
        return {"empty_fields": empty_fields, "missing_reasons": missing_reasons}
    
    def _validate_cross_year_consistency(self, data: Dict[str, Any]) -> Dict[str, Any]:
        warnings = []
        outdated_skills = []
        noise_skills = []
        
        year = int(data.get("year", data.get("招聘发布年份", 2026)))
        weight = float(data.get("time_weight", 1.0))
        
        skills = str(data.get("提取技能", "")).split(",") if data.get("提取技能") else []
        skills = [s.strip() for s in skills if s.strip()]
        
        for skill in skills:
            if skill in self.OUTDATED_SKILL_LIST:
                if year <= 2021:
                    outdated_skills.append(skill)
                    warnings.append(f"过时技能(仅在旧年份出现): {skill}")
                elif year <= 2023:
                    warnings.append(f"技能时效性降低: {skill}")
        
        if year <= 2021 and weight <= 0.2:
            for skill in skills:
                if skill not in self.dict_loader.SKILL_MAP:
                    noise_skills.append(skill)
        
        return {
            "warnings": warnings,
            "outdated_skills": outdated_skills,
            "noise_skills": noise_skills
        }
    
    def _validate_conflicts(self, data: Dict[str, Any]) -> List[str]:
        conflicts = []
        
        extraction_conflicts = str(data.get("extraction_conflicts", "")).split(",")
        extraction_conflicts = [c.strip() for c in extraction_conflicts if c.strip()]
        
        if "conflict_position" in extraction_conflicts:
            conflicts.append("岗位名称冲突")
        if "conflict_position_type" in extraction_conflicts:
            conflicts.append("岗位类型冲突")
        if "conflict_education" in extraction_conflicts:
            conflicts.append("学历要求冲突")
        if "conflict_experience" in extraction_conflicts:
            conflicts.append("经验要求冲突")
        
        if data.get("llm_position") and data.get("标准化岗位"):
            if data["llm_position"] != data["标准化岗位"]:
                conflicts.append("llm_vs_rule_position")
        
        return conflicts
    
    def execute(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self.logger("开始校验防幻觉")
        
        validation_results = {
            "valid": True,
            "errors": [],
            "warnings": [],
            "corrections": {},
            "conflicts": [],
            "outdated_skills": [],
            "noise_skills": [],
            "new_candidate_skills": []
        }
        
        valid_skills, invalid_skills = self._validate_skills(data.get("提取技能", ""))
        if invalid_skills:
            validation_results["errors"].append(f"无效技能: {', '.join(invalid_skills)}")
            validation_results["valid"] = False
            data["提取技能"] = ",".join(valid_skills)
            validation_results["corrections"]["提取技能"] = "已移除无效技能"
        
        level_errors = self._validate_skill_level_consistency(data.get("提取技能", ""), data.get("技能级别", ""))
        if level_errors:
            validation_results["errors"].extend(level_errors)
            validation_results["valid"] = False
        
        if not self._validate_position_type(data.get("标准化岗位", ""), data.get("position_type", "")):
            correct_type = self.dict_loader.get_position_type(data.get("标准化岗位", ""))
            validation_results["warnings"].append(f"岗位类型可能不正确，建议修正为: {correct_type}")
        
        empty_result = self._validate_empty_fields(data)
        empty_fields = empty_result["empty_fields"]
        if empty_fields:
            validation_results["corrections"].update({k: f"填充默认值: {v}" for k, v in empty_fields.items()})
            if len(empty_fields) > 0:
                validation_results["warnings"].append(f"填充了 {len(empty_fields)} 个空值字段")
        
        if empty_result["missing_reasons"]:
            for field, reason in empty_result["missing_reasons"].items():
                validation_results["errors"].append(f"{field}: {reason}")
                validation_results["valid"] = False
        
        cross_year_result = self._validate_cross_year_consistency(data)
        validation_results["warnings"].extend(cross_year_result["warnings"])
        validation_results["outdated_skills"] = cross_year_result["outdated_skills"]
        validation_results["noise_skills"] = cross_year_result["noise_skills"]
        
        if cross_year_result["outdated_skills"]:
            data["outdated_skills"] = ",".join(cross_year_result["outdated_skills"])
        
        if cross_year_result["noise_skills"]:
            data["noise_skills"] = ",".join(cross_year_result["noise_skills"])
        
        conflicts = self._validate_conflicts(data)
        validation_results["conflicts"] = conflicts
        
        if data.get("new_candidate_skills"):
            new_candidates = str(data["new_candidate_skills"]).split(",")
            new_candidates = [s.strip() for s in new_candidates if s.strip()]
            validation_results["new_candidate_skills"] = new_candidates
        
        data["validation_results"] = json.dumps(validation_results, ensure_ascii=False)
        data["data_quality"] = self._evaluate_data_quality(data)
        data["conflict_types"] = ",".join(conflicts)
        
        status = "✅ 通过" if validation_results["valid"] else "❌ 未通过"
        self.logger(f"校验完成: {status}, 冲突: {len(conflicts)} 个, 过时技能: {len(cross_year_result['outdated_skills'])} 个")
        
        return data
    
    def _evaluate_data_quality(self, data: Dict[str, Any]) -> str:
        flags = []
        
        if data.get("最低月薪") and data.get("最高月薪"):
            try:
                if float(data["最低月薪"]) > 0 and float(data["最高月薪"]) > 0:
                    flags.append("complete")
                else:
                    flags.append("missing_salary")
            except:
                flags.append("missing_salary")
        else:
            flags.append("missing_salary")
        
        if not data.get("要求经验") or str(data["要求经验"]).strip() == "":
            flags.append("missing_exp")
        
        jd_len = len(str(data.get("清洗后职位描述", "")).strip())
        if jd_len < 50:
            flags.append("short_jd")
        elif jd_len > 2000:
            flags.append("long_jd")
        
        jd_text = str(data.get("清洗后职位描述", ""))
        if jd_len > 0 and ("马-克-数-据" in jd_text or "macrodatas" in jd_text):
            flags.append("noise")
        
        if data.get("time_weight_label") == "expired":
            flags.append("year_outdated")
        
        if data.get("outdated_skills"):
            flags.append("noise_skill")
        
        if data.get("noise_skills"):
            flags.append("noise_skill")
        
        if data.get("llm_clean_flag") == "llm_fail":
            flags.append("llm_fail")
        
        if data.get("extraction_conflicts"):
            flags.append("conflict")
        
        return ",".join(flags)
# ==================== 新增：行业场景抽取Agent ====================
class ScenarioExtractorAgent(BaseAgent):
    PROMPT = """
你是行业场景抽取Agent，负责从JD中提取业务赛道/行业场景信息。

提取规则：
1. 识别JD所属的行业赛道（金融科技、智能制造、医疗AI、自动驾驶、电商零售、政务大模型、智能客服、内容生成、教育科技等）
2. 提取行业关键词和业务领域描述
3. 区分主行业和次要行业

请严格按照词典进行提取，不要虚构场景。
"""
    
    LLM_EXTRACT_PROMPT = """
你是一个专业的行业场景分析助手。请从以下JD文本中提取行业场景信息：

任务要求：
1. 识别JD涉及的核心行业赛道（如：金融科技、智能制造、医疗AI、自动驾驶等）
2. 提取行业关键词和业务领域描述
3. 区分主行业场景和次要行业场景

词典参考（请从中选择最匹配的）：
{scenario_dict}

请以JSON格式输出，不要包含其他内容：
{{
    "main_scenario": "",
    "sub_scenarios": [],
    "keywords": [],
    "description": ""
}}
"""
    
    def __init__(self, dict_loader: DictLoader):
        super().__init__("ScenarioExtractorAgent", dict_loader)
        self._llm_client = None
    
    def _get_llm_client(self):
        if self._llm_client is None and SPARKAI_AVAILABLE:
            self._llm_client = SparkLLMClient()
        return self._llm_client
    
    def _extract_scenarios_rule(self, jd_text: str) -> Dict[str, Any]:
        if not jd_text:
            return {"main_scenario": "", "sub_scenarios": [], "keywords": [], "description": ""}
    
        text = str(jd_text)
        found_scenarios = []
        found_keywords = []
        scenario_details = {}
    
    # 遍历所有场景及其同义词
        for scenario, info in self.dict_loader.SCENARIO_MAP.items():
            synonyms = info.get("synonyms", [])
            matched_synonyms = []
        
            for syn in synonyms:
            # 使用正则匹配，支持中文和英文
                if re.search(re.escape(syn), text, re.IGNORECASE):
                    matched_synonyms.append(syn)
        
            if matched_synonyms:
                found_scenarios.append(scenario)
                found_keywords.extend(matched_synonyms)
                scenario_details[scenario] = {
                    "matched": matched_synonyms,
                    "desc": info.get("desc", "")
                }
    
    # 去重并保持顺序
        found_scenarios = list(dict.fromkeys(found_scenarios))
        found_keywords = list(dict.fromkeys(found_keywords))
    
    # 按匹配数量排序，匹配最多的作为主场景
        if found_scenarios:
        # 计算每个场景的匹配权重
            scenario_scores = {}
            for scenario, details in scenario_details.items():
            # 匹配的同义词数量越多，权重越高
                score = len(details["matched"])
            # 如果场景名本身出现在文本中，额外加分
                if re.search(re.escape(scenario), text, re.IGNORECASE):
                    score += 2  
                scenario_scores[scenario] = score
        
        # 按分数排序
            sorted_scenarios = sorted(scenario_scores.items(), key=lambda x: -x[1])
            main_scenario = sorted_scenarios[0][0]
            sub_scenarios = [s for s, _ in sorted_scenarios[1:]]
        else:
            main_scenario = ""
            sub_scenarios = []  
    
        return {
            "main_scenario": main_scenario,
            "sub_scenarios": sub_scenarios,
            "keywords": found_keywords,
            "description": ""
        }   
    
    def _llm_extract_scenarios(self, jd_text: str) -> Dict[str, Any]:
        if not SPARKAI_AVAILABLE or not jd_text:
            return {}
        
        try:
            llm_client = self._get_llm_client()
            if not llm_client or not llm_client.initialized:
                return {}
            
            scenario_dict_str = ", ".join(self.dict_loader.get_all_scenarios())
            prompt = self.LLM_EXTRACT_PROMPT.format(scenario_dict=scenario_dict_str)
            
            short_text = jd_text[:1000]
            result = llm_client.generate(prompt, short_text, max_tokens=256)
            
            if result:
                try:
                    json_str = re.search(r'\{[\s\S]*\}', result)
                    if json_str:
                        return json.loads(json_str.group())
                except:
                    pass
            return {}
        except Exception as e:
            self.logger(f"⚠️ LLM场景抽取失败: {str(e)[:50]}")
            return {}
    
    def execute(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self.logger("开始行业场景抽取")
        
        jd_text = data.get("清洗后职位描述", "") or data.get("职位描述", "")
        
        # 规则抽取
        rule_result = self._extract_scenarios_rule(jd_text)
        
        # LLM增强
        llm_result = self._llm_extract_scenarios(jd_text)
        
        # 融合结果
        main_scenario = rule_result.get("main_scenario") or llm_result.get("main_scenario", "")
        sub_scenarios = rule_result.get("sub_scenarios", [])
        if llm_result.get("sub_scenarios"):
            sub_scenarios.extend(llm_result["sub_scenarios"])
        sub_scenarios = list(dict.fromkeys(sub_scenarios))
        
        keywords = rule_result.get("keywords", [])
        if llm_result.get("keywords"):
            keywords.extend(llm_result["keywords"])
        keywords = list(dict.fromkeys(keywords))
        
        data["主要行业场景"] = main_scenario
        data["次要行业场景"] = ",".join(sub_scenarios)
        data["场景关键词"] = ",".join(keywords)
        data["场景描述"] = llm_result.get("description", "")
        
        self.logger(f"主要场景: {main_scenario}, 次要场景: {len(sub_scenarios)}个")
        
        return data


# ==================== 新增：岗位职责抽取Agent ====================
class ResponsibilityExtractorAgent(BaseAgent):
    PROMPT = """
你是岗位职责抽取Agent，负责从JD中提取标准化的工作任务和职责。

提取规则：
1. 提取岗位的核心职责描述（数据开发、模型训练、需求设计、运维部署等）
2. 标准化职责短句，去除冗余修饰
3. 识别职责关键词和分类

请严格按照词典进行提取，不要虚构职责。
"""
    
    LLM_EXTRACT_PROMPT = """
你是一个专业的岗位职责分析助手。请从以下JD文本中提取标准化的工作职责：

任务要求：
1. 提取核心职责描述，标准化为简洁的职责短句
2. 识别职责关键词
3. 归类职责分类（数据处理/模型开发/运维部署/产品设计/项目管理/业务落地/平台建设）

词典参考（请从中选择最匹配的）：
{responsibility_dict}

请以JSON格式输出，不要包含其他内容：
{{
    "responsibilities": ["职责短句1", "职责短句2"],
    "keywords": ["关键词1", "关键词2"],
    "categories": ["分类1", "分类2"]
}}
"""
    
    def __init__(self, dict_loader: DictLoader):
        super().__init__("ResponsibilityExtractorAgent", dict_loader)
        self._llm_client = None
    
    def _get_llm_client(self):
        if self._llm_client is None and SPARKAI_AVAILABLE:
            self._llm_client = SparkLLMClient()
        return self._llm_client
    
    def _extract_responsibilities_rule(self, jd_text: str) -> Dict[str, Any]:
        if not jd_text:
            return {"responsibilities": [], "keywords": [], "categories": []}   
    
        text = str(jd_text)
        found_resps = []
        found_keywords = []
        found_categories = []
        resp_details = {}   
    
    # 遍历所有职责及其同义词
        for resp, info in self.dict_loader.RESPONSIBILITY_MAP.items():
            synonyms = info.get("synonyms", [])
            category = info.get("category", "其他")
            matched_synonyms = []
        
            for syn in synonyms:
            # 使用正则匹配，支持中文和英文
                if re.search(re.escape(syn), text, re.IGNORECASE):
                    matched_synonyms.append(syn)
        
            if matched_synonyms:
                found_resps.append(resp)
                found_keywords.extend(matched_synonyms)
                found_categories.append(category)
                resp_details[resp] = {
                    "matched": matched_synonyms,
                    "category": category
                }   
    
    # 去重并保持顺序
        unique_resps = []
        seen = set()
        for r in found_resps:
            if r not in seen:
                seen.add(r)
                unique_resps.append(r)  
    
    # 按匹配数量排序，匹配越多的职责越重要
        if unique_resps:
            resp_scores = {}
            for resp in unique_resps:
                details = resp_details.get(resp, {})
                score = len(details.get("matched", []))
                # 如果职责名本身出现在文本中，额外加分
                if re.search(re.escape(resp), text, re.IGNORECASE):
                    score += 2
                resp_scores[resp] = score   
        
        # 按分数排序
            sorted_resps = sorted(resp_scores.items(), key=lambda x: -x[1])
            unique_resps = [r for r, _ in sorted_resps]
    
        unique_categories = list(dict.fromkeys(found_categories))
    
        return {
            "responsibilities": unique_resps,
            "keywords": list(dict.fromkeys(found_keywords)),
            "categories": unique_categories 
        }
    
    def _llm_extract_responsibilities(self, jd_text: str) -> Dict[str, Any]:
        if not SPARKAI_AVAILABLE or not jd_text:
            return {}
        
        try:
            llm_client = self._get_llm_client()
            if not llm_client or not llm_client.initialized:
                return {}
            
            resp_dict_str = ", ".join(self.dict_loader.get_all_responsibilities())
            prompt = self.LLM_EXTRACT_PROMPT.format(responsibility_dict=resp_dict_str)
            
            short_text = jd_text[:1000]
            result = llm_client.generate(prompt, short_text, max_tokens=256)
            
            if result:
                try:
                    json_str = re.search(r'\{[\s\S]*\}', result)
                    if json_str:
                        return json.loads(json_str.group())
                except:
                    pass
            return {}
        except Exception as e:
            self.logger(f"⚠️ LLM职责抽取失败: {str(e)[:50]}")
            return {}
    
    def execute(self, data: Dict[str, Any]) -> Dict[str, Any]:
        self.logger("开始岗位职责抽取")
        
        jd_text = data.get("清洗后职位描述", "") or data.get("职位描述", "")
        
        rule_result = self._extract_responsibilities_rule(jd_text)
        llm_result = self._llm_extract_responsibilities(jd_text)
        
        # 融合结果
        responsibilities = rule_result.get("responsibilities", [])
        if llm_result.get("responsibilities"):
            responsibilities.extend(llm_result["responsibilities"])
        responsibilities = list(dict.fromkeys(responsibilities))
        
        keywords = rule_result.get("keywords", [])
        if llm_result.get("keywords"):
            keywords.extend(llm_result["keywords"])
        keywords = list(dict.fromkeys(keywords))
        
        categories = rule_result.get("categories", [])
        if llm_result.get("categories"):
            categories.extend(llm_result["categories"])
        categories = list(dict.fromkeys(categories))
        
        data["提取职责"] = ",".join(responsibilities)
        data["职责关键词"] = ",".join(keywords)
        data["职责分类"] = ",".join(categories)
        
        self.logger(f"提取职责: {len(responsibilities)} 个, 分类: {len(categories)} 个")
        
        return data


# ==================== 更新CentralAgent注册 ====================
# 在CentralAgent的execute方法中更新processing_steps
# 修改 __main__ 测试部分
if __name__ == "__main__":
    loader = DictLoader()
    
    central_agent = CentralAgent(loader)
    central_agent.register_agent("jd_cleaner", JDCleanerAgent(loader))
    central_agent.register_agent("basic_extractor", BasicInfoExtractorAgent(loader))
    central_agent.register_agent("skill_extractor", SkillExtractorAgent(loader))
    central_agent.register_agent("scenario_extractor", ScenarioExtractorAgent(loader))  # 新增
    central_agent.register_agent("responsibility_extractor", ResponsibilityExtractorAgent(loader))  # 新增
    central_agent.register_agent("validator", ValidatorAgent(loader))
    
    # 更新处理步骤
    central_agent.processing_steps = [
        ("jd_cleaner", "JD清洗Agent"),
        ("basic_extractor", "基础信息抽取Agent"),
        ("skill_extractor", "技能抽取Agent"),
        ("scenario_extractor", "行业场景抽取Agent"),
        ("responsibility_extractor", "岗位职责抽取Agent"),
        ("validator", "校验防幻觉Agent")
    ]
    
    test_data = {
        "招聘岗位": "大模型应用开发工程师",
        "职位描述": """
        负责大模型在金融科技领域的应用落地，包括智能客服、智能投顾等场景。
        岗位职责：
        1. 负责大模型训练和微调，优化模型性能
        2. 设计RAG系统，实现知识库问答
        3. 负责模型推理服务部署和维护
        任职要求：
        1. 精通Python、PyTorch、TensorFlow
        2. 熟悉LangChain、RAG技术
        3. 有金融行业AI项目经验者优先
        """,
        "最低月薪": 30000,
        "最高月薪": 50000,
        "工作城市": "北京",
        "year": 2026
    }
    
    result = central_agent.execute(test_data)
    
    print("\n📋 执行结果:")
    print(f"标准化岗位: {result['标准化岗位']}")
    print(f"岗位类型: {result['position_type']}")
    print(f"提取技能: {result['提取技能']}")
    print(f"技能级别: {result['技能级别']}")
    print(f"主要行业场景: {result.get('主要行业场景', '')}")
    print(f"提取职责: {result.get('提取职责', '')}")
    print(f"职责分类: {result.get('职责分类', '')}")