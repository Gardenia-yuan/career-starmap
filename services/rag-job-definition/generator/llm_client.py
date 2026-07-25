import os
import sys
import base64
import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any, Iterable, Optional
try:
    from langchain_openai import ChatOpenAI
    from langchain_openai import OpenAIEmbeddings
    from dotenv import load_dotenv, find_dotenv
    from langchain_core.messages import HumanMessage, SystemMessage
except ImportError:
    ChatOpenAI = None
    OpenAIEmbeddings = None

    def load_dotenv(*_args, **_kwargs):
        return False

    def find_dotenv(*_args, **_kwargs):
        return ""

    @dataclass
    class _Message:
        content: str

    HumanMessage = _Message
    SystemMessage = _Message
try:
    from tenacity import (
        retry,
        stop_after_attempt,
        wait_random_exponential,
        retry_if_exception_type,
        before_sleep_log,
    )
except ImportError:
    def retry(*_args, **_kwargs):
        return lambda function: function

    def stop_after_attempt(*_args, **_kwargs):
        return None

    def wait_random_exponential(*_args, **_kwargs):
        return None

    def retry_if_exception_type(*_args, **_kwargs):
        return None

    def before_sleep_log(*_args, **_kwargs):
        return None
import logging
from pathlib import Path

# 获取当前 llm_client.py 所在目录的上级（也就是 PJF_Baseline 根目录）
ROOT_DIR = Path(__file__).parent.parent
sys.path.append(str(ROOT_DIR))
from rag.io import write_chain_log, write_agent_log  # 引入全局函数

# 加载环境变量
load_dotenv(find_dotenv())

# 设置日志级别，减少不必要的输出
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("openai").setLevel(logging.WARNING)
logging.basicConfig(stream=sys.stderr, level=logging.INFO)
logger = logging.getLogger(__name__)
class LLMClient:
    """
    封装 vLLM/Qwen 的调用接口，支持异步查询。
    """

    def __init__(
        self,
        model_name: str = "Qwen/Qwen3.5-27B", # "Qwen/Qwen3-8B",  #Qwen/Qwen3.5-122B-A10B
        temperature: float = 0.7,
        max_tokens: int = 32768,
        enable_thinking: bool = True,  # 是否启用思考模式
    ):
        if ChatOpenAI is None or OpenAIEmbeddings is None:
            raise RuntimeError("LLM模式依赖未安装；离线模式不需要这些依赖")
        endpoint = os.getenv("MODELSCOPE_BASE_URL", "")
        access_key = os.getenv("MODELSCOPE_API_KEY", "")
        if not endpoint:
            raise ValueError("❌ MODELSCOPE_BASE_URL 未配置，请检查环境变量")
        if not access_key:
            raise ValueError("❌ MODELSCOPE_API_KEY 未配置，请检查环境变量")
        self.endpoint = endpoint
        self.access_key = access_key
        # 构造初始化参数
        client_options = {
            "base_url": endpoint,
            "model": model_name,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "api_key": access_key,
            "streaming": True,  # 启用流式输出
        }

        # 如果启用思考模式，则在请求体中添加额外参数
        if enable_thinking:
            client_options["extra_body"] = {"enable_thinking": True}
            
        self.llm = ChatOpenAI(**client_options)

        self.embedding_model = OpenAIEmbeddings(
            base_url=self.endpoint,
            api_key=self.access_key,
            model="BAAI/bge-large-zh-v1.5",  # 使用大模型进行中文嵌入
        )

    @retry(
        wait=wait_random_exponential(min=1, max=60), 
        stop=stop_after_attempt(3),
        before_sleep=before_sleep_log(logger, logging.INFO) # 重试前打印日志
    )
    async def query(
        self,
        messages,
    ) -> str:
        """
        调用 Qwen 模型生成文本（异步）
        """

        # response = await self.llm.ainvoke(messages)
        assembled_content = ""
        # 使用异步流式输出获取模型响应
        async for response_part in self.llm.astream(messages):
            if response_part.content:
                assembled_content += response_part.content
        
        return assembled_content

        # return response.content
    
    def encode_image(self, image_path):
        with open(image_path, "rb") as binary_image:
            payload = binary_image.read()
        image_data = base64.b64encode(payload).decode("utf-8")
        return f"data:image/{image_path.split('.')[-1]};base64,{image_data}"
    @retry(
        wait=wait_random_exponential(min=1, max=60), 
        stop=stop_after_attempt(3),
        before_sleep=before_sleep_log(logger, logging.INFO) # 重试前打印日志
    )
    def encode_text(self, texts: list[str]) -> list[list[float]]:
        return self.embedding_model.embed_documents(texts)
    def generate_response(self, messages):
        response = self.llm.invoke(messages)
        return response.content


