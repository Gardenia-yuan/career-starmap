import os
import sys
import base64
import asyncio
import json
import re
from typing import Any, Iterable
from langchain_openai import ChatOpenAI
from dotenv import load_dotenv, find_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from tenacity import (
    retry,
    stop_after_attempt,
    wait_random_exponential,
    retry_if_exception_type,
    before_sleep_log
)
import logging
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
        model_name: str = "Qwen/Qwen3-14B",  #Qwen/Qwen3.5-122B-A10B
        temperature: float = 0.7,
        max_tokens: int = 8192,
        enable_thinking: bool = True
    ):
        endpoint = os.getenv("OPENAI_API_BASE", "")
        access_key = os.getenv("OPENAI_API_KEY", "")
        if not endpoint:
            raise ValueError("❌ OPENAI_API_BASE 未配置，请检查环境变量")
        if not access_key:
            raise ValueError("❌ OPENAI_API_KEY 未配置，请检查环境变量")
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

    def __init__(self, client: Optional[OpeLLMClient] = None):
        if not client:
            self.client = LLMClient()  # 默认使用 Qwen3-14B
        else:
            self.client = client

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
        raw = self.client.generate_response(self.build_messages(requirement, records))
        print("原始模型输出：", raw)
        return self.parse_json(raw)

    @staticmethod
    def parse_json(value: Any) -> dict[str, Any] | None:
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(value).strip(), flags=re.I)
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            payload = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None
        return payload if isinstance(payload, dict) else None


# ✅ 测试用例（可在命令行运行：python llm_client.py）
if __name__ == "__main__":
    async def test():
        client = LLMClient(model_name="Qwen/Qwen3-14B")  #qwen3-8b
        result = await client.query([HumanMessage(content="你好")])
        print("模型输出：", result)

    asyncio.run(test())
