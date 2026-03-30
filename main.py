"""
Capital & Liquidity Resource Optimizer — Command-line runner.

Demonstrates the full workflow:
    1. Generate a synthetic GBM portfolio
    2. Calculate baseline capital and liquidity metrics
    3. Run SA-CCR on derivatives book
    4. Execute portfolio optimization (maximize P&L subject to constraints)
    5. Run all CCAR stress scenarios
    6. Print comprehensive results

Run:
    python main.py
"""

import numpy as np
from tabulate import tabulate

from resource_optimizer.models import Portfolio
from resource_optimizer.models.basel3 import (
    calculate_credit_rwa, calculate_capital_ratios, calculate_rorwa
)
from resource_optimizer.models.sacr import calculate_portfolio_sacr
from resource_optimizer.models.liquidity import calculate_lcr, calculate_nsfr, liquidity_summary
from resource_optimizer.optimization import ResourceOptimizer
from resource_optimizer.stress_testing import ScenarioEngine, CCAR_SCENARIOS
from resource_optimizer.utils import generate_synthetic_portfolio, generate_netting_sets


# ─────────────────────────────────────────────────────────────────────────────
# Formatting helpers
# ─────────────────────────────────────────────────────────────────────────────

def fmt_mm(x: float) -> str:
    return f"${x:>12,.0f}mm"

def fmt_pct(x: float) -> str:
    return f"{x*100:.2f}%"

def fmt_ratio(x: float) -> str:
    if x == float("inf"):
        return "∞"
    return f"{x:.4f}×"

def color_status(val: float, good_thresh: float, warn_thresh: float,
                 higher_is_better: bool = True) -> str:
    if higher_is_better:
        if val >= good_thresh:   return f"✅  {fmt_pct(val)}"
        if val >= warn_thresh:   return f"⚠️  {fmt_pct(val)}"
        return                          f"❌  {fmt_pct(val)}"
    else:
        if val <= good_thresh:   return f"✅  {fmt_pct(val)}"
        if val <= warn_thresh:   return f"⚠️  {fmt_pct(val)}"
        return                          f"❌  {fmt_pct(val)}"


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────

