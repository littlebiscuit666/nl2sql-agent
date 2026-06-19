"""
全局配置：从 .env 加载数据库与 Ollama 配置，构造 MySQL 连接串。
密码含特殊字符（@）需 quote_plus 编码。
"""
import os
from functools import lru_cache
from urllib.parse import quote_plus
from dotenv import load_dotenv

# 加载 .env（项目根目录）
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))


class Config:
    # ---- MySQL ----
    DB_HOST: str = os.getenv("DB_HOST", "localhost")
    DB_PORT: int = int(os.getenv("DB_PORT", "3306"))
    DB_USER: str = os.getenv("DB_USER", "root")
    DB_PASSWORD: str = os.getenv("DB_PASSWORD", "")
    DB_NAME: str = os.getenv("DB_NAME", "userdraw")

    # ---- Ollama ----
    OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")

    # ---- Agent ----
    NUM_CTX: int = 8192           # Ollama 上下文窗口（默认 2048 太小）
    MAX_ITERATIONS: int = 8       # agent 最大工具调用轮次
    MAX_REPAIR_RETRY: int = 3     # 自修复最大重试
    QUERY_ROW_LIMIT: int = 100    # 结果展示行数上限

    @property
    def db_uri(self) -> str:
        """MySQL SQLAlchemy 连接串（pymysql 驱动，密码做 URL 编码）"""
        pwd = quote_plus(self.DB_PASSWORD)
        return (
            f"mysql+pymysql://{self.DB_USER}:{pwd}@{self.DB_HOST}:{self.DB_PORT}/"
            f"{self.DB_NAME}?charset=utf8mb4"
        )

    @property
    def db_config_dict(self) -> dict:
        """给 pymysql.connect 用的字典（兼容旧工具）"""
        return {
            "host": self.DB_HOST,
            "port": self.DB_PORT,
            "user": self.DB_USER,
            "password": self.DB_PASSWORD,
            "database": self.DB_NAME,
            "charset": "utf8mb4",
        }


@lru_cache()
def get_config() -> Config:
    return Config()


# 可选模型清单（供 Streamlit 侧边栏选择）
AVAILABLE_MODELS = [
    "qwen3.5:4b",        # 推荐：tools + thinking
    "qwen3:4b",          # 备选：tools
    "qwen2.5-coder:7b",  # SQL 更准但无 thinking
    "qwen2.5:3b",
]