class JobDefinitionAgent:
    """将固定的 JD 证据集转成带引用的岗位定义候选。

    此智能体不负责检索，也不判定事实真伪：调用方必须把检索得到的
    ``JobRecord`` 传入；RAG 层随后会按 evidence_id 和技能原文再次校验。
    """

    SYSTEM_PROMPT = """你是人岗匹配系统中的“岗位定义证据抽取智能体”。
你只能依据输入的 JD 证据工作，不能补充外部常识。每个结论都必须给出支撑它的
evidence_ids；证据不足时返回空数组。只输出一个 JSON 对象，不要 Markdown。

JSON 格式：
{
  "role_name": "岗位名称或空字符串",
  "required_skills": [{"name": "技能", "evidence_ids": ["jd_x"]}],
  "bonus_skills": [{"name": "技能", "evidence_ids": ["jd_x"]}],
  "core_responsibilities": [{"text": "简洁职责", "evidence_ids": ["jd_x"]}],
  "typical_scenarios": [{"text": "具体行业/业务应用场景", "evidence_ids": ["jd_x"]}]
}

规则：技能名称尽量采用 JD 原文中的技术名称；职责和场景只能概括证据中明确出现的
工作内容/行业，不能写“负责所有相关工作”等空泛句；每项最多引用 3 个证据。"""

    def __init__(self, client: Optional[LLMClient] = None):
        self.client = client or LLMClient()

    @staticmethod
    def build_evidence_payload(records: Iterable[Any], description_limit: int = 1200) -> list[dict[str, Any]]:
        """将 JobRecord 序列化为模型所需的最小证据，不引入 RAG 依赖。"""
        return [
            {
                "evidence_id": record.evidence_id,
                "title": record.title,
                "description": record.description[:description_limit],
                "source": {
                    "file": record.source_file,
                    "row": record.source_row,
                    "provider": record.provider,
                },
            }
            for record in records
        ]

    def build_messages(self, requirement: str, records: Iterable[Any]) -> list[Any]:
        evidence = self.build_evidence_payload(records)
        user_prompt = (
            f"用户岗位定义需求：{requirement}\n"
            f"可用 JD 证据（JSON）：\n{json.dumps(evidence, ensure_ascii=False)}"
        )
        return [SystemMessage(content=self.SYSTEM_PROMPT), HumanMessage(content=user_prompt)]

    def extract(self, requirement: str, records: Iterable[Any]) -> dict[str, Any] | None:
        """调用模型并容错解析 JSON；调用失败由 RAG 层回退到原文规则抽取。"""

        # 1. 调用大模型获取原始输出
        record_list = list(records)
        messages = self.build_messages(requirement, record_list)
        evidence = self.build_evidence_payload(record_list)

        print(f"🤖正在调用岗位定义智能体，处理 {len(record_list)} 条 JD 证据...")
        raw = self.client.generate_response(messages)
        print("📝正在写入岗位定义智能体日志...")
        write_agent_log(
            agent_name="extract_agent", 
            model_raw=raw
        )  # 写入 agent 日志

        # 2. 调用全局函数写入日志
        write_chain_log(
            agent_name="extract_agent",
            input_data={
                "user_prompt": {
                    "用户岗位定义需求": requirement,
                    "可用 JD 证据（JSON）": evidence
                }
            },
            model_raw=raw
        )

        return self.parse_json(raw)

    @staticmethod
    def parse_json(value: Any) -> dict[str, Any] | None:
        # 转为字符串并去除首尾空白
        raw_text = str(value).strip()

        # 找到 </think> 结束标记位置
        think_suffix = "</think>"
        think_pos = raw_text.find(think_suffix)
        if think_pos != -1:
            # 只取 </think> 后面的内容，丢弃前面所有思考过程
            text = raw_text[think_pos + len(think_suffix):].strip()
        else:
            # 无思考标签，使用全文
            text = raw_text

        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            payload = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None
        return payload if isinstance(payload, dict) else None


