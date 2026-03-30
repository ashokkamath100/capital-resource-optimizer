# Liquidity: LCR & NSFR

**Source file:** `gs_resource_optimizer/models/liquidity.py`
**Regulatory references:** BCBS d238 (LCR, January 2013), BCBS d295 (NSFR, October 2014)

## Overview

Basel III introduced two complementary liquidity standards:

| Metric | Horizon | Purpose | Minimum |
|--------|---------|---------|---------|
| **LCR** (Liquidity Coverage Ratio) | 30 days | Survive a short-term liquidity stress event | 100% |
| **NSFR** (Net Stable Funding Ratio) | 1 year | Ensure long-term structural funding stability | 100% |

Both are implemented as constraints in the portfolio optimizer alongside the capital (RWA) constraint.

---

## Liquidity Coverage Ratio (LCR)

### Formula

```
LCR = HQLA / Net Cash Outflows ≥ 100%
```

Where:
```
Net Cash Outflows = Total Outflows − min(Total Inflows, 75% × Total Outflows)
```

The 75% inflow cap ensures a bank cannot claim to have no liquidity risk simply because incoming cash matches outgoing cash — there must always be a stock of liquid assets.

### Step 1: HQLA Stock Calculation

**Function:** `calculate_hqla(portfolio)`

The HQLA stock is computed by summing all eligible liquid assets, applying haircuts, and enforcing regulatory caps:

```python
Level 1 HQLA  = External HQLA buffer (cash, reserves) + Σ notional_i × (1 − haircut_i)
                                                          for Level 1 positions
Level 2A HQLA = Σ notional_i × (1 − 0.15)   for Level 2A positions
Level 2B HQLA = Σ notional_i × (1 − haircut)  for Level 2B positions
```

**Regulatory caps applied sequentially:**

1. **Level 2B cap**: Level 2B ≤ 15% of total uncapped HQLA
2. **Level 2 cap**: Level 2A + Level 2B (capped) ≤ 40% of adjusted total

These caps prevent over-reliance on lower-quality liquid assets. A portfolio with $100mm of Level 1 and $200mm of Level 2A would have its Level 2A capped at $67mm (40% of $167mm).

**Encumbered assets are excluded:** If `position.is_encumbered = True`, the asset is pledged as collateral and cannot be liquidated to meet cash needs.

### Step 2: Cash Outflows

**Function:** `calculate_lcr_outflows(portfolio)`

Only positions with **short-term funding** (residual maturity ≤ 30 days) generate outflows:

```python
if residual_maturity_funding ≤ 30/365:
    outflow = notional × LCR_OUTFLOW_RATE[funding_type]
```

Outflow rates reflect the behavioral stability of each funding source:

| Funding Type | Rate | Logic |
|-------------|------|-------|
| Retail Stable | 3% | Insured deposits rarely run |
| Retail Less Stable | 10% | Uninsured deposits are somewhat sticky |
| Operational Deposits | 25% | Partially tied to operational relationships |
| Unsecured Wholesale | 75% | Price-sensitive, will leave under stress |
| Non-Operational Financial | 100% | Assumed to fully withdraw |
| Secured by L1 HQLA | 0% | Fully rolled — high-quality collateral |
| Capital / Equity | 0% | Permanent funding |

**Derivative outflows:** Any derivative position with negative MTM (`replacement_cost < 0`) generates a 100% outflow. This represents potential margin calls or collateral top-ups during stress.

### Step 3: Cash Inflows

**Function:** `calculate_lcr_inflows(portfolio)`

Inflows come from assets maturing within 30 days:

```python
if maturity_years ≤ 30/365:
    inflow = notional × inflow_rate
```

Inflow rates by counterparty type:
- **Financial institutions**: 100% — fully expected to repay
- **Retail / Mortgages**: 50% — partial recognition only
- **Non-financial corporates**: 50%

**Inflow cap:** Total inflows are capped at 75% of total outflows to prevent a bank from engineering away its liquidity risk through contractual inflows.

### Step 4: LCR Assembly

**Function:** `calculate_lcr(portfolio)`

```python
net_outflows = max(outflows − min(inflows, 0.75 × outflows), 0)
LCR = HQLA / net_outflows
```

