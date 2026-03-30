"""
Capital & Liquidity Resource Optimizer — Interactive Streamlit Dashboard.

Provides an interactive view of:
    1. Portfolio overview and composition
    2. Basel III capital metrics (CET1, Tier 1, Total Capital)
    3. LCR and NSFR liquidity metrics with HQLA breakdown
    4. SA-CCR counterparty credit risk
    5. Return-on-RWA attribution and ranking
    6. Portfolio optimization results with sensitivity analysis
    7. CCAR stress testing with scenario comparison

Run:
    streamlit run dashboard.py
"""

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from plotly.subplots import make_subplots

from resource_optimizer.utils import generate_synthetic_portfolio, generate_netting_sets
from resource_optimizer.models.basel3 import (
    calculate_credit_rwa, calculate_capital_ratios, calculate_rorwa, TARGET_CET1_RATIO
)
from resource_optimizer.models.sacr import calculate_portfolio_sacr
from resource_optimizer.models.liquidity import calculate_lcr, calculate_nsfr, liquidity_summary
from resource_optimizer.optimization import ResourceOptimizer
from resource_optimizer.stress_testing import ScenarioEngine, CCAR_SCENARIOS

# ─────────────────────────────────────────────────────────────────────────────
# Page config
# ─────────────────────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Capital & Liquidity Resource Optimizer",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─────────────────────────────────────────────────────────────────────────────
# Caching
# ─────────────────────────────────────────────────────────────────────────────

@st.cache_data
def load_portfolio():
    portfolio    = generate_synthetic_portfolio(seed=42)
    netting_sets = generate_netting_sets(seed=42)
    portfolio.netting_sets = netting_sets
    return portfolio, netting_sets


@st.cache_data
def run_optimization(_portfolio, lcr_target, nsfr_target):
    optimizer = ResourceOptimizer(_portfolio, lcr_target=lcr_target, nsfr_target=nsfr_target)
    result    = optimizer.optimize()
    frontier  = optimizer.compute_efficient_frontier(n_points=15)
    return optimizer, result, frontier


@st.cache_data
def run_stress(_portfolio):
    engine  = ScenarioEngine(_portfolio)
    results = engine.run_all_scenarios()
    summary = engine.capital_adequacy_summary(results)
    return results, summary


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

COLORS = {
    "green":  "#00C851",
    "amber":  "#FF8800",
    "red":    "#FF4444",
    "blue":   "#33B5E5",
    "navy":   "#1a3a5c",
    "gold":   "#B8860B",
}

def gauge(value: float, title: str, min_val: float = 0, max_val: float = 0.25,
          threshold_warn: float = 0.08, threshold_good: float = 0.10) -> go.Figure:
    color = COLORS["green"] if value >= threshold_good else (
            COLORS["amber"] if value >= threshold_warn else COLORS["red"])
    fig = go.Figure(go.Indicator(
        mode="gauge+number+delta",
        value=value * 100,
        number={"suffix": "%", "font": {"size": 26}},
        title={"text": title, "font": {"size": 14}},
        delta={"reference": threshold_good * 100, "relative": False,
               "increasing": {"color": COLORS["green"]},
               "decreasing": {"color": COLORS["red"]}},
        gauge={
            "axis": {"range": [min_val * 100, max_val * 100], "tickformat": ".0f"},
            "bar":  {"color": color},
            "steps": [
                {"range": [0, threshold_warn * 100], "color": "#ffe0e0"},
                {"range": [threshold_warn * 100, threshold_good * 100], "color": "#fff3cd"},
                {"range": [threshold_good * 100, max_val * 100], "color": "#d4edda"},
            ],
            "threshold": {
                "line": {"color": COLORS["red"], "width": 3},
                "thickness": 0.75,
                "value": threshold_warn * 100,
            },
        },
    ))
    fig.update_layout(height=220, margin=dict(l=20, r=20, t=40, b=10))
    return fig