class SkillVerifierAgent:
    """只验证 JobDefinitionAgent 提出的技能，不检索、不生成新技能。"""

    SYSTEM_PROMPT = """你是人岗匹配系统中的“技能证据验证智能体”。
请仅依据给定 JD 证据，逐条核验候选技能；绝不能新增、改写或合并候选技能。
候选技能的证据引用必须是输入 JD 中存在的 evidence_id。

只输出 JSON：
{
  "verifications": [
    {
      "name": "与候选完全一致的技能名",
      "category": "required 或 bonus",
      "verdict": "supported / unsupported / insufficient",
      "semantic_confidence": 0.0,
      "evidence_ids": ["jd_x"],
      "evidence_snippets": [{"evidence_id":"jd_x", "snippet":"该JD中的原文句子"}],
      "reason": "不超过40字的证据判断理由"
    }
  ]
}

规则：只有 JD 明确要求、使用或描述某项技能时才能给 supported；无法从证据判断时给
insufficient；没有支持证据或候选与 JD 矛盾时给 unsupported。semantic_confidence 必须在
0 到 1 之间。每项最多 3 个 evidence_ids，且必须为每个 ID 返回一条可在对应 JD 描述
中逐字定位的 evidence_snippet。"""

    def __init__(self, client: Optional[LLMClient] = None):
        self.client = client or LLMClient()

    def build_messages(self, candidates: list[dict[str, Any]], records: Iterable[Any]) -> list[Any]:
        evidence = JobDefinitionAgent.build_evidence_payload(records)
        user_prompt = (
            f"待验证技能（JSON）：\n{json.dumps(candidates, ensure_ascii=False)}\n"
            f"可用 JD 证据（JSON）：\n{json.dumps(evidence, ensure_ascii=False)}"
        )
        return [SystemMessage(content=self.SYSTEM_PROMPT), HumanMessage(content=user_prompt)]

    def verify(self, candidates: list[dict[str, Any]], records: Iterable[Any]) -> dict[str, Any] | None:
        if not candidates:
            write_chain_log(
                agent_name="skill_verify_agent",
                input_data={
                    "user_prompt": {
                        "待验证技能（JSON）": [],
                        "可用 JD 证据（JSON）": {}
                    }
                },
                model_raw="None"
            )
            print("⚠️ 警告：无候选技能，技能验证智能体返回空结果")
            return {"verifications": []}

        record_list = list(records)
        messages = self.build_messages(candidates, record_list)
        evidence = JobDefinitionAgent.build_evidence_payload(record_list)

        print(f"🤖正在调用技能验证智能体，处理 {len(candidates)} 条候选技能和 {len(record_list)} 条 JD 证据...")
        raw = self.client.generate_response(messages)
        print("📝正在写入技能验证智能体日志...")
        write_agent_log(
            agent_name="skill_verify_agent", 
            model_raw=raw
        )  # 写入 agent 日志

        # 同一全局函数，区分agent名称
        write_chain_log(
            agent_name="skill_verify_agent",
            input_data={
                "user_prompt": {
                    "待验证技能（JSON）": candidates,
                    "可用 JD 证据（JSON）": evidence
                }
            },
            model_raw=raw
        )

        return JobDefinitionAgent.parse_json(raw)


class ClaimVerifierAgent:
    """验证职责和业务场景候选；不生成新结论，也不执行检索。"""

    SYSTEM_PROMPT = """你是人岗匹配系统中的“职责与场景证据验证智能体”。
只依据给定 JD 证据核验候选职责/场景，不能新增或改写候选。每个候选都必须独立判断。
只输出 JSON：
{
  "verifications": [
    {
      "kind": "responsibility 或 scenario",
      "text": "与候选完全一致的文本",
      "verdict": "supported / unsupported / insufficient",
      "semantic_confidence": 0.0,
      "evidence_ids": ["jd_x"],
      "evidence_snippets": [{"evidence_id":"jd_x", "snippet":"该JD中的原文句子"}],
      "reason": "不超过40字的判断理由"
    }
  ]
}
规则：JD 明确表达相同职责/场景才可给 supported；概念相近但不能支持完整结论时给
insufficient；每项最多引用 3 个输入中存在的 evidence_ids，且每个引用都必须配一条可在
对应 JD 描述中逐字定位的 evidence_snippet。"""

    def __init__(self, client: Optional[LLMClient] = None):
        self.client = client or LLMClient()

    def build_messages(self, candidates: list[dict[str, Any]], records: Iterable[Any]) -> list[Any]:
        evidence = JobDefinitionAgent.build_evidence_payload(records)
        user_prompt = (
            f"待验证职责/场景（JSON）：\n{json.dumps(candidates, ensure_ascii=False)}\n"
            f"可用 JD 证据（JSON）：\n{json.dumps(evidence, ensure_ascii=False)}"
        )
        return [SystemMessage(content=self.SYSTEM_PROMPT), HumanMessage(content=user_prompt)]

    def verify(self, candidates: list[dict[str, Any]], records: Iterable[Any]) -> dict[str, Any] | None:
        if not candidates:
            write_chain_log(
                agent_name="claim_verify_agent",
                input_data={
                    "user_prompt": {
                        "待验证职责/场景（JSON）": [],
                        "可用 JD 证据（JSON）": {}
                    }
                },
                model_raw="None"
            )
            print("⚠️ 警告：无候选职责/场景，职责与场景证据验证智能体返回空结果")
            return {"verifications": []}

        record_list = list(records)
        messages = self.build_messages(candidates, record_list)
        evidence = JobDefinitionAgent.build_evidence_payload(record_list)

        print(f"🤖正在调用职责与场景验证智能体，处理 {len(candidates)} 条候选职责/场景和 {len(record_list)} 条 JD 证据...")
        raw = self.client.generate_response(messages)
        print("📝正在写入职责与场景验证智能体日志...")
        write_agent_log(
            agent_name="claim_verify_agent", 
            model_raw=raw
        )  # 写入 agent 日志

        # 同一全局函数，区分agent名称
        write_chain_log(
            agent_name="claim_verify_agent",
            input_data={
                "user_prompt": {
                    "待验证职责/场景（JSON）": candidates,
                    "可用 JD 证据（JSON）": evidence
                }
            },
            model_raw=raw
        )

        return JobDefinitionAgent.parse_json(raw)