The function returns a comprehensive dict including:
- `passes_minimum`: LCR ≥ 100%
- `passes_target`: LCR ≥ 110% (internal buffer)
- `surplus_hqla_mm`: Excess HQLA above net outflows
- `hqla_shortfall_mm`: HQLA deficit if LCR < 100%

---

## Net Stable Funding Ratio (NSFR)

### Formula

```
NSFR = ASF / RSF ≥ 100%
```

Where:
- **ASF** (Available Stable Funding) — the liability side: how stable is the bank's funding?
- **RSF** (Required Stable Funding) — the asset side: how much stable funding do the assets need?

### Available Stable Funding (ASF)

**Function:** `calculate_asf(portfolio)`

ASF assigns a stability weight to each liability:

```python
ASF = Capital × 100% + Σ notional_i × ASF_FACTOR × maturity_adjustment
```

**Capital** always receives 100% ASF (CET1, AT1, T2).

**Liability maturity adjustments:**

| Funding Maturity | ASF Adjustment |
|-----------------|---------------|
| > 1 year | Full ASF factor |
| 6–12 months | 75% of ASF factor |
| < 6 months | 0% (not stable at all) |

This means short-term wholesale funding contributes zero stable funding — it could be withdrawn within the NSFR horizon.

**ASF factors by funding type:**

| Funding Type | ASF Factor | Rationale |
|-------------|-----------|-----------|
| Capital | 100% | Permanent |
| Retail Stable | 95% | Very sticky deposits |
| Retail Less Stable | 90% | Moderately sticky |
| Operational Deposits | 50% | Partially tied |
| Unsecured Wholesale | 50% | If maturity > 1yr |
| Non-Operational Financial | 0% | Volatile, assumed to leave |
| Secured L1 / L2A | 0% | Short-term secured funding |

### Required Stable Funding (RSF)

**Function:** `calculate_rsf(portfolio)`

RSF assigns an illiquidity weight to each asset — the more illiquid, the more stable funding required:

```python
RSF = Σ notional_i × RSF_FACTOR × maturity_adjustment
```

**RSF factors by HQLA category:**

| HQLA Category | RSF Factor | Logic |
|--------------|-----------|-------|
| Level 1 | 5% | Near-zero (can be liquidated immediately) |
| Level 2A | 15% | Small haircut |
| Level 2B RMBS | 25% | Moderate liquidity risk |
| Level 2B Corporate/Equity | 50% | Harder to liquidate quickly |
| Non-HQLA | 100% | Fully illiquid, requires full stable funding |

**Maturity adjustments for assets:**

| Asset Maturity | RSF Adjustment |
|---------------|---------------|
| < 6 months | 10% of base RSF (short-term assets are self-funding) |
| 6–12 months | 80% of base RSF |
| > 1 year | Full base RSF |

**Derivative RSF:** Negative MTM positions generate a 20% RSF add-on for potential collateral drain.

### NSFR Assembly

**Function:** `calculate_nsfr(portfolio)`

The function returns:
- `passes_minimum`: NSFR ≥ 100%
- `passes_target`: NSFR ≥ 105% (internal buffer)
- `surplus_asf_mm`: Excess stable funding above requirements
- `asf_shortfall_mm`: Stable funding gap if NSFR < 100%

---

## Liquidity Summary

**Function:** `liquidity_summary(portfolio)`

Returns a combined view with traffic-light status:
- **GREEN**: ratio ≥ target
- **AMBER**: minimum ≤ ratio < target
- **RED**: ratio < minimum

This traffic-light system is used by the dashboard for visual display and by the CLI for status reporting.

---

## Interaction with the Optimizer

The optimizer pre-computes per-position LCR and NSFR coefficients as NumPy arrays:

- `hqla_coeff[i]`: HQLA contribution per $1 of notional for position i
- `outflow_coeff[i]`: 30-day outflow per $1 of notional
- `inflow_coeff[i]`: 30-day inflow per $1 of notional
- `asf_coeff[i]`: ASF contribution per $1 of notional
- `rsf_coeff[i]`: RSF requirement per $1 of notional

This allows LCR and NSFR to be computed as fast `np.dot()` operations during the hundreds of optimization iterations, rather than re-scanning all positions each time.
