"""Streamlit App: Sweden Avanza Passive Index Fund Portfolio, Emergency Buffer, DCA & Tax Simulator.
Upgrades:
- Removed "MVP" branding across page title, header, and CSV export filename.
- Added concise, per-fund guidance notes (一句话选基摘要) directly beneath each sidebar dropdown
  plus a quick-pick guide inside the sidebar expander.
- Dynamic weighted expected return: switching funds updates BOTH the gross weighted reference return
  (weighted_base_cagr) and net after-fee return (net_cagr), so fund swaps are visibly reflected.
"""

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from funds_config import CATEGORY_LABELS, FUND_CATEGORIES, FUNDS_CATALOG, RISK_PROFILES
from auth import render_logout_sidebar, require_login
from tax_engine import simulate_isk_vs_af

st.set_page_config(
    page_title="瑞典 Avanza 被动指数基金配置与税务模拟器",
    page_icon="📈",
    layout="wide",
)

CURRENT_YEAR = 2026


def apply_horizon_override(weights: dict, horizon_years: int) -> tuple[dict, bool]:
    """Enforce >= 50% bonds when investment horizon is <= 3 years."""
    w = weights.copy()
    if horizon_years > 3 or w["bonds"] >= 50:
        return w, False
    equity_keys = [k for k in FUND_CATEGORIES if k != "bonds"]
    equity_sum = sum(w[k] for k in equity_keys)
    target_equity = 50.0
    if equity_sum > 0:
        for k in equity_keys:
            w[k] = round(w[k] / equity_sum * target_equity, 1)
    w["bonds"] = 50.0
    drift = 100.0 - sum(w.values())
    w["global"] = round(w["global"] + drift, 1)
    return w, True


@st.cache_data(ttl=86400, show_spinner=False)
def generate_synthetic_nav(
    fund_name: str, base_cagr: float, vol: float, years: int, seed_offset: int
) -> pd.Series:
    """Deterministic illustrative monthly path (normalized to 100) for offline demo."""
    rng = np.random.default_rng(42 + seed_offset + len(fund_name))
    months = years * 12
    dates = pd.date_range(end=pd.Timestamp.today().normalize(), periods=months + 1, freq="ME")
    dt = 1.0 / 12.0
    mu = base_cagr - 0.5 * vol * vol
    shocks = rng.normal(0.0, 1.0, size=months)
    log_rets = mu * dt + vol * np.sqrt(dt) * shocks
    nav = np.empty(months + 1)
    nav[0] = 100.0
    for i in range(1, months + 1):
        nav[i] = nav[i - 1] * np.exp(log_rets[i - 1])
    return pd.Series(nav, index=dates, name=fund_name)


@st.cache_data(ttl=86400, show_spinner=False)
def fetch_live_or_fallback_nav(fund: dict, years: int, use_live: bool, seed_idx: int) -> tuple[pd.Series, str]:
    """Optionally fetch real proxy ETF history via yfinance; fall back cleanly offline."""
    if use_live:
        try:
            import yfinance as yf

            ticker = fund["proxy_ticker"]
            hist = yf.download(ticker, period=f"{years}y", interval="1mo", progress=False)
            if not hist.empty and "Close" in hist:
                close = hist["Close"].squeeze().dropna()
                if len(close) >= 6:
                    norm = (close / close.iloc[0]) * 100.0
                    norm.name = fund["name"]
                    return norm, f"实时代理 ETF ({ticker})"
        except Exception:
            pass
    series = generate_synthetic_nav(fund["name"], fund["base_cagr"], fund["vol"], years, seed_idx)
    return series, f"模拟基准走势 (代理 {fund['proxy_ticker']})"


# ---------------- Authentication Gate ----------------
current_user = require_login()

# ---------------- Sidebar Controls ----------------
render_logout_sidebar(current_user)
st.sidebar.header("⚙️ 组合与税务参数")

risk_level = st.sidebar.slider("1. 风险偏好等级 (1–5)", min_value=1, max_value=5, value=5, step=1)
profile = RISK_PROFILES[risk_level]
st.sidebar.caption(f"当前模型：**{profile['name']}**")

horizon_options = [1, 2, 3, 5, 7, 10, 15, 20]
horizon_years = st.sidebar.select_slider("2. 投资年限 (年)", options=horizon_options, value=10)

total_cash_sek = st.sidebar.number_input(
    "3. 当前可用于规划的总资金 (SEK)",
    min_value=50_000,
    max_value=10_000_000,
    value=1_000_000,
    step=50_000,
    format="%d",
)

