import os
import sys
import base64
import asyncio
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


# ✅ 测试用例（可在命令行运行：python llm_client.py）
if __name__ == "__main__":
    async def test():
        client = LLMClient(model_name="Qwen/Qwen3-14B")  #qwen3-8b
        result = await client.query([HumanMessage(content="你好")])
        print("模型输出：", result)

    asyncio.run(test())
