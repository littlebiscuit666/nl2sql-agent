"""
NL2SQL Agent — Streamlit Web 界面
自然语言 → SQL → 执行（出错自修复）→ 结果可视化，全程本地 Ollama。
"""
import streamlit as st
import pandas as pd
import plotly.io as pio

from config import get_config
from core.llm import build_llm, list_local_models
from core.database import ping, list_tables, get_table_ddl
from core.agent import run_question
from core.visualize import plot, decide_chart_type

# ============ 页面配置 ============
st.set_page_config(
    page_title="NL2SQL Agent",
    page_icon="🔍",
    layout="wide",
    initial_sidebar_state="expanded",
)

# 自定义样式（收紧间距、美化）
st.markdown("""
<style>
    .block-container {padding-top: 1.5rem; padding-bottom: 0;}
    .stChatMessage {padding: 0.5rem 1rem;}
    .big-font {font-size: 1.6rem; font-weight: 700; background: linear-gradient(90deg,#667eea,#764ba2);
               -webkit-background-clip: text; -webkit-text-fill-color: transparent;}
    .chip {display:inline-block; background:#f0f2f6; padding:4px 12px; border-radius:16px;
           margin:2px 4px; font-size:13px; cursor:pointer;}
</style>
""", unsafe_allow_html=True)


# ============ 缓存 LLM（按模型名）============
@st.cache_resource
def get_llm(model_name: str):
    return build_llm(model=model_name)


# ============ 侧边栏 ============
with st.sidebar:
    st.markdown("## 🔍 NL2SQL Agent")
    st.caption("自然语言查询游戏用户画像数据库")

    st.divider()

    # 模型选择
    local_models = list_local_models()
    default_models = ["qwen2.5:3b", "qwen3:4b", "qwen3.5:4b", "qwen2.5-coder:7b"]
    options = local_models if local_models else default_models
    cfg = get_config()
    default_idx = options.index(cfg.OLLAMA_MODEL) if cfg.OLLAMA_MODEL in options else 0
    selected_model = st.selectbox("🤖 本地模型", options, index=default_idx,
                                   help="qwen3/qwen3.5 支持 tool calling；3b 最快")

    # 数据库状态
    st.divider()
    st.markdown("#### 📊 数据库")
    if ping():
        tables = list_tables()
        st.success(f"✅ 已连接（{len(tables)} 张表）")
        with st.expander(f"查看 {len(tables)} 张表"):
            for t in tables:
                st.markdown(f"• `{t}`")
            picked = st.selectbox("查看某表结构", ["（选择）"] + tables)
            if picked != "（选择）":
                st.code(get_table_ddl(picked), language="text")
    else:
        st.error("❌ 数据库连接失败，请检查 .env")

    st.divider()
    st.caption("💡 提示：直接用中文提问，例如「近7天每日活跃用户数」")


# ============ 主区 ============
st.markdown('<p class="big-font">NL2SQL Agent</p>', unsafe_allow_html=True)
st.caption("🎮 GameUserInsight 游戏用户画像系统 · 自然语言 → SQL → 自修复 → 可视化 · 全本地离线运行")

# 示例问题 chips
st.markdown("#### 💡 试试这些问题（点击直接提问）")
EXAMPLE_QUESTIONS = [
    "近7天每日活跃用户数趋势",
    "各充值档位的付费用户占比",
    "TOP10 流失高风险用户是谁",
    "统计每个服务器的用户数",
]
cols = st.columns(len(EXAMPLE_QUESTIONS))
for col, q in zip(cols, EXAMPLE_QUESTIONS):
    if col.button(q, key=f"ex_{q}", use_container_width=True):
        st.session_state["pending_question"] = q

st.divider()

# ============ 对话状态 ============
if "messages" not in st.session_state:
    st.session_state.messages = []  # 每条: {"role":..., "content":..., "result": AgentResult}

# ============ 处理提问 ============
def handle_question(question: str):
    """处理一个问题并写入对话历史"""
    with st.chat_message("user"):
        st.markdown(question)
    st.session_state.messages.append({"role": "user", "content": question, "result": None})

    with st.chat_message("assistant"):
        with st.spinner("🤔 思考中（本地模型推理，请稍候）..."):
            llm = get_llm(selected_model)
            result = run_question(question, llm)

        # 最终回答
        st.markdown(result.answer or "（无回答）")

        # 标记是否走了 fallback
        if result.used_fallback:
            st.caption("⚠️ 主 Agent 失败，已降级到自修复管道")

        # SQL / 表格 / 图表 三联展示
        if result.sql:
            with st.expander("📝 生成的 SQL", expanded=True):
                st.code(result.sql, language="sql")

            tab_df, tab_chart = st.tabs(["📊 数据表格", "📈 可视化"])
            with tab_df:
                if result.df is not None and len(result.df) > 0:
                    st.caption(f"共 {len(result.df)} 行")
                    st.dataframe(result.df, use_container_width=True, height=300)
                elif result.df is not None:
                    st.info("查询结果为空（SQL 语法正确，但没匹配到数据——可能是字段值判断问题）")
                else:
                    st.info("（无数据返回）")
            with tab_chart:
                chart_type = decide_chart_type(result.df, question) if result.df is not None else "table"
                fig = plot(result.df, question=question)
                if fig:
                    st.caption(f"自动选择图表类型：**{chart_type}**")
                    st.plotly_chart(fig, use_container_width=True)
                else:
                    st.info(f"该数据结构（{chart_type}）更适合用表格展示")

        # 自修复过程（如果有）
        if result.steps and len(result.steps) > 1:
            with st.expander(f"🔧 执行过程（{len(result.steps)} 步）"):
                for i, step in enumerate(result.steps, 1):
                    phase = step.get("phase", "")
                    ok = step.get("ok", "")
                    err = step.get("error", "")
                    icon = "✅" if ok is True else ("❌" if ok is False else "👉")
                    st.markdown(f"{icon} **第{i}步 · {phase}**")
                    if step.get("sql"):
                        st.code(step["sql"], language="sql")
                    if err:
                        st.caption(f"错误：{err}")

        if result.error:
            st.error(f"最终错误：{result.error}")

    st.session_state.messages.append({"role": "assistant", "content": result.answer, "result": result})


# 回放历史对话
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        result = msg.get("result")
        if result and msg["role"] == "assistant":
            if result.sql:
                with st.expander("📝 SQL"):
                    st.code(result.sql, language="sql")

# 处理 pending（点击示例问题）
if "pending_question" in st.session_state:
    q = st.session_state.pop("pending_question")
    handle_question(q)

# 输入框
if user_input := st.chat_input("用自然语言问数据库相关问题..."):
    handle_question(user_input)
