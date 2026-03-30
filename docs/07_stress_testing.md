# CCAR Stress Testing

**Source file:** `gs_resource_optimizer/stress_testing/scenarios.py`
**Regulatory references:** Federal Reserve CCAR/DFAST framework, Dodd-Frank Act Section 165

## Overview

The Comprehensive Capital Analysis and Review (CCAR) is the Federal Reserve's annual exercise that evaluates whether the largest US bank holding companies have sufficient capital to absorb losses during a severe economic downturn while continuing to lend.

This module implements a scenario engine that:
1. Defines macro stress scenarios with specific parameter shocks
2. Applies those shocks to a deep copy of the portfolio
3. Recomputes all regulatory metrics (CET1 ratio, LCR, NSFR) under stressed conditions
4. Determines pass/fail against regulatory minimums

## Scenario Definition: `CCARScenario`

Each scenario is a `dataclass` that specifies eight shock parameters:

### Shock Parameters

| Parameter | Type | Description |
|-----------|------|-------------|
| `rating_downgrade_notches` | `Dict[RatingCategory, int]` | Number of notches to downgrade each rating bucket |
| `return_shock_by_class` | `Dict[AssetClass, float]` | Additive shock to expected return (e.g. -0.03 = -300bps) |
| `cet1_shock_pct` | `float` | Fraction of CET1 capital lost to stressed P&L |
| `credit_loss_rate` | `float` | Fraction of notional lost to defaults |
| `outflow_rate_multiplier` | `float` | Multiplier on LCR outflow rates (e.g. 1.75 = 75% increase) |
| `hqla_haircut_add` | `float` | Additional haircut applied to HQLA positions |
| `funding_withdrawal_pct` | `float` | Fraction of wholesale funding that withdraws |
| `market_rwa_multiplier` | `float` | Scaling factor for total RWA (captures VaR/FRTB stress) |

## Built-in Scenarios

### 1. Baseline

```
Mild growth. Unemployment 3.5%, GDP +2%, stable credit.
```

| Parameter | Value |
|-----------|-------|
| Rating downgrades | None |
| Return shocks | None |
| CET1 shock | 1% |
| Credit loss rate | 0.2% |
| Market RWA multiplier | 1.0× |

Serves as the reference point. Minor losses from the natural credit cycle.

### 2. Adverse

```
Moderate US recession. Unemployment 7%, GDP -1.5%,
IG spreads +150bps, HY +350bps, equity -30%, CRE -15%.
```

| Parameter | Value |
|-----------|-------|
| Downgrades | AAA-AA → -1, A → -1, BBB → -2, BB-B → -2 |
| Return shocks | Corp -1.5%, FI -1%, CRE -3%, Equity -10%, Sov -0.5% |
| CET1 shock | 8% |
| Credit loss rate | 1.5% |
| Outflow multiplier | 1.25× |
| HQLA haircut add | +5% |
| Funding withdrawal | 10% |
| Market RWA multiplier | 1.20× |

Models a standard recession with meaningful credit deterioration but no systemic crisis.

### 3. Severely Adverse

```
Severe global recession. Unemployment 10%, GDP -5%,
equity -55%, IG +300bps, HY +700bps, CRE -35%, VIX 70.
Wholesale funding markets freeze.
```

| Parameter | Value |
|-----------|-------|
| Downgrades | AAA-AA → -2, A → -2, BBB → -3, BB-B → -3, Unrated → -2 |
| Return shocks | Corp -3%, FI -2.5%, CRE -6%, Equity -20%, Sov -1%, Retail -2%, Mortgages -1.5% |
| CET1 shock | 20% |
| Credit loss rate | 4% |
| Outflow multiplier | 1.75× |
| HQLA haircut add | +15% |
| Funding withdrawal | 35% |
| Market RWA multiplier | 1.65× |

The most extreme standard scenario. Calibrated to 2008-level stress. Tests whether the bank can survive a crisis without falling below minimum capital requirements.

### 4. Interest Rate Shock (+300bps)

```
Rapid 300bp rate rise. Bond portfolio losses.
Funding costs spike. Unrealised losses erode CET1.
```

| Parameter | Value |
|-----------|-------|
| Return shocks | Sov -8%, Corp -4%, FI -3.5% |
| CET1 shock | 6% |
| HQLA haircut add | +8% |
| Market RWA multiplier | 1.15× |

Tests sensitivity to a rapid rate environment. Particularly relevant for banks holding large fixed-rate bond portfolios.

### 5. Liquidity Crisis

```
Idiosyncratic funding stress. Wholesale funding withdraws rapidly,
HQLA markets become illiquid. Models 2012-style stress.
```

| Parameter | Value |
|-----------|-------|
| Outflow multiplier | 2.50× |
| HQLA haircut add | +20% |
| Funding withdrawal | 60% |
| CET1 shock | 3% |