# --- Emergency Buffer (应急备用金) ---
st.sidebar.markdown("---")
st.sidebar.subheader("🛡️ 应急备用金 (Buffert)")
enable_buffer = st.sidebar.checkbox("先划出应急备用金（建议隔离在有存款保险的活期账户）", value=True)
if enable_buffer:
    buffer_mode = st.sidebar.radio("设定方式", ["按月固定支出计算", "直接输入金额 (SEK)"], horizontal=True)
    if buffer_mode == "按月固定支出计算":
        monthly_expense = st.sidebar.number_input("家庭每月固定支出 (SEK)", min_value=5_000, max_value=200_000, value=25_000, step=1_000)
        buffer_months = st.sidebar.slider("备用金覆盖月数", min_value=1, max_value=12, value=4, step=1)
        emergency_buffer_sek = min(monthly_expense * buffer_months, total_cash_sek)
    else:
        emergency_buffer_sek = st.sidebar.number_input(
            "应急备用金金额 (SEK)",
            min_value=0,
            max_value=int(total_cash_sek),
            value=min(100_000, int(total_cash_sek)),
            step=10_000,
        )
else:
    emergency_buffer_sek = 0

amount_sek = max(0, total_cash_sek - emergency_buffer_sek)

# --- Recurring DCA (定投) ---
st.sidebar.markdown("---")
st.sidebar.subheader("🔁 定投计划 (Månadssparande)")
dca_freq_label = st.sidebar.radio("定投频率", ["不定投", "每月定投", "每季度定投"], index=1, horizontal=True)
if dca_freq_label == "不定投":
    dca_frequency = "monthly"
    dca_amount_sek = 0
elif dca_freq_label == "每月定投":
    dca_frequency = "monthly"
    dca_amount_sek = st.sidebar.number_input("每月定投金额 (SEK)", min_value=500, max_value=200_000, value=5_000, step=500)
else:
    dca_frequency = "quarterly"
    dca_amount_sek = st.sidebar.number_input("每季度定投金额 (SEK)", min_value=1_500, max_value=600_000, value=15_000, step=1_500)

st.sidebar.markdown("---")
use_isk_allowance = st.sidebar.checkbox(
    "计入个人 300,000 SEK ISK 免税额",
    value=True,
    help="2026 年起每人合计 ISK+KF+PEPP 前 300,000 SEK 资本基数免税。",
)

use_live_data = st.sidebar.checkbox(
    "尝试拉取 Yahoo Finance 实时代理 ETF 走势",
    value=False,
    help="勾选后将尝试通过 yfinance 拉取对应基准 ETF 的历史月度走势，失败则自动回退到离线模拟基准。",
)

active_weights, override_triggered = apply_horizon_override(profile["weights"], horizon_years)

st.sidebar.markdown("---")
st.sidebar.subheader("4. 自由选择基金 (6大类共30只，0%自动禁用)")
with st.sidebar.expander("💡 选基小贴士：同类基金怎么选？", expanded=False):
    st.markdown(
        """
        同类基金追踪相近指数，长期收益高度趋同，建议按以下顺序决定：
        1. **默认省心**：直接选 `#1`（人气最高、费率极低）。
        2. **追求极致覆盖**：瑞典选 `PLUS Allabolag Sverige Index`（全市场）；全球选 `Storebrand Global All Countries`（含新兴市场）。
        3. **关注费率**：优先选择年总费用率低于 `0.25%` 的指数基金。
        """
    )

selected_funds = {}
for cat in FUND_CATEGORIES:
    w = active_weights[cat]
    is_disabled = w <= 0
    options = FUNDS_CATALOG[cat]
    labels = [
        f"#{f['popularity_rank']} {f['name']} ({f['total_avgift']:.2f}%)"
        for f in options
    ]
    label_title = f"{CATEGORY_LABELS[cat]} — {w:.0f}%"
    if is_disabled:
        label_title += " (当前配置为 0%，已禁用)"
    idx = st.sidebar.selectbox(
        label_title,
        options=range(len(options)),
        format_func=lambda i, lbls=labels: lbls[i],
        index=0,
        disabled=is_disabled,
        key=f"fund_{cat}",
    )
    chosen = options[idx]
    selected_funds[cat] = chosen
    if not is_disabled:
        st.sidebar.caption(f"↳ {chosen['note']} · 约 {chosen['inception_year']} 年成立")

