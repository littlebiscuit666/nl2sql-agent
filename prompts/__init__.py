"""prompts 模块"""
from .system_prompt import (
    AGENT_PREFIX,
    AGENT_FORMAT_INSTRUCTIONS,
    TEXT2SQL_PROMPT,
    SQL_FIX_PROMPT,
    is_meta_question,
    infer_tables,
)
