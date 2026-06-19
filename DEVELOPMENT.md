# 🛠️ NL2SQL Agent — 开发文档

> 面向开发者/面试官的技术文档。读完能理清：环境搭建、代码架构、核心调用链、如何扩展、如何调试。

---

## 一、环境要求

| 组件 | 版本 | 说明 |
|------|------|------|
| Python | 3.10+（实测 3.14） | 3.14 较新，纯 Python 包无兼容问题 |
| Ollama | 任意版本 | 本地模型服务，默认 `localhost:11434` |
| MySQL | 5.7+ / 8.x | 项目用腾讯云 CDB，本地/自建均可 |

**推荐本地模型**（按效果排序）：
- `qwen3:4b` / `qwen3.5:4b` —— 支持 tool calling，Agent 主路径效果好
- `qwen2.5:3b` —— 最快，Fallback 管道 100% 可用
- `qwen2.5-coder:7b` —— SQL 生成质量高

---

## 二、安装与运行

```bash
# 1. 装依赖
cd nl2sql-agent
pip install -r requirements.txt

# 2. 拉模型
ollama pull qwen2.5:3b

# 3. 配置数据库（复制模板并编辑）
cp .env.example .env
# 填入 DB_HOST / DB_PORT / DB_USER / DB_PASSWORD / DB_NAME

# 4. 启动
streamlit run app.py
# → 浏览器打开 http://localhost:8501
```

**命令行冒烟测试**（不开界面）：
```bash
PYTHONPATH=. python3 -m core.database      # 测数据库连接 + 列表
PYTHONPATH=. python3 -m core.self_repair   # 测自修复管道
PYTHONPATH=. python3 -m core.visualize     # 测可视化决策（纯规则，不调 LLM）
```

---

## 三、配置说明（`.env`）

| 变量 | 必填 | 示例 | 说明 |
|------|------|------|------|
| `DB_HOST` | ✅ | `gz-cdb-xxx.sql.tencentcdb.com` | MySQL 主机 |
| `DB_PORT` | ✅ | `3306` | 端口 |
| `DB_USER` | ✅ | `root` | 用户名 |
| `DB_PASSWORD` | ✅ | `your_password` | 密码（含 `@` 会自动 URL 编码） |
| `DB_NAME` | ✅ | `userdraw` | 库名 |
| `OLLAMA_BASE_URL` | ❌ | `http://localhost:11434` | Ollama 地址 |
| `OLLAMA_MODEL` | ❌ | `qwen2.5:3b` | 默认模型（可在侧边栏切换） |

其他可调参数在 `config.py` 的 `Config` 类：`NUM_CTX=8192`、`MAX_ITERATIONS=8`、`MAX_REPAIR_RETRY=3`、`QUERY_ROW_LIMIT=100`。

---

## 四、代码架构

### 4.1 模块职责

```
nl2sql-agent/
├── app.py                    # Streamlit UI 层（用户交互）
├── config.py                 # 配置加载（.env → Config 单例）
├── prompts/
│   └── system_prompt.py      # 所有 Prompt + 场景路由表 + 元问题/表推断
├── core/
│   ├── llm.py                # ChatOllama 封装
│   ├── database.py           # SQLDatabase / engine / 表元信息
│   ├── agent.py              # ★ 统一入口 run_question() + 双保险调度
│   ├── self_repair.py        # ★ 自修复 text2sql 管道（fallback）
│   ├── visualize.py          # ★ DataFrame → 智能选图
│   └── safety.py             # SELECT 白名单
```

带 ★ 的是核心模块。

### 4.2 核心数据结构

**`AgentResult`（`core/agent.py`）—— 所有路径的统一返回：**
```python
@dataclass
class AgentResult:
    success: bool                  # 是否成功
    answer: str                    # 中文最终回答
    sql: str                       # 提取出的 SQL（展示用）
    df: Optional[pd.DataFrame]     # 结果数据（可视化用）
    steps: list                    # 中间步骤（思考过程展示）
    error: str                     # 错误信息
    used_fallback: bool            # 是否走了 fallback
```

