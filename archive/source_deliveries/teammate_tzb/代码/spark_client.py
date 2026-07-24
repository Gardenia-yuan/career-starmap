import os
import json
import requests
from datetime import datetime

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

# ============ 加载 .env 配置 ============
def load_env_file():
    code_dir = os.path.dirname(__file__)
    project_root = os.path.dirname(code_dir)
    env_path = os.path.join(project_root, ".env")
    print(f"🔍 加载配置文件: {env_path}")
    
    if os.path.exists(env_path) and load_dotenv is not None:
        load_dotenv(env_path)
        print(f"✅ 配置加载成功")
    else:
        if os.path.exists(env_path):
            with open(env_path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith('#') and '=' in line:
                        k, v = line.split('=', 1)
                        os.environ[k.strip()] = v.strip()
            print(f"✅ 配置加载成功")
        else:
            print(f"❌ 配置文件不存在")

load_env_file()

# ============ Spark Lite HTTP 客户端 ============
class SparkLLMClient:
    def __init__(self, api_password=None, app_id=None):
        """
        初始化 Spark Lite 客户端
        
        Args:
            api_password: APIPassword（从讯飞控制台获取）
            app_id: APPID（可选，Lite HTTP接口可能不需要，但保留兼容）
        """
        # 核心变化：只读取 APIPassword
        self.api_password = api_password or os.environ.get("XINGHUO_API_PASSWORD", "")
        self.app_id = app_id or os.environ.get("XINGHUO_APP_ID", "")
        
        # 只需检查 APIPassword 是否存在
        self.initialized = bool(self.api_password)
        
        # 打印密钥读取状态（用于调试）
        print(f"[LLM调试] APIPassword: {self.api_password[:8]}****" if self.api_password else "[LLM调试] APIPassword: ❌ 未找到")
        print(f"[LLM调试] APPID: {self.app_id[:4]}****" if self.app_id else "[LLM调试] APPID: 未使用")
        print(f"[LLM调试] 初始化状态: {'✅ 成功' if self.initialized else '❌ 失败（请检查 APIPassword）'}")

    def generate(self, prompt: str, text: str, max_tokens: int = 2048, temperature: float = 0.7) -> str:
        """
        调用 Spark Lite HTTP 接口生成回复
        
        Args:
            prompt: 系统提示词
            text: 用户输入文本
            max_tokens: 最大输出长度（Lite 最大 4096）
            temperature: 温度参数（0-1）
        
        Returns:
            str: 模型生成的回复文本
        """
        if not self.initialized:
            print("❌ 客户端未初始化，请检查 .env 中是否配置了 XINGHUO_API_PASSWORD")
            return ""
        
        try:
            # 1. 接口地址
            url = "https://spark-api-open.xf-yun.com/v1/chat/completions"
            
            # 2. 构建请求头 - 使用 Bearer Token 认证（核心修改点）
            headers = {
                "Authorization": f"Bearer {self.api_password}",
                "Content-Type": "application/json"
            }
            
            # 3. 构建请求体 - 标准 OpenAI 兼容格式
            messages = [
                {"role": "system", "content": prompt},
                {"role": "user", "content": text}
            ]
            
            data = {
                "model": "lite",          # 固定为 lite
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "top_p": 0.8
            }
            
            # 4. 打印调试信息
            print(f"📤 请求URL: {url}")
            print(f"📤 请求时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"📤 请求体: {json.dumps(data, ensure_ascii=False)[:200]}...")
            
            # 5. 发送请求
            response = requests.post(
                url,
                headers=headers,
                json=data,
                timeout=30
            )
            
            # 6. 处理响应
            if response.status_code == 200:
                result = response.json()
                
                # 解析标准格式响应
                choices = result.get("choices", [])
                if choices:
                    message = choices[0].get("message", {})
                    content = message.get("content", "")
                    if content:
                        return content.strip()
                    else:
                        print(f"⚠️ 响应中 content 为空: {result}")
                        return ""
                else:
                    print(f"⚠️ 响应中没有 choices 字段: {result}")
                    return ""
            else:
                print(f"❌ HTTP调用失败: {response.status_code}")
                print(f"❌ 响应体: {response.text}")
                return ""
                
        except requests.exceptions.Timeout:
            print("❌ 请求超时，请检查网络连接")
            return ""
        except requests.exceptions.RequestException as e:
            print(f"❌ 网络请求异常: {str(e)}")
            return ""
        except Exception as e:
            print(f"❌ 星火大模型调用失败: {str(e)}")
            import traceback
            traceback.print_exc()
            return ""


# ============ 便捷函数 ============
def create_spark_client(api_password=None, app_id=None):
    """创建星火客户端实例"""
    return SparkLLMClient(api_password, app_id)


def is_sparkai_available():
    """检查是否可用（兼容旧接口）"""
    try:
        import sparkai
        return True
    except ImportError:
        return False


# ============ 测试代码 ============
if __name__ == "__main__":
    # 创建客户端
    client = create_spark_client()
    
    if not client.initialized:
        print("\n❌ 请先配置 .env 文件中的 APIPassword")
        print("在 .env 中添加: XINGHUO_API_PASSWORD=你的APIPassword")
        exit(1)
    
    print("\n" + "="*50)
    print("🧪 开始测试星火 Lite 接口（Bearer Token 方式）")
    print("="*50 + "\n")
    
    response = client.generate(
        prompt="你是一个有帮助的助手，请用中文回答。",
        text="请介绍一下北京",
        max_tokens=200
    )
    
    if response:
        print("\n✅ 调用成功！")
        print(f"📝 回复内容:\n{response}")
    else:
        print("\n❌ 调用失败，请检查上面的错误信息")