def ratio_gauge(value: float, title: str, min_val=0.5, max_val=2.5,
                threshold_warn=1.0, threshold_good=1.1) -> go.Figure:
    color = COLORS["green"] if value >= threshold_good else (
            COLORS["amber"] if value >= threshold_warn else COLORS["red"])
    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=value,
        number={"suffix": "×", "font": {"size": 26}, "valueformat": ".2f"},
        title={"text": title, "font": {"size": 14}},
        gauge={
            "axis": {"range": [min_val, max_val]},
            "bar":  {"color": color},
            "steps": [
                {"range": [min_val, threshold_warn], "color": "#ffe0e0"},
                {"range": [threshold_warn, threshold_good], "color": "#fff3cd"},
                {"range": [threshold_good, max_val], "color": "#d4edda"},
            ],
            "threshold": {
                "line": {"color": COLORS["red"], "width": 3},
                "thickness": 0.75,
                "value": threshold_warn,
            },
        },
    ))
    fig.update_layout(height=220, margin=dict(l=20, r=20, t=40, b=10))
    return fig


# ─────────────────────────────────────────────────────────────────────────────
# Sidebar
# ─────────────────────────────────────────────────────────────────────────────

with st.sidebar:
    st.title("⚙️ Parameters")
    st.markdown("---")

    st.subheader("Optimization Targets")
    lcr_target  = st.slider("LCR Target", 1.00, 1.50, 1.10, 0.01, format="%.2f×")
    nsfr_target = st.slider("NSFR Target", 1.00, 1.30, 1.05, 0.01, format="%.2f×")
    cet1_target = st.slider("CET1 Target", 0.06, 0.15, 0.08, 0.005, format="%.1f%%",
                             help="Not an optimizer input; displayed for reference")

    st.markdown("---")
    st.subheader("View")
    page = st.radio("Section", [
        "Portfolio Overview",
        "Capital Metrics",
        "Liquidity (LCR / NSFR)",
        "SA-CCR (Derivatives)",
        "Capital Optimization",
        "CCAR Stress Testing",
    ])

    st.markdown("---")
    st.caption("Basel III / SA-CCR / CCAR Framework\nPython · scipy · Streamlit")


# ─────────────────────────────────────────────────────────────────────────────
# Load data
# ─────────────────────────────────────────────────────────────────────────────

portfolio, netting_sets = load_portfolio()

credit_rwa  = calculate_credit_rwa(portfolio)
sacr_result = calculate_portfolio_sacr(netting_sets)
total_rwa   = credit_rwa["total_rwa"] + sacr_result["total_rwa_mm"]
cap_ratios  = calculate_capital_ratios(portfolio, total_rwa)
liq         = liquidity_summary(portfolio)
lcr_r       = liq["lcr"]
nsfr_r      = liq["nsfr"]

optimizer, opt_result, frontier = run_optimization(portfolio, lcr_target, nsfr_target)
stress_results, stress_summary  = run_stress(portfolio)


# ─────────────────────────────────────────────────────────────────────────────
# Pages
# ─────────────────────────────────────────────────────────────────────────────

st.title("📊 Capital & Liquidity Resource Optimizer")
st.markdown("*Capital & Liquidity Management Framework — Basel III / SA-CCR / CCAR*")
st.markdown("---")

# ══════════════════════════════════════════════════════════════════════════════
if page == "Portfolio Overview":
    st.header("Portfolio Overview")

    # KPI row
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Positions", f"{len(portfolio.positions)}")
    k2.metric("Total Notional", f"${portfolio.total_notional/1000:.0f}bn")
    k3.metric("CET1 Capital", f"${portfolio.cet1_capital/1000:.0f}bn")
    k4.metric("Total RWA", f"${total_rwa/1000:.0f}bn")
    k5.metric("Annual P&L", f"${portfolio.total_annual_pnl/1000:.1f}bn")

    st.markdown("---")
    c1, c2 = st.columns(2)

    with c1:
        # Notional by asset class
        pos_df = pd.DataFrame([{
            "Asset Class": p.asset_class.value.replace("_", " ").title(),
            "Notional ($mm)": p.notional,
            "Sector": p.sector,
        } for p in portfolio.get_non_derivative_positions()])

        fig = px.treemap(
            pos_df, path=["Asset Class", "Sector"],
            values="Notional ($mm)",
            title="Portfolio Notional by Asset Class & Sector",
            color="Notional ($mm)",
            color_continuous_scale="Blues",
        )
        fig.update_layout(margin=dict(l=0, r=0, t=40, b=0))
        st.plotly_chart(fig, use_container_width=True)

    with c2:
        # RWA by asset class
        rwa_by_class = credit_rwa["by_asset_class"]
        rwa_df = pd.DataFrame({
            "Asset Class": [k.replace("_", " ").title() for k in rwa_by_class.keys()],
            "RWA ($mm)": list(rwa_by_class.values()),
        }).sort_values("RWA ($mm)", ascending=True)

        fig = px.bar(rwa_df, x="RWA ($mm)", y="Asset Class", orientation="h",
                     title="Risk-Weighted Assets by Asset Class",
                     color="RWA ($mm)", color_continuous_scale="Reds")
        fig.update_layout(showlegend=False, margin=dict(l=0, r=0, t=40, b=0))
        st.plotly_chart(fig, use_container_width=True)

    # Position table
    st.subheader("Position-Level Detail")
    rows = credit_rwa["by_position"]
    df = pd.DataFrame(rows)
    df["risk_weight"]    = df["risk_weight"].map(lambda x: f"{x:.0%}")
    df["rwa_pct"]        = df["rwa_pct"].map(lambda x: f"{x:.1%}")
    df["return_on_rwa"]  = df["return_on_rwa"].map(lambda x: f"{x:.3f}×")
    df["notional"]       = df["notional"].map(lambda x: f"${x:,.0f}mm")
    df["rwa"]            = df["rwa"].map(lambda x: f"${x:,.0f}mm")
    df.columns           = ["ID", "Name", "Class", "Rating", "Notional", "Risk Wt",
                             "RWA", "RWA %", "RoRWA"]
    st.dataframe(df.drop("ID", axis=1), use_container_width=True, hide_index=True)