UI 层只消费 `AgentResult`，不关心是 agent 还是 fallback 产出的——这就是统一入口的价值。

### 4.3 核心调用链

```
用户问题
   │
   ▼
app.py: handle_question()
   │
   ▼
agent.py: run_question(question, llm)
   │
   ├─① is_meta_question()  ──命中──▶ 直接返回预设回答
   │
   ├─② create_sql_agent (主路径)
   │     ├─ SQLDatabaseToolkit 探索 schema
   │     ├─ LLM 多轮 tool calling (list/schema/query)
   │     └─ 提取 SQL + 重执行拿 DataFrame
   │   │
   │   └─ 成功？─是─▶ 返回 AgentResult(success=True, used_fallback=False)
   │
   └─③ self_repair.text2sql_with_repair() (Fallback)
         ├─ infer_tables() 场景路由推断相关表
         ├─ 聚焦 schema（只给相关 3-5 张表 DDL）
         ├─ LLM 生成 SQL
         ├─ safety.assert_readonly() 安全检查
         ├─ execute_sql() 执行
         └─ 报错？─是─▶ SQL_FIX_PROMPT 修复（循环，防死循环）
            │
            └─▶ 返回 AgentResult(used_fallback=True)
   │
   ▼
app.py: 展示 answer + SQL + df 表格 + plot(df) 图表
```

---

## 五、核心模块详解

### 5.1 `core/agent.py` — 双保险调度

**关键函数：`run_question(question, llm) -> AgentResult`**

设计要点：
- **元问题前置拦截**：`is_meta_question()` 命中直接返回，省 token
- **主路径异常容错**：`try/except` 包裹 `agent.invoke`，任何异常都走 fallback
- **主路径「无效产出」判定**：即使没抛异常，但 `intermediate_steps` 里没有成功的 `sql_db_query`，也算失败
- **fallback 聚焦**：`infer_tables(question)` 推断相关表传给 self_repair

**如何从 agent 提取 SQL**：遍历 `intermediate_steps`，找最后一个 `tool == "sql_db_query"` 的 action，它的 `tool_input` 就是 SQL。

### 5.2 `core/self_repair.py` — 自修复管道

**关键函数：`text2sql_with_repair(question, llm, relevant_tables, max_retry=3) -> PipelineResult`**

三阶段：
1. **生成**：`TEXT2SQL_PROMPT`（schema + 问题）→ LLM → `extract_sql()` 提取
2. **执行**：`execute_sql()`（带 `safety.assert_readonly` 白名单）
3. **修复回环**：报错则 `SQL_FIX_PROMPT`（原 SQL + 错误 + schema）→ 重写 → 重试

**防死循环**：`_fingerprint(sql)` = 去注释 + 压空白 + 小写 + MD5。重复指纹直接停。

**`extract_sql()` 三级 fallback**：
1. ` ```sql ... ``` ` 代码块
2. ` ``` ... ``` ` 代码块（内容以 SELECT/WITH 开头）
3. 裸文本正则 `((?:SELECT|WITH)\b.*?)(?:;|$)`

### 5.3 `core/visualize.py` — 智能选图

**关键函数：**
- `decide_chart_type(df, question) -> ChartType`：决策
- `plot(df, chart_type, question) -> Optional[Figure]`：画图

**决策优先级**：
1. 问题关键词路由（「漏斗/转化」→ funnel，「趋势/每日」→ line）
2. 结构路由（时间+数值→line，类别+数值→pie/bar，纯数值→histogram，双数值→scatter，方阵→heatmap）
3. 兜底 → table（不画图，交给 `st.dataframe`）

**关键坑**：pandas 3.0 字符串列 dtype 是 `string` 不是 `object`，类别列判定用「非数值且非时间」反推，不能用 `dtype == object`。