Tests a bank-specific liquidity crisis (like Northern Rock 2007 or Credit Suisse 2023). Wholesale funding vanishes, HQLA can only be liquidated at deep discounts.

## Scenario Engine

### Class: `ScenarioEngine`

#### `_apply_shocks(portfolio, scenario)` — Shock Application

Shocks are applied to a `deepcopy` of the portfolio in this order:

**Step 1: Rating Migration**

```python
for pos in stressed.positions:
    notches = scenario.rating_downgrade_notches.get(pos.rating, 0)
    if notches > 0:
        pos.rating = downgrade_rating(pos.rating, notches)
```

The `downgrade_rating()` helper walks down the rating ladder:

```
RATING_LADDER = [AAA_AA, A, BBB, BB_B, BELOW_B]
```

A BBB position downgraded by 2 notches becomes BB-B. Downgrading increases risk weights, which increases RWA, which reduces capital ratios.

**Step 2: Return Shocks**

```python
shock = scenario.return_shock_by_class.get(pos.asset_class, 0.0)
pos.expected_return = max(pos.expected_return + shock, -0.50)
```

Additive shocks (floored at -50%). A corporate position yielding 7% in the base case might yield 4% in the adverse scenario (-3% shock).

**Step 3: Credit Losses**

```python
loss = pos.notional * scenario.credit_loss_rate
total_credit_loss += loss
```

Applied uniformly across non-derivative positions. Credit losses directly reduce CET1 capital.

**Step 4: HQLA Haircut Stress**

```python
if pos.hqla_category != NON_HQLA and scenario.hqla_haircut_add > 0:
    pos.notional *= (1 - scenario.hqla_haircut_add)
```

Reduces the effective value of HQLA assets during market stress (e.g. fire-sale discounts on sovereign bonds). This directly impacts LCR.

**Step 5: Funding Withdrawal**

```python
if pos.funding_type in ("unsecured_wholesale", "non_operational_financial"):
    pos.notional *= (1 - scenario.funding_withdrawal_pct)
```

Models wholesale counterparties pulling funding. The notional reduction reflects forced deleveraging.

**Step 6: Capital Depletion**

```python
cet1_depletion = stressed.cet1_capital * scenario.cet1_shock_pct
stressed.cet1_capital = max(
    stressed.cet1_capital - cet1_depletion - total_credit_loss, 0.0
)
```

CET1 is reduced by both the percentage shock (stressed P&L impact) and cumulative credit losses.

#### `run_scenario(scenario)` — Full Scenario Run

1. **Compute pre-stress baseline**: Credit RWA, capital ratios, LCR, NSFR
2. **Apply shocks** to a deep copy
3. **Compute post-stress metrics** on the stressed portfolio
4. **Apply market RWA multiplier**: `rwa_total = post_rwa × market_rwa_multiplier`
5. **Determine pass/fail**: CET1 ≥ 7.0% (4.5% + 2.5% buffer), LCR ≥ 100%, NSFR ≥ 100%

#### `run_all_scenarios()` — Run All Five Scenarios

Returns `Dict[str, StressResult]` — one result per scenario. Can accept custom scenarios or defaults to the built-in five.

#### `capital_adequacy_summary(results)` — Aggregate Summary

Identifies:
- **Worst-case scenario** (lowest post-stress CET1 ratio)
- **Overall pass/fail** (all scenarios must pass all three metrics)
- **Total credit losses** across all scenarios
- **Minimum LCR and NSFR** across scenarios

## Result: `StressResult`

| Field | Description |
|-------|-------------|
| `pre_stress_cet1_ratio` / `post_stress_cet1_ratio` | CET1 ratio before and after shock |
| `cet1_depletion_pct` | Percentage decline in CET1 ratio |
| `passes_cet1_minimum` | Whether post-stress CET1 ≥ 7.0% |
| `cet1_shortfall_mm` | Dollar shortfall below minimum (0 if passing) |
| `pre_stress_lcr` / `post_stress_lcr` | LCR ratio before/after |
| `pre_stress_nsfr` / `post_stress_nsfr` | NSFR ratio before/after |
| `passes_lcr` / `passes_nsfr` | Pass/fail for liquidity metrics |
| `stressed_pnl_mm` / `baseline_pnl_mm` | P&L under stress vs. baseline |
| `pnl_impact_mm` | Delta P&L from stress |
| `credit_losses_mm` | Total credit losses in USD mm |
| `rwa_increase_mm` | RWA growth due to rating migration + market multiplier |
| `rwa_by_class` | Post-stress RWA breakdown by asset class |

## How Stress Testing Interacts with Optimization

In practice, the optimization should be run *before* stress testing to determine the optimal portfolio, and then stress testing validates that the optimized portfolio survives all scenarios. If the optimized portfolio fails a stress scenario, the optimizer constraints should be tightened (e.g. higher CET1 target, lower NSFR target) and re-run.

This iterative cycle of **optimize → stress test → adjust constraints → re-optimize** is the core workflow of resource management strats.