# ══════════════════════════════════════════════════════════════════════════════
elif page == "Capital Metrics":
    st.header("Basel III Capital Adequacy")

    g1, g2, g3, g4 = st.columns(4)
    with g1:
        st.plotly_chart(gauge(cap_ratios["cet1_ratio"], "CET1 Ratio",
                               threshold_warn=0.07, threshold_good=0.08),
                         use_container_width=True)
    with g2:
        st.plotly_chart(gauge(cap_ratios["tier1_ratio"], "Tier 1 Ratio",
                               max_val=0.20, threshold_warn=0.08, threshold_good=0.10),
                         use_container_width=True)
    with g3:
        st.plotly_chart(gauge(cap_ratios["total_capital_ratio"], "Total Capital Ratio",
                               max_val=0.25, threshold_warn=0.10, threshold_good=0.12),
                         use_container_width=True)
    with g4:
        st.plotly_chart(gauge(cap_ratios["leverage_ratio"], "Leverage Ratio",
                               max_val=0.10, threshold_warn=0.03, threshold_good=0.05),
                         use_container_width=True)

    st.markdown("---")
    c1, c2 = st.columns(2)

    with c1:
        # Capital waterfall
        labels = ["CET1", "AT1", "Tier 2", "Total Capital", "Min Capital\n(8% × RWA)"]
        values = [
            portfolio.cet1_capital,
            portfolio.additional_tier1,
            portfolio.tier2_capital,
            0,
            TOTAL_CAPITAL_MIN := total_rwa * 0.08,
        ]
        colors = ["#1a3a5c", "#2e6699", "#4d9de0", "#e3f2fd", "#ff4444"]

        fig = go.Figure(go.Bar(
            x=labels[:4], y=[portfolio.cet1_capital, portfolio.additional_tier1,
                              portfolio.tier2_capital, portfolio.total_capital],
            marker_color=colors[:4], text=[f"${v/1000:.1f}bn" for v in
                                            [portfolio.cet1_capital, portfolio.additional_tier1,
                                             portfolio.tier2_capital, portfolio.total_capital]],
            textposition="outside",
        ))
        fig.add_hline(y=total_rwa * 0.08, line_dash="dash", line_color="red",
                       annotation_text=f"Min Required: ${total_rwa*0.08/1000:.1f}bn")
        fig.update_layout(title="Capital Stack vs Minimum Requirement", showlegend=False,
                          yaxis_title="USD millions")
        st.plotly_chart(fig, use_container_width=True)

    with c2:
        # RWA breakdown
        rwa_components = {
            "Credit Risk RWA": credit_rwa["total_rwa"],
            "CCR (SA-CCR)": sacr_result["total_rwa_mm"],
            "Market Risk (est.)": total_rwa * 0.05,
            "Operational Risk (est.)": total_rwa * 0.08,
        }
        fig = px.pie(
            names=list(rwa_components.keys()),
            values=list(rwa_components.values()),
            title="RWA Composition",
            hole=0.4,
            color_discrete_sequence=px.colors.sequential.Blues_r,
        )
        st.plotly_chart(fig, use_container_width=True)

    # RoRWA ranking chart
    st.subheader("Return-on-RWA Attribution (Capital Efficiency Ranking)")
    st.caption("RoRWA = Expected Return / Risk Weight — higher = more capital-efficient")

    rorwa_df = pd.DataFrame(calculate_rorwa(portfolio.get_non_derivative_positions()))
    rorwa_df  = rorwa_df.head(20)

    fig = px.bar(rorwa_df, x="rorwa", y="name", orientation="h",
                 color="asset_class", title="Top 20 Positions by RoRWA",
                 labels={"rorwa": "RoRWA (Return / Risk Weight)", "name": "Position"})
    fig.add_vline(x=1.0, line_dash="dash", line_color="gray",
                   annotation_text="RoRWA = 1.0× (breakeven)", annotation_position="top right")
    fig.update_layout(yaxis={"categoryorder": "total ascending"}, height=500)
    st.plotly_chart(fig, use_container_width=True)


