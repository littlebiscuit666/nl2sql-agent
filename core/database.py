"""
数据库连接：封装 LangChain SQLDatabase，连接腾讯云 MySQL。
- pool_pre_ping + pool_recycle 防止云数据库连接被断开
- 提供表清单与按表获取 DDL 的便捷方法
"""
from functools import lru_cache
from typing import Optional, List

from sqlalchemy import create_engine, text
from langchain_community.utilities import SQLDatabase

from config import get_config


@lru_cache()
def get_engine():
    """SQLAlchemy engine（带连接保活）"""
    cfg = get_config()
    return create_engine(
        cfg.db_uri,
        pool_pre_ping=True,     # 用前先 ping，避免拿到已断连接
        pool_recycle=1800,      # 30 分钟回收，匹配腾讯云 wait_timeout
        pool_size=5,
    )


@lru_cache()
def get_db() -> SQLDatabase:
    """LangChain SQLDatabase（agent 用）"""
    cfg = get_config()
    # 不限定 include_tables —— 让 agent 按需用 ListSQLDatabaseTool / InfoSQLDatabaseTool 探索
    return SQLDatabase(
        engine=get_engine(),
        schema=cfg.DB_NAME,
    )


def list_tables() -> List[str]:
    """列出所有表"""
    with get_engine().connect() as conn:
        rows = conn.execute(text("SHOW TABLES")).fetchall()
    return [r[0] for r in rows]


def get_table_ddl(table_name: str) -> str:
    """获取单表 DDL（DESCRIBE 格式）"""
    with get_engine().connect() as conn:
        rows = conn.execute(text(f"DESCRIBE `{table_name}`")).fetchall()
    lines = [f"{r[0]:<25} {r[1]}" for r in rows]
    return "\n".join(lines)


def ping() -> bool:
    """测试连接是否通畅（Streamlit 状态灯用）"""
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


if __name__ == "__main__":
    cfg = get_config()
    print(f"DB URI: {cfg.db_uri.replace(cfg.DB_PASSWORD, '***')}")
    print(f"连接测试: {'✅ 通' if ping() else '❌ 不通'}")

    tables = list_tables()
    print(f"\n共 {len(tables)} 张表：")
    for t in tables:
        print(f"  - {t}")

    # 抽一张表看 DDL
    print(f"\ndim_user_info DDL 预览：")
    print(get_table_ddl("dim_user_info"))
