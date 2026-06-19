"""
NL2SQL Agent：主路径用 create_sql_agent（LangChain 官方），失败时降级到自修复管道。
对外统一入口 run_question()，返回结构化结果供 Streamlit 展示。
"""
import re
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd
from langchain_community.agent_toolkits.sql.base import create_sql_agent
from langchain_community.agent_toolkits.sql.toolkit import SQLDatabaseToolkit

from config import get_config
from core.database import get_db, get_table_ddl
from core.self_repair import text2sql_with_repair, extract_sql, execute_sql
from prompts import AGENT_PREFIX, AGENT_FORMAT_INSTRUCTIONS, is_meta_question, infer_tables


@dataclass
class AgentResult:
    """Agent 统一返回结构"""
    success: bool
    answer: str = ""                       # 中文最终回答
    sql: str = ""                          # 提取出的 SQL（用于展示/可视化）
    df: Optional[pd.DataFrame] = None      # 结果 DataFrame（供可视化）
    steps: list = field(default_factory=list)  # 中间步骤（思考过程展示）
    error: str = ""
    used_fallback: bool = False            # 是否走了 fallback 管道


def _extract_sql_from_steps(intermediate_steps) -> Optional[str]:
    """从 agent 的 intermediate_steps 里提取最后一条执行的 SQL"""
    last_sql = None
    for action, observation in intermediate_steps:
        if getattr(action, "tool", "") == "sql_db_query":
            tool_input = action.tool_input
            if isinstance(tool_input, str):
                last_sql = tool_input.strip().strip('"').strip("'")
    return last_sql


def _build_agent(llm):
    """构建 create_sql_agent（中文 prompt，禁用 PythonREPL）"""
    db = get_db()
    toolkit = SQLDatabaseToolkit(db=db, llm=llm)
    return create_sql_agent(
        llm=llm,
        toolkit=toolkit,
        prefix=AGENT_PREFIX,
        format_instructions=AGENT_FORMAT_INSTRUCTIONS,
        agent_type="tool-calling",
        verbose=True,
        max_iterations=get_config().MAX_ITERATIONS,
        handle_parsing_errors=True,   # qwen tool calling 偶发解析错误时兜底
        max_execution_time=120,
    )


def run_question(question: str, llm) -> AgentResult:
    """
    主入口：自然语言 → 答案 + SQL + DataFrame。

    流程：
    1. 元问题前置拦截（不进 LLM）
    2. create_sql_agent 主路径
    3. 失败/无数据 → 降级到 text2sql_with_repair 自修复管道
    """
    # 1) 元问题拦截
    meta = is_meta_question(question)
    if meta:
        return AgentResult(success=True, answer=meta, steps=[{"phase": "元问题", "ok": True}])

    # 2) 主路径：create_sql_agent
    try:
        agent = _build_agent(llm)
        result = agent.invoke({"input": question})
        answer = result.get("output", "")
        sql = _extract_sql_from_steps(result.get("intermediate_steps", []))

        # 若提取到 SQL，重跑一次拿到干净 DataFrame（供可视化）
        df = None
        if sql:
            ok, df, _ = execute_sql(sql)
            if not ok:
                df = None

        if answer and (df is not None or sql):
            return AgentResult(
                success=True,
                answer=answer,
                sql=sql or "",
                df=df,
                steps=[{"phase": "agent 主路径", "ok": True}],
            )
        # agent 没产出可用结果 → 走 fallback
    except Exception as e:
        # 主路径异常 → fallback
        pass

    # 3) Fallback：自修复管道（聚焦相关表 schema，提升成功率）
    relevant = infer_tables(question)
    fb = text2sql_with_repair(question, llm, relevant_tables=relevant or None)
    return AgentResult(
        success=fb.success,
        answer=fb.answer or ("抱歉，未能生成有效查询。" + (f" 错误：{fb.error}" if fb.error else "")),
        sql=fb.sql,
        df=fb.df,
        steps=fb.steps,
        error=fb.error,
        used_fallback=True,
    )


if __name__ == "__main__":
    from core.llm import build_llm

    print("=== Agent 冒烟测试 ===\n")
    llm = build_llm()

    for q in [
        "近7天每日活跃用户数",
        "你是谁",
    ]:
        print(f"Q: {q}")
        r = run_question(q, llm)
        print(f"  成功: {r.success} | fallback: {r.used_fallback}")
        print(f"  SQL: {r.sql[:80] if r.sql else '(无)'}")
        if r.df is not None:
            print(f"  DataFrame: {r.df.shape}")
        print(f"  回答: {r.answer[:100]}\n")
