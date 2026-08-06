import sys
from pathlib import Path
# 把项目根目录加入python检索路径
sys.path.insert(0, str(Path(__file__).parents[1]))

import logging
from app.services.mineru_client import MinerUClient
from app.config import settings

# 配置日志，方便查看完整执行流程
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("test_mineru")

def test_mineru_v4_connection():
    """测试 MinerU 云端接口连通性与PDF解析完整链路"""
    # 1. 校验密钥是否配置
    if not settings.mineru_api_key:
        logger.error("❌ 未配置 MinerU API_KEY，请先在配置文件填写密钥")
        return

    # 2. 选用一份公开可访问的PDF在线链接（永久可用测试PDF）
    # 标准英文简历PDF，外网可直接访问
    test_pdf_url = r"D:\BUAA\MyCodeFiles\python\挑战杯\PJF_Baseline\data\test_resumes\ai_engineer.pdf"

    logger.info("===== 开始 MinerU v4 接口测试 =====")
    logger.info(f"API地址：{MinerUClient._normalise_base_url(settings.mineru_base_url or '')}")
    logger.info(f"待解析文件地址：{test_pdf_url}")

    try:
        # 3. 实例化客户端
        with MinerUClient() as client:
            # 4. 调用完整解析流程
            md_content = client.extract(file_path=test_pdf_url, language="en")

        logger.info("✅ MinerU 云端解析成功！")
        logger.info("----- 提取的Markdown内容预览 -----")
        print(md_content[:800] + "..." if len(md_content) > 800 else md_content)
        logger.info("==================================")

    except Exception as e:
        logger.error(f"❌ MinerU 调用失败：{type(e).__name__}: {str(e)}", exc_info=True)

if __name__ == "__main__":
    test_mineru_v4_connection()