"""
自动可视化：DataFrame → 智能选图 → plotly Figure。
规则法决策（确定性高、零延迟、演示不翻车），LLM 决策作为可选兜底。
参考 userdraw-agent/src/tools/visualization_tool.py 的图表类型。
"""
from typing import Optional, Literal
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

ChartType = Literal["line", "bar", "pie", "funnel", "heatmap", "scatter", "table", "histogram"]


def _is_time_column(series: pd.Series) -> bool:
    """判断是否时间列（数值列直接排除，避免 int 被当成纳秒时间戳误判）"""
    name = (series.name or "").lower()
    if any(k in name for k in ["time", "date", "day", "month"]):
        return True
    if pd.api.types.is_datetime64_any_dtype(series):
        return True
    if pd.api.types.is_numeric_dtype(series):
        return False   # 数值列不当时间列（我们库里时间都是 DATETIME，不是 unix int）
    # 只对 object/字符串列尝试解析
    try:
        pd.to_datetime(series.head(5), errors="raise")
        return True
    except Exception:
        return False


def decide_chart_type(df: pd.DataFrame, question: str = "") -> ChartType:
    """根据 DataFrame 结构 + 问题意图，决定画什么图"""
    if df is None or len(df) == 0 or len(df.columns) == 0:
        return "table"

    n_cols = len(df.columns)
    n_rows = len(df)
    question_lower = question.lower()

    # 2) 结构路由
    time_cols = [c for c in df.columns if _is_time_column(df[c])]
    num_cols = df.select_dtypes("number").columns.tolist()
    # 兼容 pandas 3.0：类别列 = 非数值且非时间的列（string/object dtype 都包含）
    cat_cols = [c for c in df.columns if c not in num_cols and c not in time_cols]

    # 1) 关键词路由（优先级最高）
    if any(k in question_lower for k in ["漏斗", "转化", "留存", "funnel", "路径"]):
        if cat_cols and num_cols:
            return "funnel"

    if any(k in question_lower for k in ["趋势", "变化", "走势", "每日", "每周", "每月", "trend"]):
        if time_cols:
            return "line"

    # 时序：时间 + 数值 → 折线
    if time_cols and num_cols:
        return "line"

    # 单数值列 + 无类别 → 直方图（分布）
    if len(num_cols) == 1 and not cat_cols and n_rows > 5:
        return "histogram"

    # 类别 + 数值
    if cat_cols and num_cols:
        first_cat_nunique = df[cat_cols[0]].nunique()
        if first_cat_nunique <= 6:
            return "pie"
        elif first_cat_nunique <= 15:
            return "bar"
        else:
            return "bar"   # 类别太多也用柱（取 Top）

    # 两个数值列 → 散点
    if len(num_cols) >= 2 and not time_cols:
        return "scatter"

    # 纯数值方阵 → 热力
    if n_cols >= 3 and len(num_cols) == n_cols and n_rows == n_cols:
        return "heatmap"

    return "table"


def plot(df: pd.DataFrame, chart_type: Optional[ChartType] = None,
         question: str = "") -> Optional[go.Figure]:
    """
    根据 df 画图。chart_type 为 None 时自动决策。
    返回 plotly Figure（Streamlit 用 st.plotly_chart 渲染），无法画图返回 None。
    """
    if df is None or len(df) == 0:
        return None

    ct = chart_type or decide_chart_type(df, question)

    try:
        if ct == "table":
            return None   # 表格由 Streamlit 的 st.dataframe 单独渲染

        num_cols = df.select_dtypes("number").columns.tolist()
        time_cols = [c for c in df.columns if _is_time_column(df[c])]
        cat_cols = [c for c in df.columns if c not in num_cols and c not in time_cols]

        if ct == "line" and time_cols and num_cols:
            x = time_cols[0]
            y = num_cols[0]
            return px.line(df, x=x, y=y, title=f"{y} 趋势", markers=True)

        if ct == "bar" and num_cols:
            x = cat_cols[0] if cat_cols else df.columns[0]
            y = num_cols[0]
            # 类别太多取 Top 15
            if df[x].nunique() > 15:
                df = df.nlargest(15, y)
            return px.bar(df, x=x, y=y, title=f"{y} 分布（{x}）")

        if ct == "pie" and cat_cols and num_cols:
            return px.pie(df, names=cat_cols[0], values=num_cols[0],
                          title=f"{num_cols[0]} 占比（{cat_cols[0]}）")

        if ct == "histogram" and num_cols:
            return px.histogram(df, x=num_cols[0], title=f"{num_cols[0]} 分布")

        if ct == "scatter" and len(num_cols) >= 2:
            return px.scatter(df, x=num_cols[0], y=num_cols[1], title="散点图")

        if ct == "funnel" and cat_cols and num_cols:
            d = df.sort_values(num_cols[0], ascending=False).head(8)
            return go.Figure(go.Funnel(
                y=d[cat_cols[0]].astype(str).tolist(),
                x=d[num_cols[0]].tolist(),
                textinfo="value+percent initial",
            )).update_layout(title="漏斗")

        if ct == "heatmap" and len(num_cols) >= 2:
            corr = df[num_cols].corr()
            return px.imshow(corr, title="相关性热力图", color_continuous_scale="RdBu",
                             range_color=[-1, 1], text_auto=".2f")

    except Exception as e:
        return None

    return None


if __name__ == "__main__":
    print("=== 可视化决策测试（纯规则，不依赖 LLM）===\n")

    # 时序 → 折线
    import pandas as pd
    df1 = pd.DataFrame({"date": pd.date_range("2026-06-01", periods=7),
                        "dau": [100, 120, 130, 125, 140, 160, 150]})
    print(f"时序数据 → {decide_chart_type(df1, '每日活跃')}")

    # 类别≤6 + 数值 → 饼
    df2 = pd.DataFrame({"档位": ["6元", "30元", "68元", "128元", "328元", "648元"],
                        "人数": [100, 200, 150, 80, 40, 20]})
    print(f"类别≤6数据 → {decide_chart_type(df2, '充值档位占比')}")

    # 类别≤15 + 数值 → 柱
    df3 = pd.DataFrame({"渠道": [f"ch{i}" for i in range(12)], "用户数": range(12)})
    print(f"类别≤15数据 → {decide_chart_type(df3, '渠道用户数')}")

    # 验证画图不报错
    for df, q in [(df1, "每日活跃"), (df2, "占比")]:
        fig = plot(df, question=q)
        print(f"  画图 {'✅成功' if fig else '❌失败'}: {type(fig).__name__ if fig else 'None'}")