# ══════════════════════════════════════════════════════════════════════════════
elif page == "Liquidity (LCR / NSFR)":
    st.header("Liquidity Coverage Ratio (LCR) & Net Stable Funding Ratio (NSFR)")

    g1, g2 = st.columns(2)
    with g1:
        st.plotly_chart(ratio_gauge(lcr_r["lcr"], "LCR (30-Day Liquidity)",
                                     threshold_warn=1.0, threshold_good=1.10),
                         use_container_width=True)
        st.caption(f"**Status:** {liq['lcr_status']} | Minimum: 100% | Target: 110%")
    with g2:
        st.plotly_chart(ratio_gauge(nsfr_r["nsfr"], "NSFR (1-Year Stability)",
                                     threshold_warn=1.0, threshold_good=1.05),
                         use_container_width=True)
        st.caption(f"**Status:** {liq['nsfr_status']} | Minimum: 100% | Target: 105%")

    st.markdown("---")
    c1, c2 = st.columns(2)

    with c1:
        st.subheader("LCR — HQLA vs Outflows")
        hqla = lcr_r["hqla"]
        lcr_data = {
            "Level 1 HQLA":   hqla["level_1_mm"],
            "Level 2A HQLA":  hqla["level_2a_mm"],
            "Level 2B HQLA":  hqla["level_2b_capped_mm"],
            "Net Outflows":   lcr_r["net_outflows_mm"],
        }
        fig = go.Figure(go.Bar(
            x=list(lcr_data.keys()),
            y=list(lcr_data.values()),
            marker_color=[COLORS["navy"], COLORS["blue"], "#8ab4d4", COLORS["red"]],
            text=[f"${v:,.0f}mm" for v in lcr_data.values()],
            textposition="outside",
        ))
        fig.add_hline(y=lcr_r["net_outflows_mm"], line_dash="dash",
                       line_color=COLORS["red"], annotation_text="Required HQLA")
        fig.update_layout(title="HQLA Stock vs 30-Day Net Cash Outflows",
                          yaxis_title="USD millions", showlegend=False)
        st.plotly_chart(fig, use_container_width=True)

    with c2:
        st.subheader("NSFR — ASF vs RSF")
        asf = nsfr_r["asf"]
        nsfr_data = {
            "ASF — Capital":      asf["asf_capital_mm"],
            "ASF — Liabilities":  asf["asf_liabilities_mm"],
            "RSF (Required)":     nsfr_r["total_rsf_mm"],
        }
        fig = go.Figure(go.Bar(
            x=list(nsfr_data.keys()),
            y=list(nsfr_data.values()),
            marker_color=[COLORS["navy"], COLORS["blue"], COLORS["red"]],
            text=[f"${v:,.0f}mm" for v in nsfr_data.values()],
            textposition="outside",
        ))
        fig.update_layout(title="Available vs Required Stable Funding",
                          yaxis_title="USD millions", showlegend=False)
        st.plotly_chart(fig, use_container_width=True)

    # Outflows breakdown
    st.subheader("LCR Outflow Breakdown by Funding Type")
    outflow_df = pd.DataFrame({
        "Funding Type": [k.replace("_", " ").title()
                         for k in lcr_r["outflows"]["by_funding_type"].keys()],
        "Outflow ($mm)": list(lcr_r["outflows"]["by_funding_type"].values()),
    }).sort_values("Outflow ($mm)", ascending=False)

    fig = px.bar(outflow_df, x="Funding Type", y="Outflow ($mm)",
                 title="30-Day Cash Outflows by Funding Type",
                 color="Outflow ($mm)", color_continuous_scale="Reds")
    st.plotly_chart(fig, use_container_width=True)