# 日志写入专用测试代码 
def test_agent_log_write():
    """测试三个智能体：JobDefinitionAgent / SkillVerifierAgent / ClaimVerifierAgent 日志写入能力"""
    from datetime import datetime

    # 伪造标准LLM返回内容
    mock_def_raw = """```json
{
  "role_name": "AI Agent应用工程师",
  "required_skills": [{"name": "Python", "evidence_ids": ["jd_001"]}],
  "bonus_skills": [],
  "core_responsibilities": [],
  "typical_scenarios": []
}
```"""

    mock_skill_raw = """```json
{
  "verifications": [
    {
      "name": "Python",
      "category": "required",
      "verdict": "supported",
      "semantic_confidence": 0.85,
      "evidence_ids": ["jd_001"],
      "evidence_snippets": [{"evidence_id":"jd_001", "snippet":"使用Python开发AI智能体"}],
      "reason": "JD明确要求Python开发智能体"
    }
  ]
}
```"""

    mock_claim_raw = """```json
{
  "verifications": [
    {
      "kind": "responsibility",
      "text": "负责AI Agent系统开发",
      "verdict": "supported",
      "semantic_confidence": 0.8,
      "evidence_ids": ["jd_001"],
      "evidence_snippets": [{"evidence_id":"jd_001", "snippet":"完成AI Agent整体设计与编码"}],
      "reason": "原文存在对应工作描述"
    }
  ]
}
```"""

    # 1、测试岗位抽取Agent日志
    print("===== 写入 JobDefinitionAgent 日志 =====")
    input_def_data = {"user_prompt": "提取AI Agent应用工程师岗位定义", "time": str(datetime.now())}
    write_chain_log(agent_name="extract_agent", input_data=input_def_data, model_raw=mock_def_raw)
    write_agent_log(agent_name="extract_agent", model_raw=mock_def_raw)

    # 2、测试技能校验Agent 正常日志 + 空候选分支日志
    print("===== 写入 SkillVerifierAgent 正常日志 =====")
    input_skill_data = {"user_prompt": "校验Python、LangChain相关技能可信度"}
    write_chain_log(agent_name="skill_verify_agent", input_data=input_skill_data, model_raw=mock_skill_raw)
    write_agent_log(agent_name="skill_verify_agent", model_raw=mock_skill_raw)

    print("===== 写入 SkillVerifierAgent 无候选技能空日志 =====")
    empty_skill_input = {"user_prompt": "无任何待校验技能，返回空数组"}
    write_chain_log(agent_name="skill_verify_agent", input_data=empty_skill_input, model_raw=None)

    # 3、测试职责场景校验Agent日志
    print("===== 写入 ClaimVerifierAgent 日志 =====")
    input_claim_data = {"user_prompt": "核验Agent开发相关工作职责真实性"}
    write_chain_log(agent_name="claim_verify_agent", input_data=input_claim_data, model_raw=mock_claim_raw)
    write_agent_log(agent_name="claim_verify_agent", model_raw=mock_claim_raw)

    print("\n✅ 全部日志写入调用执行完毕，请打开 chain_004.json 文件检查：")
    print("1. 文件是否新增5条日志记录")
    print("2. json整体格式无报错、不会出现脏数据")
    print("3. agent名称、时间、入参、清洗后的model_raw都正常存储")


# ✅ 测试用例（可在命令行运行：python llm_client.py）
if __name__ == "__main__":
    # 选项：True执行日志测试；False执行原始模型连通性测试
    RUN_LOG_TEST = True

    if RUN_LOG_TEST:
        test_agent_log_write()
    else:
        async def test():
            client = LLMClient()
            result = await client.query([HumanMessage(content="你好")])
            print("模型输出：", result)
        asyncio.run(test())
