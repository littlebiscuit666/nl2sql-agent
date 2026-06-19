"""
自修复 text2sql 管道（独立可用，也是 agent 的 fallback）。
复用自 userdraw-agent/src/tools/sql_tools.py 的 _extract_sql + _try_fix_and_retry，改 MySQL。
复用 db_tools.py 的 SELECT 白名单做安全检查。

流程：自然语言 →(LLM)→ SQL →(执行)→ 报错则 →(LLM 修复)→ 重试（最多 N 次，防死循环）
"""
import re
import hashlib
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd
from sqlalchemy import text

from core.database import get_engine, get_table_ddl
from core.safety import assert_readonly
from prompts import TEXT2SQL_PROMPT, SQL_FIX_PROMPT


@dataclass
class PipelineResult:
    """自修复管道的返回结构"""
    success: bool
    sql: str = ""
    df: Optional[pd.DataFrame] = None
    answer: str = ""
    steps: list = field(default_factory=list)   # 修复过程 [{sql, ok, error}]
    error: str = ""


# ============ SQL 提取（三级 fallback，复用 sql_tools._extract_sql）============
def extract_sql(llm_output: str) -> str:
    """从 LLM 文本输出里提取 SQL"""
    out = llm_output.strip()

    # 1) ```sql ... ```
    m = re.search(r"```sql\s*(.*?)\s*```", out, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip().rstrip(";")

    # 2) ``` ... ```
    m = re.search(r"```\s*(.*?)\s*```", out, re.DOTALL)
    if m:
        candidate = m.group(1).strip()
        if candidate.upper().startswith(("SELECT", "WITH")):
            return candidate.rstrip(";")

    # 3) 裸文本：取 SELECT/WITH 起始到分号或末尾
    m = re.search(r"((?:SELECT|WITH)\b.*?)(?:;|$)", out, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip().rstrip(";")

    return out.rstrip(";")


# ============ SQL 执行（带 SELECT 白名单）============
def execute_sql(sql: str, limit: int = 100) -> tuple[bool, Optional[pd.DataFrame], str]:
    """
    执行 SQL。
    Returns: (success, df, error_msg)
    """
    # 安全检查
    ok, reason = assert_readonly(sql)
    if not ok:
        return False, None, f"安全拦截：{reason}"

    try:
        with get_engine().connect() as conn:
            df = pd.read_sql(text(sql), conn)
        # 限流展示
        truncated = len(df) > limit
        return True, df.head(limit), f"成功，共 {len(df)} 行" + ("（已截断展示）" if truncated else "")
    except Exception as e:
        return False, None, str(e)


# ============ SQL 规范化（用于去重，防死循环）============
def _fingerprint(sql: str) -> str:
    """SQL 指纹：去注释、去多余空白、小写化，用于检测重复"""
    s = re.sub(r"--.*?$", "", sql, flags=re.MULTILINE)   # 去行注释
    s = re.sub(r"\s+", " ", s).strip().lower()
    return hashlib.md5(s.encode()).hexdigest()


# ============ 完整自修复管道 ============
def text2sql_with_repair(
    question: str,
    llm,
    relevant_tables: Optional[list[str]] = None,
    max_retry: int = 3,
) -> PipelineResult:
    """
    自然语言 → SQL → 执行 → 报错自修复（核心 fallback 管道）。

    Args:
        question: 用户的自然语言问题
        llm: LangChain LLM 实例
        relevant_tables: 相关表（提供 DDL 作为上下文，命中场景路由表时传入）
        max_retry: 最大修复次数
    """
    result = PipelineResult(success=False)
    tried = set()   # 已尝试 SQL 指纹

    # 1) 准备 schema 上下文（相关表的 DDL，【必须明确表名】，否则 LLM 会编 your_table_name）
    if relevant_tables:
        schema_text = "\n\n".join(
            f"表名: {t}\n字段:\n{get_table_ddl(t)}\n(SQL 中 FROM 必须用这个真实表名)" for t in relevant_tables
        )
    else:
        # 没指定表，给核心表
        schema_text = "\n\n".join(
            f"表名: {t}\n字段:\n{get_table_ddl(t)}\n(SQL 中 FROM 必须用这个真实表名)"
            for t in ["ads_daily_metrics", "dim_user_info", "dwd_trade_order"]
        )

    # 2) 第一轮：生成 SQL
    prompt = TEXT2SQL_PROMPT.format(schema=schema_text, question=question)
    resp = llm.invoke(prompt)
    current_sql = extract_sql(resp.content if hasattr(resp, "content") else str(resp))
    result.steps.append({"phase": "生成", "sql": current_sql})

    # 3) 执行 + 修复循环
    for attempt in range(max_retry + 1):
        # 防死循环：重复 SQL 直接停
        fp = _fingerprint(current_sql)
        if fp in tried:
            result.error = "检测到 SQL 重复，停止修复（防死循环）"
            result.sql = current_sql   # 保留最后的 SQL 供展示
            return result
        tried.add(fp)

        # 执行
        ok, df, err = execute_sql(current_sql)
        result.steps.append({"phase": f"执行第{attempt+1}次", "sql": current_sql, "ok": ok, "error": err})

        if ok:
            result.success = True
            result.sql = current_sql
            result.df = df
            result.answer = f"查询成功，共返回 {len(df)} 行数据。"
            return result

        # 最后一轮不再修复
        if attempt == max_retry:
            result.error = f"经过 {max_retry} 次修复仍失败：{err}"
            result.sql = current_sql
            return result

        # 修复
        fix_prompt = SQL_FIX_PROMPT.format(
            sql=current_sql, error=err, schema=schema_text
        )
        resp = llm.invoke(fix_prompt)
        current_sql = extract_sql(resp.content if hasattr(resp, "content") else str(resp))
        result.steps.append({"phase": f"修复第{attempt+1}次", "sql": current_sql, "reason": err})

    result.sql = current_sql
    result.error = "达到最大重试次数"
    return result


if __name__ == "__main__":
    from core.llm import build_llm

    print("=== 自修复管道冒烟测试 ===\n")
    llm = build_llm()

    questions = [
        ("近7天每日活跃用户数", ["ads_daily_metrics"]),
        ("各充值档位的付费用户占比", ["dwd_trade_order"]),
    ]
    for q, tables in questions:
        print(f"Q: {q}")
        r = text2sql_with_repair(q, llm, relevant_tables=tables)
        print(f"  SQL: {r.sql}")
        print(f"  成功: {r.success}, 错误: {r.error}")
        if r.df is not None:
            print(f"  结果: {r.df.shape}")
        print(f"  步骤数: {len(r.steps)}\n")