# ---------------- Core Calculations ----------------
weighted_fee_pct = sum(
    (active_weights[cat] / 100.0) * selected_funds[cat]["total_avgift"] for cat in FUND_CATEGORIES
)
weighted_base_cagr = sum(
    (active_weights[cat] / 100.0) * selected_funds[cat]["base_cagr"] for cat in FUND_CATEGORIES
)
annual_fee_sek = amount_sek * (weighted_fee_pct / 100.0)

tax_res = simulate_isk_vs_af(
    principal_sek=amount_sek,
    horizon_years=horizon_years,
    gross_cagr=weighted_base_cagr,
    weighted_fee_pct=weighted_fee_pct,
    use_isk_allowance=use_isk_allowance,
    dca_amount_sek=dca_amount_sek,
    dca_frequency=dca_frequency,
)

# ---------------- Main Dashboard ----------------
st.title("📈 瑞典 Avanza 被动指数基金配置与税务模拟器")
st.markdown(
    "面向瑞典订阅用户的标准化模型组合工具：**应急备用金隔离 + 每月/每季度定投复利模拟 + ISK/AF 税务对比 + 30 只基金官方直达链接。**"
)

with st.expander("📖 工具核心理念声明：为什么只关注宽基指数基金？（附巴菲特理论支持）", expanded=False):
    st.markdown(
        """
        **本工具只覆盖宽基被动指数基金与低成本固收/债券基金，坚决排除以下三类标的：**
        - ❌ **个股（Individual Stocks）**：不试图预测单一公司的兴衰，避免非系统性风险与择时情绪。
        - ❌ **行业/主题板块基金（Sector / Thematic Funds）**：不追逐短期热点赛道，避免“高估值接盘”与风格轮动损耗。
        - ❌ **高费率主动管理基金（Active Funds）**：不支付高昂的管理费去博弈“能否跑赢市场”。

        **理论支持 —— 沃伦·巴菲特（Warren Buffett）的长期建议：**
        - 巴菲特在 **2013 年伯克希尔·哈撒韦致股东信** 中明确写道，对于非专业投资者，他为自己遗产信托留下的建议是：**90% 投入极低费率的标普 500 指数基金，10% 投入短期政府债券**。
        """
    )

# Emergency Buffer & Investable Split Banner
b1, b2, b3 = st.columns(3)
b1.metric("总规划资金 (SEK)", f"{total_cash_sek:,.0f} SEK")
b2.metric(
    "🛡️ 应急备用金 (不入市)",
    f"{emergency_buffer_sek:,.0f} SEK",
    "建议存 Sparkonto (存款保险)",
    delta_color="off",
)
b3.metric(
    "🚀 实际可投资本金",
    f"{amount_sek:,.0f} SEK",
    f"定投：{dca_freq_label} {dca_amount_sek:,.0f} SEK" if dca_amount_sek > 0 else "无定期定投",
)

if amount_sek == 0:
    st.error("当前应急备用金已占用全部总资金，实际可投资本金为 0 SEK。请调低备用金或提高总资金后再查看基金配置。")
    st.stop()

if override_triggered:
    st.warning(
        f"⚠️ **短期风控规则已触发**：您选择的投资年限为 **{horizon_years} 年 (≤ 3年)**，"
        "系统已自动将债券/固收权重提升至 **50%**，权益资产按原比例缩放，以降低短期大幅回撤风险。"
    )

if active_weights.get("global", 0) > 0 and active_weights.get("usa", 0) > 0:
    st.info(
        "ℹ️ **美股权重重叠提示**：全球宽基指数基金（如 *Avanza Global*）本身已包含约 **72%** 的美国股票。"
        "同时配置「全球 + 美国」会进一步提高美股集中度，请确认这符合你的预期。"
    )

# KPI Row
st.markdown("---")
k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("加权年总费用率", f"{weighted_fee_pct:.3f}%", f"{annual_fee_sek:,.0f} SEK/年(首年)")
k2.metric(
    "所选组合参考年化收益",
    f"{weighted_base_cagr*100:.2f}%",
    f"扣费后 {tax_res['net_cagr']*100:.2f}%",
    help="按你当前选中的各基金基准年化收益率（base_cagr）加权计算，更换不同费率或不同风格的基金时会实时更新。",
)
k3.metric("历史最佳单年", f"+{profile['best_1y']*100:.0f}%", "单年参考峰值")
k4.metric("历史最大回撤警示", f"{profile['max_dd']*100:.0f}%", f"最差单年 {profile['worst_1y']*100:.0f}%", delta_color="inverse")
k5.metric(
    "税后更优账户",
    tax_res["better_account"],
    f"多赚约 {tax_res['advantage_sek']:,.0f} SEK",
)