# ══════════════════════════════════════════════════════════════════════════════
elif page == "SA-CCR (Derivatives)":
    st.header("SA-CCR: Counterparty Credit Risk (Derivatives)")
    st.caption("Standardized Approach for Counterparty Credit Risk — BCBS d424")

    ns_data = sacr_result["netting_sets"]
    m1, m2, m3 = st.columns(3)
    m1.metric("Total EAD", f"${sacr_result['total_ead_mm']:,.0f}mm")
    m2.metric("Total CCR RWA", f"${sacr_result['total_rwa_mm']:,.0f}mm")
    m3.metric("Netting Sets", len(ns_data))

    st.markdown("---")
    for ns in ns_data:
        with st.expander(f"📋 {ns['counterparty']} — EAD: ${ns['ead']:,.0f}mm"):
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Net MTM", f"${ns['net_mtm_mm']:,.0f}mm")
            c2.metric("Replacement Cost", f"${ns['replacement_cost']:,.0f}mm")
            c3.metric("PFE", f"${ns['pfe']:,.0f}mm")
            c4.metric("Multiplier", f"{ns['multiplier']:.3f}")

            # Add-on breakdown
            if ns["by_asset_class"]:
                addon_df = pd.DataFrame({
                    "Asset Class": list(ns["by_asset_class"].keys()),
                    "Add-On ($mm)": list(ns["by_asset_class"].values()),
                })
                fig = px.bar(addon_df, x="Asset Class", y="Add-On ($mm)",
                             title=f"SA-CCR Add-On Breakdown — {ns['counterparty']}",
                             color="Add-On ($mm)", color_continuous_scale="Blues")
                st.plotly_chart(fig, use_container_width=True)