def main():
    print("\n" + "═" * 70)
    print("  CAPITAL & LIQUIDITY RESOURCE OPTIMIZER — Regulatory Management Framework")
    print("═" * 70)

    # ── 1. Portfolio generation ───────────────────────────────────────────────
    print("\n[1/5] Generating Synthetic Portfolio...")
    portfolio    = generate_synthetic_portfolio(seed=42)
    netting_sets = generate_netting_sets(seed=42)
    portfolio.netting_sets = netting_sets

    print(f"      Positions:     {len(portfolio.positions)}")
    print(f"      Netting Sets:  {len(netting_sets)}")
    print(f"      Total Notional:{fmt_mm(portfolio.total_notional)}")
    print(f"      CET1 Capital:  {fmt_mm(portfolio.cet1_capital)}")

    # ── 2. Baseline capital metrics ───────────────────────────────────────────
    print("\n[2/5] Computing Baseline Capital & Liquidity Metrics...")

    credit_rwa = calculate_credit_rwa(portfolio)
    sacr_result = calculate_portfolio_sacr(netting_sets)

    total_rwa  = credit_rwa["total_rwa"] + sacr_result["total_rwa_mm"]
    cap_ratios = calculate_capital_ratios(portfolio, total_rwa)

    liq = liquidity_summary(portfolio)
    lcr_r  = liq["lcr"]
    nsfr_r = liq["nsfr"]

    print("\n  ── CAPITAL ADEQUACY ─────────────────────────────────────────────")
    cap_table = [
        ["Credit Risk RWA",    fmt_mm(credit_rwa["total_rwa"])],
        ["CCR RWA (SA-CCR)",   fmt_mm(sacr_result["total_rwa_mm"])],
        ["Total RWA",          fmt_mm(total_rwa)],
        ["CET1 Capital",       fmt_mm(portfolio.cet1_capital)],
        ["CET1 Ratio",         color_status(cap_ratios["cet1_ratio"], 0.10, 0.08)],
        ["Tier 1 Ratio",       color_status(cap_ratios["tier1_ratio"], 0.12, 0.10)],
        ["Total Capital Ratio",color_status(cap_ratios["total_capital_ratio"], 0.15, 0.12)],
        ["Leverage Ratio",     color_status(cap_ratios["leverage_ratio"], 0.05, 0.04)],
        ["RWA Capacity",       fmt_mm(cap_ratios["rwa_capacity_mm"])],
    ]
    print(tabulate(cap_table, tablefmt="simple", colalign=("left", "right")))

    print("\n  ── LIQUIDITY METRICS ────────────────────────────────────────────")
    liq_table = [
        ["HQLA Stock",              fmt_mm(lcr_r["total_hqla_mm"])],
        ["30-Day Net Cash Outflows", fmt_mm(lcr_r["net_outflows_mm"])],
        ["LCR",                     f"{liq['lcr_status']}  {lcr_r['lcr']:.2%}"],
        ["Available Stable Funding", fmt_mm(nsfr_r["total_asf_mm"])],
        ["Required Stable Funding",  fmt_mm(nsfr_r["total_rsf_mm"])],
        ["NSFR",                     f"{liq['nsfr_status']}  {nsfr_r['nsfr']:.2%}"],
    ]
    print(tabulate(liq_table, tablefmt="simple", colalign=("left", "right")))

    # ── 3. RoRWA attribution ──────────────────────────────────────────────────
    print("\n  ── TOP 10 POSITIONS BY RETURN-ON-RWA ──────────────────────────")
    rorwa_ranks = calculate_rorwa(portfolio.get_non_derivative_positions())
    rorwa_table = [
        [r["name"][:28], r["asset_class"], fmt_pct(r["risk_weight"]),
         fmt_pct(r["expected_return"]), f"{r['rorwa']:.3f}×",
         fmt_mm(r["rwa_mm"])]
        for r in rorwa_ranks[:10]
    ]
    print(tabulate(rorwa_table,
                   headers=["Position", "Class", "Risk Wt", "Return", "RoRWA", "RWA"],
                   tablefmt="simple"))

    # ── 4. Portfolio optimization ─────────────────────────────────────────────
    print("\n[3/5] Running Portfolio Optimization (SLSQP)...")
    print("      Objective:   Maximize Expected Annual P&L")
    print("      Constraints: CET1 ≥ 8.0%  |  LCR ≥ 110%  |  NSFR ≥ 105%")
    print("                   Sector Concentration ≤ 35%")

    optimizer = ResourceOptimizer(portfolio, lcr_target=1.10, nsfr_target=1.05)
    opt_result = optimizer.optimize(verbose=False)

    print(f"\n      Status:      {'✅ Converged' if opt_result.success else '⚠️ ' + opt_result.message}")
    print(f"      Iterations:  {opt_result.iterations}")

    print("\n  ── OPTIMIZATION RESULTS ────────────────────────────────────────")
    opt_table = [
        ["",                    "Before",                      "After"],
        ["Annual P&L",          fmt_mm(opt_result.original_pnl_mm),
                                fmt_mm(opt_result.optimized_pnl_mm)],
        ["Total RWA",           fmt_mm(opt_result.original_rwa_mm),
                                fmt_mm(opt_result.optimized_rwa_mm)],
        ["CET1 Ratio",          fmt_pct(opt_result.original_cet1_ratio),
                                fmt_pct(opt_result.optimized_cet1_ratio)],
        ["LCR",                 f"{opt_result.original_lcr:.2%}",
                                f"{opt_result.optimized_lcr:.2%}"],
        ["NSFR",                f"{opt_result.original_nsfr:.2%}",
                                f"{opt_result.optimized_nsfr:.2%}"],
    ]
    print(tabulate(opt_table, headers="firstrow", tablefmt="simple"))

    print(f"\n      P&L Improvement:  {fmt_mm(opt_result.pnl_improvement_mm)}"
          f"  ({opt_result.pnl_improvement_pct:+.1f}%)")
    print(f"      Capital Freed:    {fmt_mm(opt_result.capital_freed_mm)}")
    if opt_result.binding_constraints:
        print(f"      Binding Constraints: {', '.join(opt_result.binding_constraints)}")

    print("\n  ── TOP 10 REBALANCING ACTIONS ──────────────────────────────────")
    attribution = optimizer.rorwa_attribution(opt_result.optimized_notionals)
    rebal_data  = []
    for item, orig in zip(attribution[:10],
                           [r for r in attribution[:10]]):
        idx  = optimizer.ids.index(item["id"])
        orig_n = opt_result.original_notionals[idx]
        new_n  = opt_result.optimized_notionals[idx]
        delta  = new_n - orig_n
        rebal_data.append([
            item["name"][:22],
            fmt_mm(orig_n),
            fmt_mm(new_n),
            f"{'+' if delta >= 0 else ''}{fmt_mm(delta)}",
            f"{item['rorwa']:.3f}×",
        ])
    print(tabulate(rebal_data,
                   headers=["Position", "Original", "Optimized", "Δ Notional", "RoRWA"],
                   tablefmt="simple"))

    # ── 5. CCAR stress testing ─────────────────────────────────────────────────
    print("\n[4/5] Running CCAR Stress Scenarios...")
    engine     = ScenarioEngine(portfolio)
    stress_results = engine.run_all_scenarios()
    summary    = engine.capital_adequacy_summary(stress_results)

    print(f"\n      Overall Pass/Fail: {'✅ PASS' if summary['all_pass'] else '❌ FAIL'}")
    print(f"      Worst-Case Scenario: {summary['worst_scenario_name']}")
    print(f"      Minimum CET1 Ratio:  {fmt_pct(summary['worst_cet1_ratio'])}")
    print(f"      Minimum LCR:         {summary['worst_lcr']:.2%}")
    print(f"      Minimum NSFR:        {summary['worst_nsfr']:.2%}")

    print("\n  ── SCENARIO RESULTS ─────────────────────────────────────────────")
    stress_table = []
    for name, res in stress_results.items():
        cap_ok  = "✅" if res.passes_cet1_minimum else "❌"
        lcr_ok  = "✅" if res.passes_lcr  else "❌"
        nsfr_ok = "✅" if res.passes_nsfr else "❌"
        stress_table.append([
            res.scenario_name[:22],
            fmt_pct(res.post_stress_cet1_ratio),
            f"{res.post_stress_lcr:.2%}",
            f"{res.post_stress_nsfr:.2%}",
            fmt_mm(res.credit_losses_mm),
            f"{cap_ok} {lcr_ok} {nsfr_ok}",
        ])
    print(tabulate(stress_table,
                   headers=["Scenario", "CET1", "LCR", "NSFR", "Credit Losses", "Pass?"],
                   tablefmt="simple"))

    # ── 6. Efficient frontier preview ─────────────────────────────────────────
    print("\n[5/5] Computing Return-vs-RWA Efficient Frontier (10 points)...")
    frontier = optimizer.compute_efficient_frontier(n_points=10)
    print("\n  ── EFFICIENT FRONTIER (Return vs RWA) ───────────────────────────")
    ef_table = [
        [fmt_mm(rwa), fmt_mm(ret), f"{ret/rwa*100:.3f}%"]
        for rwa, ret in zip(frontier.rwas, frontier.returns)
    ]
    print(tabulate(ef_table, headers=["RWA Budget", "Max P&L", "P&L / RWA"],
                   tablefmt="simple"))

    print("\n" + "═" * 70)
    print("  Run `streamlit run dashboard.py` for the interactive dashboard.")
    print("═" * 70 + "\n")


if __name__ == "__main__":
    main()