# ---------------- Chart Row 1: Allocation + Active Funds Historical Trend ----------------
st.markdown("---")
col_pie, col_nav = st.columns([1, 2])

with col_pie:
    st.subheader("🎯 资产配置比例 (合计 100%)")
    alloc_rows = [
        {"类别": CATEGORY_LABELS[c], "权重 (%)": active_weights[c], "金额 (SEK)": amount_sek * active_weights[c] / 100.0}
        for c in FUND_CATEGORIES
        if active_weights[c] > 0
    ]
    df_alloc = pd.DataFrame(alloc_rows)
    fig_pie = px.pie(
        df_alloc,
        values="权重 (%)",
        names="类别",
        hole=0.45,
        hover_data=["金额 (SEK)"],
    )
    fig_pie.update_layout(margin=dict(t=20, b=20, l=10, r=10), height=380)
    st.plotly_chart(fig_pie, use_container_width=True)

with col_nav:
    st.subheader(f"📊 所选基金过去 {horizon_years} 年对比走势 (归一化 = 100)")
    fig_nav = go.Figure()
    data_sources = set()
    proxy_disclosures = []
    for i, cat in enumerate(FUND_CATEGORIES):
        if active_weights[cat] <= 0:
            continue
        fund = selected_funds[cat]
        fund_age = max(0, CURRENT_YEAR - fund.get("inception_year", CURRENT_YEAR))
        is_younger = fund_age < horizon_years
        nav_series, src_label = fetch_live_or_fallback_nav(fund, horizon_years, use_live_data, seed_idx=i * 10)
        data_sources.add(src_label)
        if is_younger:
            legend_name = f"{fund['name']} ({active_weights[cat]:.0f}%)* [代理: {fund['proxy_ticker']}]"
            proxy_disclosures.append(
                f"**{fund['name']}**（约 {fund['inception_year']} 年成立，不足 {horizon_years} 年，曲线使用 `{fund['proxy_ticker']}` 基准代理补全）"
            )
        else:
            legend_name = f"{fund['name']} ({active_weights[cat]:.0f}%)"
        fig_nav.add_trace(
            go.Scatter(
                x=nav_series.index,
                y=nav_series.values,
                mode="lines",
                name=legend_name,
            )
        )
    fig_nav.update_layout(
        yaxis_title="归一化净值 (起点=100)",
        xaxis_title="日期",
        legend=dict(orientation="h", yanchor="bottom", y=-0.35),
        margin=dict(t=20, b=50, l=10, r=10),
        height=390,
    )
    st.plotly_chart(fig_nav, use_container_width=True)
    if proxy_disclosures:
        st.caption("⚠️ **基准代理说明**：" + "；".join(proxy_disclosures) + "。此处理不影响右侧/下方税务与复利计算。")
    else:
        st.caption(f"数据来源：{', '.join(sorted(data_sources))}。")

# ---------------- Chart Row 2: Horizon Growth & ISK vs AF Tax Comparison ----------------
st.markdown("---")
st.subheader(f"💰 {horizon_years} 年复利增长轨迹（含定投本金）：累计投入 vs. 税前 vs. ISK vs. AF")

df_traj = tax_res["df_trajectory"]
fig_tax = go.Figure()
fig_tax.add_trace(
    go.Scatter(x=df_traj["Year"], y=df_traj["Total_Contributed"], mode="lines", name="累计投入本金 (SEK)", line=dict(dash="dot", color="gray"))
)
fig_tax.add_trace(
    go.Scatter(x=df_traj["Year"], y=df_traj["Pre_Tax_Growth"], mode="lines+markers", name="扣费后税前资产 (SEK)", line=dict(dash="dash"))
)
fig_tax.add_trace(
    go.Scatter(x=df_traj["Year"], y=df_traj["ISK_Net"], mode="lines+markers", name="ISK 税后净资产 (SEK)")
)
fig_tax.add_trace(
    go.Scatter(x=df_traj["Year"], y=df_traj["AF_Net_If_Sold"], mode="lines+markers", name="AF 当年卖出税后净资产 (SEK)")
)
fig_tax.update_layout(
    xaxis_title="持有年限 (年)",
    yaxis_title="资产金额 (SEK)",
    hovermode="x unified",
    height=380,
    margin=dict(t=20, b=20, l=10, r=10),
)
st.plotly_chart(fig_tax, use_container_width=True)