### 5.4 `prompts/system_prompt.py` — Prompt 与路由

四个核心 Prompt：
- `AGENT_PREFIX`：create_sql_agent 的系统提示（中文五件套 + 场景路由表），保留 `{dialect}` 占位符
- `AGENT_FORMAT_INSTRUCTIONS`：ReAct 格式指令，保留 `{top_k}`
- `TEXT2SQL_PROMPT`：fallback 单次生成（强调「必须用真实表名」）
- `SQL_FIX_PROMPT`：修复指令

两个路由函数：
- `infer_tables(question)`：关键词 → 相关表（fallback 聚焦 schema 用）
- `is_meta_question(text)`：元问题 → 预设回答

**场景路由表 `SCENE_TABLE_MAP`**：10 类业务场景 → 表的映射，是 text2sql 命中率的关键。

---

## 六、扩展指南

### 6.1 换模型
改 `.env` 的 `OLLAMA_MODEL`，或在 Streamlit 侧边栏切换（无需重启）。模型需支持 tool calling 才能让 Agent 主路径生效（qwen3 系列 ✅，qwen2.5-coder ⚠️）。

### 6.2 换数据库
改 `.env` 的 `DB_*`。其他数据库改 `config.py` 的 `db_uri`：
```python
# PostgreSQL
f"postgresql+psycopg://{user}:{pwd}@{host}:{port}/{db}"
# SQLite
f"sqlite:///path/to/db.sqlite"
```
Prompt 里的 `{dialect}` 由 LangChain 自动填，无需手改。

### 6.3 加新业务场景（提升命中率）
在 `prompts/system_prompt.py` 的 `SCENE_TABLE_MAP` 加一行：
```python
"新场景关键词1|关键词2": ["相关表A", "相关表B"],
```
立即生效（fallback 会聚焦这些表）。

### 6.4 加新表
建表 + 填数据后，`core/database.py` 的 `list_tables()` 自动发现。若想让 agent 更懂新表，在 `AGENT_PREFIX` 的场景路由表里关联它。

### 6.5 加新图表类型
在 `core/visualize.py`：
1. `ChartType` 加类型
2. `decide_chart_type()` 加判定规则
3. `plot()` 加对应 `px.xxx()` 分支

### 6.6 接云端模型（GPT-4/GLM）
`core/llm.py` 加一个 `build_openai_llm()` 返回 `ChatOpenAI`，`run_question` 的 `llm` 参数传它即可。架构模型无关。

---

## 七、调试技巧

### 7.1 看 LLM 原始返回
```python
from core.llm import build_llm
llm = build_llm()
resp = llm.invoke("你的 prompt")
print(repr(resp.content))   # 看模型到底回了什么
```

### 7.2 看执行错误
```python
from core.self_repair import execute_sql
ok, df, err = execute_sql("SELECT ...")
print(ok, err)   # err 是 MySQL 原始报错
```

### 7.3 单独测 fallback（不跑 agent）
```python
from core.self_repair import text2sql_with_repair
from prompts import infer_tables
r = text2sql_with_repair("问题", llm, relevant_tables=infer_tables("问题"))
print(r.steps)   # 看完整修复过程
```

### 7.4 关闭 LangChain 日志噪音
测试时 grep 掉：`| grep -v -E "DeprecationWarning|langchain_community"`

### 7.5 Streamlit 热重载
默认开启文件监视，改代码自动 reload。若关了用 `--server.fileWatcherType auto`。

---

## 八、常见问题（FAQ）

**Q：Streamlit 启动报 `ModuleNotFoundError: config`？**
A：要从项目根目录运行，且设 `PYTHONPATH=.`。命令行测试模块用 `python3 -m core.xxx`。

