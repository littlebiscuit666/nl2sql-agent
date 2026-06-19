"""
LLM 封装：ChatOllama（本地模型）+ num_ctx 扩展。
复用 text2sqlAgent 的 num_ctx=8192 决策（Ollama 默认 2048 会截断 schema）。
"""
from langchain_ollama import ChatOllama
from config import get_config


def build_llm(
    model: str | None = None,
    temperature: float = 0.0,
    num_ctx: int | None = None,
) -> ChatOllama:
    """
    构建 ChatOllama 实例。

    Args:
        model: 模型名（默认从 config 读）
        temperature: 0=确定性，SQL 生成建议用 0
        num_ctx: 上下文窗口，默认 8192（schema 大时需要）
    """
    cfg = get_config()
    return ChatOllama(
        model=model or cfg.OLLAMA_MODEL,
        base_url=cfg.OLLAMA_BASE_URL,
        temperature=temperature,
        num_ctx=num_ctx or cfg.NUM_CTX,
        # 停用 thinking 的流式开销（qwen3 系列支持 thinking，但 SQL 任务不需要）
    )


def list_local_models() -> list[str]:
    """列出本地 Ollama 已下载的模型（供侧边栏选择）"""
    import requests
    cfg = get_config()
    try:
        resp = requests.get(f"{cfg.OLLAMA_BASE_URL}/api/tags", timeout=3)
        if resp.ok:
            return [m["name"] for m in resp.json().get("models", [])]
    except Exception:
        pass
    return []