t1, t2, t3 = st.columns(3)
t1.info(
    f"**ISK 账户 ({horizon_years} 年)**\n\n"
    f"- 累计投入本金：**{tax_res['total_contributed']:,.0f} SEK**\n"
    f"- 累计缴税：**{tax_res['isk_total_tax']:,.0f} SEK**\n"
    f"- 期末到手：**{tax_res['isk_final_net']:,.0f} SEK**"
)
t2.info(
    f"**AF 账户 ({horizon_years} 年)**\n\n"
    f"- 累计基金持仓税 (0.12%/年)：**{tax_res['af_annual_tax']:,.0f} SEK**\n"
    f"- 期末卖出资本利得税 (30%)：**{tax_res['af_exit_tax']:,.0f} SEK**\n"
    f"- 期末到手：**{tax_res['af_final_net']:,.0f} SEK**"
)
t3.success(
    f"**结论对比**\n\n"
    f"- 推荐账户：**{tax_res['better_account']}**\n"
    f"- 预计税后多赚：**{tax_res['advantage_sek']:,.0f} SEK**\n"
    f"- 税率依据：2027 年 ISK 1.164%（前 300k 免税）"
)

# ---------------- Allocation Detail & Export to Avanza ----------------
st.markdown("---")
st.subheader("🛒 购买清单与定投拆分（官方直达 Avanza 基金页）")

buy_rows = []
for cat in FUND_CATEGORIES:
    w = active_weights[cat]
    if w <= 0:
        continue
    f = selected_funds[cat]
    alloc_sek = round(amount_sek * w / 100.0)
    dca_alloc = round(dca_amount_sek * w / 100.0)
    buy_rows.append(
        {
            "资产类别": CATEGORY_LABELS[cat],
            "流行度排名": f"#{f['popularity_rank']}",
            "Avanza 基金名称": f["name"],
            "特点摘要": f["note"],
            "目标权重 (%)": w,
            "首笔买入 (SEK)": alloc_sek,
            f"{dca_freq_label} (SEK)": dca_alloc,
            "年总费用 (%)": f["total_avgift"],
            "Avanza 直达链接": f["avanza_url"],
        }
    )

df_buy = pd.DataFrame(buy_rows)

st.dataframe(
    df_buy,
    use_container_width=True,
    hide_index=True,
    column_config={
        "Avanza 直达链接": st.column_config.LinkColumn(
            "Avanza 直达",
            display_text="直达基金详情页 ↗",
        ),
        "首笔买入 (SEK)": st.column_config.NumberColumn(format="%d SEK"),
        f"{dca_freq_label} (SEK)": st.column_config.NumberColumn(format="%d SEK"),
    },
)

csv_bytes = df_buy.to_csv(index=False).encode("utf-8-sig")

checklist_lines = [
    f"### Avanza 下单清单（{profile['name']} | {horizon_years}年）",
    f"- 总资金：{total_cash_sek:,.0f} SEK | 应急备用金：{emergency_buffer_sek:,.0f} SEK | 可投资本金：{amount_sek:,.0f} SEK",
    f"- 定投计划：{dca_freq_label} {dca_amount_sek:,.0f} SEK | 建议账户：**{tax_res['better_account']}**",
    "",
]
for r in buy_rows:
    dca_part = f" | 每期定投 **{r[f'{dca_freq_label} (SEK)']:,} SEK**" if dca_amount_sek > 0 else ""
    checklist_lines.append(
        f"- [ ] **{r['Avanza 基金名称']}** — 权重 {r['目标权重 (%)']:.0f}% — 首笔 **{r['首笔买入 (SEK)']:,} SEK**{dca_part} — [直达页面]({r['Avanza 直达链接']})"
    )
checklist_text = "\n".join(checklist_lines)

exp1, exp2 = st.columns([1, 2])
with exp1:
    st.download_button(
        label="⬇️ 下载 CSV 购买与定投清单",
        data=csv_bytes,
        file_name=f"avanza_portfolio_risk{risk_level}_{horizon_years}y.csv",
        mime="text/csv",
        use_container_width=True,
    )
with exp2:
    with st.expander("📋 展开可一键复制的下单与定投备忘录"):
        st.code(checklist_text, language="markdown")

st.caption(
    "⚠️ 风险与合规提示：本工具为标准化模型组合与历史/模拟回测教育工具，不构成个人化投资建议或税务建议。"
    "请在实盘前于 avanza.se 与 skatteverket.se 核对最新官方费率与税率。"
)