# ══════════════════════════════════════════════════════════════════════════════
elif page == "Capital Optimization":
    st.header("Portfolio Optimization: Maximize P&L subject to Capital & Liquidity")

    status_color = "green" if opt_result.success else "orange"
    st.markdown(f"**Solver Status:** :{status_color}[{'✅ Converged' if opt_result.success else '⚠️ ' + opt_result.message}]"
                f" | Iterations: {opt_result.iterations}")

    # Key metrics
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("P&L Improvement",
              f"${opt_result.pnl_improvement_mm:,.0f}mm",
              f"{opt_result.pnl_improvement_pct:+.1f}%")
    m2.metric("Capital Freed",
              f"${opt_result.capital_freed_mm:,.0f}mm")
    m3.metric("CET1 Ratio",
              f"{opt_result.optimized_cet1_ratio:.2%}",
              f"{opt_result.optimized_cet1_ratio - opt_result.original_cet1_ratio:+.2%}")
    m4.metric("LCR",
              f"{opt_result.optimized_lcr:.2%}",
              f"{opt_result.optimized_lcr - opt_result.original_lcr:+.2%}")
    m5.metric("NSFR",
              f"{opt_result.optimized_nsfr:.2%}",
              f"{opt_result.optimized_nsfr - opt_result.original_nsfr:+.2%}")

    if opt_result.binding_constraints:
        st.info(f"**Binding constraints:** {', '.join(opt_result.binding_constraints)}")

    st.markdown("---")
    c1, c2 = st.columns(2)

    with c1:
        # Before/after comparison
        comparison = pd.DataFrame({
            "Metric":     ["Annual P&L ($mm)", "Total RWA ($mm)", "CET1 Ratio",
                           "LCR", "NSFR"],
            "Before":     [opt_result.original_pnl_mm, opt_result.original_rwa_mm,
                           opt_result.original_cet1_ratio * 100,
                           opt_result.original_lcr * 100, opt_result.original_nsfr * 100],
            "After":      [opt_result.optimized_pnl_mm, opt_result.optimized_rwa_mm,
                           opt_result.optimized_cet1_ratio * 100,
                           opt_result.optimized_lcr * 100, opt_result.optimized_nsfr * 100],
        })

        fig = go.Figure()
        for col, color in [("Before", "#8ab4d4"), ("After", COLORS["navy"])]:
            fig.add_trace(go.Bar(
                name=col, x=comparison["Metric"], y=comparison[col],
                marker_color=color,
                text=[f"{v:.1f}" for v in comparison[col]],
                textposition="outside",
            ))
        fig.update_layout(title="Before vs After Optimization", barmode="group",
                          yaxis_title="Value", showlegend=True)
        st.plotly_chart(fig, use_container_width=True)

    with c2:
        # Efficient frontier
        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=frontier.rwas, y=frontier.returns,
            mode="lines+markers",
            line=dict(color=COLORS["navy"], width=2),
            marker=dict(size=8, color=frontier.lcrs,
                        colorscale="RdYlGn", showscale=True,
                        colorbar=dict(title="LCR")),
            text=[f"RWA: ${r/1000:.0f}bn<br>P&L: ${p/1000:.2f}bn<br>LCR: {l:.2%}"
                  for r, p, l in zip(frontier.rwas, frontier.returns, frontier.lcrs)],
            hoverinfo="text",
        ))
        # Mark current point
        fig.add_trace(go.Scatter(
            x=[opt_result.optimized_rwa_mm], y=[opt_result.optimized_pnl_mm],
            mode="markers",
            marker=dict(size=15, color=COLORS["gold"], symbol="star"),
            name="Optimal Portfolio",
        ))
        fig.update_layout(
            title="Efficient Frontier: Return vs RWA Budget",
            xaxis_title="Total RWA (USD mm)",
            yaxis_title="Annual P&L (USD mm)",
        )
        st.plotly_chart(fig, use_container_width=True)

    # Rebalancing actions
    st.subheader("Recommended Portfolio Rebalancing")
    attribution = optimizer.rorwa_attribution(opt_result.optimized_notionals)
    rebal_rows = []
    for item in attribution:
        idx     = optimizer.ids.index(item["id"])
        orig_n  = opt_result.original_notionals[idx]
        new_n   = opt_result.optimized_notionals[idx]
        delta   = new_n - orig_n
        rebal_rows.append({
            "Position":         item["name"],
            "Asset Class":      item["asset_class"].replace("_", " ").title(),
            "Sector":           item["sector"],
            "Original ($mm)":   orig_n,
            "Optimized ($mm)":  new_n,
            "Delta ($mm)":      delta,
            "RoRWA":            item["rorwa"],
            "Economic P&L":     item["economic_pnl"],
        })

    rebal_df = pd.DataFrame(rebal_rows)
    rebal_df  = rebal_df[abs(rebal_df["Delta ($mm)"]) > 100].sort_values(
        "Delta ($mm)", ascending=False)

    fig = px.bar(
        rebal_df, x="Position", y="Delta ($mm)",
        color="Delta ($mm)", color_continuous_scale="RdYlGn",
        title="Position-Level Rebalancing Actions (|Δ| > $100mm)",
        labels={"Delta ($mm)": "Change in Notional ($mm)"},
    )
    fig.add_hline(y=0, line_color="black", line_dash="dash")
    fig.update_layout(height=400)
    st.plotly_chart(fig, use_container_width=True)


