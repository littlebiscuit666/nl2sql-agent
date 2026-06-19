# 🔍 NL2SQL Agent — 自然语言查询数据库的智能助手

> 用一句话查数据库：**「近7天每日活跃用户数趋势」→ 自动生成 SQL → 执行 → 出错自修复 → 画成折线图**。全程本地大模型离线运行，基于 LangChain 构建。

![Python](https://img.shields.io/badge/Python-3.14-blue) ![LangChain](https://img.shields.io/badge/LangChain-1.x-green) ![Ollama](https://img.shields.io/badge/LLM-Ollama本地-orange) ![Streamlit](https://img.shields.io/badge/UI-Streamlit-red)

---

## ✨ 功能特性

| 能力 | 说明 |
|------|------|
| 🗣️ **自然语言查询** | 用中文提问，自动转为 MySQL 查询，无需懂 SQL |
| 🛠️ **LangChain 官方 Agent** | 基于 `create_sql_agent` + `SQLDatabaseToolkit`，自动探索表结构 |
| 🔧 **SQL 错误自修复** | 执行报错时自动分析错误并重写 SQL（最多 3 次回环，带防死循环） |
| 📊 **智能可视化** | 根据 DataFrame 结构自动选图：折线/柱状/饼图/漏斗/热力/散点 |
| 🛡️ **安全只读** | SELECT 白名单 + 危险关键词拦截，绝不执行写操作 |
| 🔌 **全本地离线** | Ollama 本地模型，无需 API Key，面试现场断网也能演示 |
| 💾 **双保险架构** | Agent 主路径失败时，自动降级到「场景路由 + 自修复」管道 |

---

## 🎬 演示场景

启动后在浏览器输入：

```
近7天每日活跃用户数趋势          → 折线图
各充值档位的付费用户占比         → 饼图
TOP5 充值金额最高的用户          → 柱状图
流失高风险用户有多少             → 数值
```

每次回答会展示：**中文结论 + 生成的 SQL + 结果表格 + 自动图表**。

---

## 🏗️ 架构

```
┌──────────────────────────────────────────────────────┐
│                   Streamlit Web UI                    │
│   侧边栏(模型选择/连接状态) · 对话 · SQL · 表 · 图     │
└────────────────────────┬─────────────────────────────┘
                         │ 自然语言问题
┌────────────────────────▼─────────────────────────────┐
│              run_question() 统一入口                  │
│   ① 元问题拦截（问候/问能力 → 直接答，省 token）       │
└────────────────────────┬─────────────────────────────┘
                         │
         ┌───────────────┴───────────────┐
         ▼                               ▼
┌─────────────────┐            ┌─────────────────────┐
│ 主路径(大模型)  │   失败/    │ Fallback(小模型友好) │
│ create_sql_agent│ ─无产出→   │ 场景路由→聚焦表       │
│ (tool calling)  │            │ + 自修复回环          │
└────────┬────────┘            └──────────┬──────────┘
         │                                │
         └────────────┬───────────────────┘
                      ▼
          ┌───────────────────────┐
          │  SQL 安全检查 (SELECT) │
          └───────────┬───────────┘
                      ▼
          ┌───────────────────────┐
          │  执行 → DataFrame      │
          └───────────┬───────────┘
                      ▼
          ┌───────────────────────┐
          │  自动选图 → Plotly 渲染│
          └───────────────────────┘
                      │
                      ▼
              腾讯云 MySQL（28 张表）
```

---

## 🚀 快速开始

### 1. 准备环境
```bash
cd nl2sql-agent
pip install -r requirements.txt
```

### 2. 拉取本地模型（任选其一）
```bash
ollama pull qwen2.5:3b        # 最快，推荐演示用
ollama pull qwen3:4b          # 支持 tool calling，Agent 主路径效果更好
```

### 3. 配置数据库连接
```bash
cp .env.example .env
# 编辑 .env 填入 DB_HOST/PORT/USER/PASSWORD/NAME
```

### 4. 启动
```bash
streamlit run app.py
# 浏览器打开 http://localhost:8501
```

---

## 🧠 核心设计亮点

### 1. 双保险架构（解决小模型 tool calling 不稳）
- **主路径**：`create_sql_agent`（LangChain 官方，大模型时表现最佳）
- **Fallback**：agent 无产出时，降级到「场景路由推断相关表 → 聚焦 schema → 单次生成 + 自修复」，对 3B 级小模型友好
- 实测：qwen2.5:3b 下 fallback 管道常见问题 **100% 成功**

### 2. SQL 错误自修复（核心卖点）
```
生成 SQL → 执行报错 → 把[原SQL + 错误信息 + 表DDL]喂给LLM → 重写 → 重试
                                  ↑ 带防死循环：SQL指纹去重 + max_retry=3
```

### 3. 场景路由表（text2sql 命中率最大杠杆）
把 11 个业务场景→表的映射注入 prompt，命中即聚焦 schema：
- 流失分析 → `model_churn_prediction`
- 付费转化 → `dwd_trade_order`
- 用户分群 → `model_cluster + ads_user_profile`
- ... 共 10 类

### 4. 智能可视化决策
纯规则法（确定性高、零延迟、演示不翻车）：
- 时间列+数值 → 折线
- 类别≤6+数值 → 饼图；≤15 → 柱状
- 含"漏斗/转化"关键词 → 漏斗图
- 数值方阵 → 相关性热力

### 5. 工程化细节
- 🔐 凭证进 `.env`，`.gitignore` 排除
- 🛡️ SQL 白名单只放行 `SELECT/SHOW/DESCRIBE/EXPLAIN/WITH`
- 🔁 `pool_pre_ping` 防腾讯云连接断开
- 📏 `num_ctx=8192` 扩展 Ollama 上下文（默认 2048 会截断 schema）

---

## 📁 项目结构

```
nl2sql-agent/
├── app.py                    # Streamlit 入口
├── config.py                 # .env 加载 + 连接串构造
├── core/
│   ├── llm.py                # ChatOllama 封装
│   ├── database.py           # SQLDatabase + 连接管理
│   ├── agent.py              # create_sql_agent + fallback 调度
│   ├── self_repair.py        # SQL 自修复回环
│   ├── visualize.py          # DataFrame → 智能选图
│   └── safety.py             # SELECT 白名单
├── prompts/
│   └── system_prompt.py      # 中文 prompt + 场景路由表
├── .env.example              # 配置模板
└── requirements.txt
```

---

## 📊 数据库（GameUserInsight 游戏用户画像系统）

腾讯云 MySQL，**28 张表**，覆盖完整数仓分层：

| 层 | 表（示例） | 用途 |
|----|-----------|------|
| `event_*` | login/battle/purchase | 原始埋点事件 |
| `dim_*` | user_info/item/level | 维度表 |
| `dwd_*` | trade_order/social_relation | 明细事实表 |
| `feature_*` | user_online | 计算特征宽表 |
| `model_*` | churn/cluster/payment | 模型预测结果 |
| `ads_*` | user_profile/daily_metrics | 应用层（画像/大盘） |

---

## 🤖 模型选择建议

| 模型 | 大小 | Agent 主路径 | Fallback | 推荐场景 |
|------|------|-------------|----------|---------|
| `qwen2.5:3b` | 1.9G | ⚠️ 偏弱 | ✅ 100% | 快速演示 |
| `qwen3:4b` | 2.5G | ✅ 良好 | ✅ | 推荐 |
| `qwen3.5:4b` | 3.4G | ✅ 优秀 | ✅ | 最佳效果 |

> 小模型（≤3B）tool calling 多步推理吃力，但本项目 fallback 管道对它们做了专门优化，3B 也能稳定出结果。

---

## 🔬 技术栈

- **Agent 框架**：LangChain 1.x（`create_sql_agent` / `SQLDatabaseToolkit`）
- **LLM**：Ollama（`langchain-ollama` 的 `ChatOllama`）
- **数据库**：SQLAlchemy 2.0 + pymysql（MySQL）
- **界面**：Streamlit
- **可视化**：Plotly

---

## 📝 License

MIT