**Q：LLM 生成的 SQL 用了 `your_table_name` 占位符？**
A：schema 没明确表名。`self_repair.py` 已在 schema 文本里加 `表名: xxx` 声明 + prompt 强调「禁止占位符」。

**Q：触发「检测到 SQL 重复，停止修复」？**
A：修复循环里 LLM 没真正改 SQL。常见原因：① schema 没给对（表名/字段不明）；② 第一次执行错误的根因没传给修复 prompt。看 `result.steps` 里的 error。

**Q：MySQL 连接报 `caching_sha2_password` 错？**
A：装 `cryptography`（已在 requirements）。

**Q：qwen2.5:3b 的 agent 主路径总是走 fallback？**
A：3B 模型 tool calling 多步推理吃力，属正常。主路径适合 qwen3:4b 及以上。Fallback 已对小模型优化，3B 也能稳定出结果。

**Q：可视化把折线误判成别的图？**
A：检查 `_is_time_column()`——数值列会被排除（避免 int 被当纳秒时间戳），只 object/string/datetime 列才判为时间。

---

## 九、测试

### 9.1 模块级（不依赖 LLM，秒级）
```bash
PYTHONPATH=. python3 -m core.visualize      # 可视化决策
PYTHONPATH=. python3 -m core.database       # 数据库连接
```

### 9.2 管道级（依赖 LLM，每问 5-15s）
```bash
PYTHONPATH=. python3 -m core.self_repair    # 自修复管道
PYTHONPATH=. python3 -m core.agent          # 完整 agent（含主路径）
```

### 9.3 推荐的 5 个回归问题
| 问题 | 期望命中 | 期望图表 |
|------|---------|---------|
| 近7天每日活跃用户数趋势 | ads_daily_metrics | 折线 |
| TOP5 充值金额最高的用户 | dim_user_info | 柱状 |
| 流失高风险用户有多少 | model_churn_prediction | 数值/表格 |
| 各登录渠道用户数 | event_login | 柱状 |
| 你是谁 | —（元问题） | 无 |

---

## 十、关键设计决策（ADR 精简版）

| 决策 | 选择 | 理由 |
|------|------|------|
| Agent 框架 | LangChain `create_sql_agent` | 官方组件、自动 schema 探索、面试认可 |
| 小模型适配 | 双保险（agent + fallback） | 单 agent 在 3B 失败率高，fallback 聚焦 schema 可靠 |
| schema 注入 | 场景路由聚焦（非全表） | 全表超 token 且干扰；聚焦命中率高 |
| 自修复 | 错误信息回传 + 指纹去重 | 让模型针对性修；防无限循环 |
| 可视化 | 规则法决策 | 确定性、零延迟、不翻车 |
| 安全 | SELECT 白名单 + 关键词拦截 | 防 DML/DDL；生产可加 SQL 解析器 |
| 凭证 | `.env` + quote_plus | 不落库；特殊字符安全 |

---

## 十一、后续路线图

- [ ] 量化评测集（50+ 问题，执行准确率指标）
- [ ] 向量检索做语义路由（替代规则，支持长尾）
- [ ] 多轮对话记忆（session_state + 历史压缩）
- [ ] LangGraph 重构（显式工作流，更可控）
- [ ] SQL 审计日志 + 慢查询保护
- [ ] 导出报告（Excel/PDF）

---

## 十二、目录文件速查

| 想改什么 | 看哪个文件 |
|---------|-----------|
| 界面布局 | `app.py` |
| 数据库连接 | `config.py` + `core/database.py` |
| 模型/温度/上下文 | `core/llm.py` + `config.py` |
| Agent 调度逻辑 | `core/agent.py` |
| SQL 生成/修复 prompt | `prompts/system_prompt.py` |
| 场景→表映射 | `prompts/system_prompt.py` 的 `SCENE_TABLE_MAP` |
| 自修复回环 | `core/self_repair.py` |
| 图表决策 | `core/visualize.py` |
| SQL 安全 | `core/safety.py` |
