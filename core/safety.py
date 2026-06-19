"""
SQL 安全检查：只允许只读查询（SELECT/SHOW/DESCRIBE/EXPLAIN/WITH）。
复用自 db_tools.py execute_sql 的白名单逻辑。
拦截 DML/DDL，防止 agent 误操作数据库。
"""
import re

# 允许的 SQL 语句前缀（只读）
READONLY_PREFIXES = ("SELECT", "SHOW", "DESCRIBE", "DESC", "EXPLAIN", "WITH")

# 危险关键词（即使在前缀里，也禁止裸写）
DANGEROUS_KEYWORDS = ("INSERT", "UPDATE", "DELETE", "DROP", "ALTER",
                       "TRUNCATE", "CREATE", "GRANT", "REPLACE", "MERGE")


def assert_readonly(sql: str) -> tuple[bool, str]:
    """
    检查 SQL 是否只读。
    Returns: (is_safe, reason)
    """
    if not sql or not sql.strip():
        return False, "SQL 为空"

    sql_stripped = sql.strip()

    # 去掉开头的注释和空白
    cleaned = re.sub(r"^\s*--.*$", "", sql_stripped, flags=re.MULTILINE).strip()

    # 检查是否以允许的前缀开头
    upper = cleaned.upper()
    if not upper.startswith(READONLY_PREFIXES):
        return False, f"只允许只读查询（{'/'.join(READONLY_PREFIXES)}），当前语句不是只读"

    # 检查是否含有危险关键词（防止 SQL 注入式的多语句）
    for kw in DANGEROUS_KEYWORDS:
        # 用单词边界匹配，避免误伤列名（如 delete_flag）
        if re.search(rf"\b{kw}\b", upper):
            return False, f"检测到危险操作关键词：{kw}"

    return True, "ok"
