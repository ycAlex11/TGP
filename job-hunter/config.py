import os
from dotenv import load_dotenv

load_dotenv()

# ========== 模型 & API 配置 ==========
# 深度求索（deepseek）配置先注释掉，改用 Gemini（请在 .env 中配置对应的 MODEL/API_KEY/BASE_URL）。
# MODEL_NAME = os.getenv("OPENAI_MODEL", "deepseek-chat")
# OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
# OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com")

MODEL_NAME = os.getenv("OPENAI_MODEL", "gemini")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "")  # 请填 Gemini 的基址（如走兼容接口）

# ========== 其他可调参数 ==========
TEMPERATURE = 0.3
SYSTEM_PROMPT = (
    "你是一个私人求助助手，主要是帮助我评估简历、自动检索投递。"
)