# ══════════════════════════════════════════════════════════════════════════════
elif page == "CCAR Stress Testing":
    st.header("CCAR Stress Testing — Capital Adequacy Under Stress")

    overall_pass = stress_summary["all_pass"]
    st.markdown(
        f"**Overall CCAR Result:** {'✅ PASS' if overall_pass else '❌ FAIL'} | "
        f"Worst CET1: **{stress_summary['worst_cet1_ratio']:.2%}** | "
        f"Worst Scenario: **{stress_summary['worst_scenario_name']}**"
    )

    # Scenario selector
    selected_scenario = st.selectbox("Select Scenario for Detail",
                                     list(stress_results.keys()))

    sel = stress_results[selected_scenario]

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("CET1 Ratio (Post-Stress)",
              f"{sel.post_stress_cet1_ratio:.2%}",
              f"{sel.post_stress_cet1_ratio - sel.pre_stress_cet1_ratio:+.2%}")
    m2.metric("LCR (Post-Stress)",
              f"{sel.post_stress_lcr:.2%}",
              f"{sel.post_stress_lcr - sel.pre_stress_lcr:+.2%}")
    m3.metric("NSFR (Post-Stress)",
              f"{sel.post_stress_nsfr:.2%}",
              f"{sel.post_stress_nsfr - sel.pre_stress_nsfr:+.2%}")
    m4.metric("Credit Losses", f"${sel.credit_losses_mm:,.0f}mm")

    if sel.cet1_shortfall_mm > 0:
        st.error(f"❌ CET1 Shortfall: ${sel.cet1_shortfall_mm:,.0f}mm below regulatory minimum")
    else:
        st.success("✅ Passes minimum CET1 requirement (4.5% + 2.5% conservation buffer)")

    st.markdown("---")
    c1, c2 = st.columns(2)

    with c1:
        # CET1 across scenarios
        scenario_names = [r.scenario_name for r in stress_results.values()]
        pre_cet1  = [r.pre_stress_cet1_ratio * 100 for r in stress_results.values()]
        post_cet1 = [r.post_stress_cet1_ratio * 100 for r in stress_results.values()]

        fig = go.Figure()
        fig.add_trace(go.Bar(name="Pre-Stress CET1", x=scenario_names, y=pre_cet1,
                              marker_color="#4d9de0"))
        fig.add_trace(go.Bar(name="Post-Stress CET1", x=scenario_names, y=post_cet1,
                              marker_color=[COLORS["green"] if v >= 7.0 else
                                            COLORS["amber"] if v >= 4.5 else
                                            COLORS["red"] for v in post_cet1]))
        fig.add_hline(y=7.0, line_dash="dash", line_color="orange",
                       annotation_text="Target CET1 (7%)")
        fig.add_hline(y=4.5, line_dash="dash", line_color="red",
                       annotation_text="Minimum CET1 (4.5%)")
        fig.update_layout(title="CET1 Ratio: Pre vs Post Stress", barmode="group",
                          yaxis_title="CET1 Ratio (%)")
        st.plotly_chart(fig, use_container_width=True)

    with c2:
        # LCR across scenarios
        pre_lcr  = [r.pre_stress_lcr * 100 for r in stress_results.values()]
        post_lcr = [r.post_stress_lcr * 100 for r in stress_results.values()]

        fig = go.Figure()
        fig.add_trace(go.Bar(name="Pre-Stress LCR", x=scenario_names, y=pre_lcr,
                              marker_color="#4d9de0"))
        fig.add_trace(go.Bar(name="Post-Stress LCR", x=scenario_names, y=post_lcr,
                              marker_color=[COLORS["green"] if v >= 110 else
                                            COLORS["amber"] if v >= 100 else
                                            COLORS["red"] for v in post_lcr]))
        fig.add_hline(y=100, line_dash="dash", line_color="red",
                       annotation_text="LCR Minimum (100%)")
        fig.update_layout(title="LCR: Pre vs Post Stress", barmode="group",
                          yaxis_title="LCR (%)")
        st.plotly_chart(fig, use_container_width=True)

    # Scenario comparison table
    st.subheader("Full Scenario Comparison")
    table_rows = []
    for name, res in stress_results.items():
        cap_icon  = "✅" if res.passes_cet1_minimum else "❌"
        lcr_icon  = "✅" if res.passes_lcr  else "❌"
        nsfr_icon = "✅" if res.passes_nsfr else "❌"
        table_rows.append({
            "Scenario":             res.scenario_name,
            "CET1 Pre":             f"{res.pre_stress_cet1_ratio:.2%}",
            "CET1 Post":            f"{res.post_stress_cet1_ratio:.2%}",
            "CET1 Δ":               f"{res.post_stress_cet1_ratio - res.pre_stress_cet1_ratio:+.2%}",
            "LCR Post":             f"{res.post_stress_lcr:.2%}",
            "NSFR Post":            f"{res.post_stress_nsfr:.2%}",
            "P&L Impact ($mm)":     f"{res.pnl_impact_mm:+,.0f}",
            "Credit Losses ($mm)":  f"{res.credit_losses_mm:,.0f}",
            "RWA Increase ($mm)":   f"{res.rwa_increase_mm:,.0f}",
            "Pass":                 f"{cap_icon} CET1 | {lcr_icon} LCR | {nsfr_icon} NSFR",
        })
    st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)
