# Basel III Credit Risk — Standardized Approach

**Source file:** `gs_resource_optimizer/models/basel3.py`
**Regulatory reference:** BCBS d457 (Basel III: Finalising post-crisis reforms, December 2017)

## Overview

The Basel III Standardized Approach (SA) for credit risk assigns a risk weight to each banking-book exposure based on two factors:

1. **Asset class** (sovereign, bank, corporate, retail, etc.)
2. **External credit rating** (AAA-AA, A, BBB, BB-B, Below B, Unrated)

The risk weight determines how much regulatory capital must be held against the exposure:

```
Risk-Weighted Assets (RWA) = Exposure × Risk Weight
```

The CET1 capital ratio — the primary solvency metric — is:

```
CET1 Ratio = CET1 Capital / Total RWA
```

## Risk Weight Tables

### Sovereign Exposures (`SOVEREIGN_RISK_WEIGHTS`)

| Rating | Risk Weight | Rationale |
|--------|------------|-----------|
| AAA-AA | 0% | Zero risk for highest-rated sovereigns (US, Germany, Japan) |
| A | 20% | Low risk for strong sovereigns |
| BBB | 50% | Investment-grade floor |
| BB-B | 100% | Speculative grade |
| Below B | 150% | High risk |
| Unrated | 100% | Conservative default |

AAA-AA rated sovereign bonds carry a **0% risk weight**, meaning they consume zero regulatory capital. This is why banks hold large sovereign bond portfolios as part of their HQLA buffer — they satisfy liquidity requirements without eroding capital ratios.

### Bank Exposures (`BANK_RISK_WEIGHTS`)

| Rating | Risk Weight |
|--------|------------|
| AAA-AA | 20% |
| A | 30% |
| BBB | 50% |
| BB-B | 100% |
| Below B | 150% |
| Unrated | 50% |

Uses the External Credit Risk Assessment Approach (ECRA). Note the 30% weight for A-rated banks — this reflects the systemic importance and implicit support for large bank counterparties.

### Corporate Exposures (`CORPORATE_RISK_WEIGHTS`)

| Rating | Risk Weight |
|--------|------------|
| AAA-AA | 20% |
| A | 50% |
| BBB | 75% |
| BB-B | 100% |
| Below B | 150% |
| Unrated | 85% |

The gap between A (50%) and BBB (75%) creates a meaningful capital incentive to lend to higher-rated corporates. Unrated corporates receive 85% — penalized vs. A-rated but less than BB-B.

### Fixed Risk Weights

| Asset Class | Risk Weight | Rationale |
|-------------|------------|-----------|
| Retail | 75% | Diversified, granular portfolios |
| Residential Mortgage | 35% | Secured by real property, ≤80% LTV |
| Commercial RE | 100% | Income-producing real estate |
| Equity (banking book) | 250% | High volatility, subordinated claim |

## Capital Adequacy Ratios

### Function: `calculate_capital_ratios(portfolio, total_rwa)`

Computes the full Basel III capital adequacy stack:

| Ratio | Formula | Minimum | With Buffers |
|-------|---------|---------|-------------|
| CET1 Ratio | CET1 / RWA | 4.5% | 8.0% (incl. conservation + G-SIB) |
| Tier 1 Ratio | (CET1 + AT1) / RWA | 6.0% | — |
| Total Capital Ratio | (CET1 + AT1 + T2) / RWA | 8.0% | — |
| Leverage Ratio | Tier 1 / Total Exposure | 3.0% | — |

### Capital Buffer Stack

The code defines these as constants:

```python
CET1_MINIMUM        = 0.045    # 4.5%
CONSERVATION_BUFFER  = 0.025    # 2.5% — must be CET1
GSIB_SURCHARGE       = 0.010    # 1.0% — Bucket 1
TARGET_CET1_RATIO   = 0.080    # 4.5% + 2.5% + 1.0% = 8.0%
```

The **TARGET_CET1_RATIO** of 8.0% is used throughout the optimizer and stress testing as the minimum acceptable CET1 ratio. It consists of:

- **4.5%** — Hard minimum (Pillar 1)
- **2.5%** — Capital Conservation Buffer (CCB) — breaching this triggers restrictions on dividend distributions
- **1.0%** — G-SIB surcharge (assumed Bucket 1)

### Key Output Fields

The `calculate_capital_ratios()` function returns:

- **`rwa_capacity_mm`**: Maximum additional RWA the bank can take before breaching the CET1 target. Calculated as `(CET1 / TARGET_CET1_RATIO) - current_RWA`. This is the primary input to the optimizer's capital constraint.

- **`mda_restricted`**: Boolean flag indicating whether the bank's CET1 is below the Maximum Distributable Amount threshold (`CET1_MINIMUM + CONSERVATION_BUFFER = 7.0%`). If `True`, the bank faces restrictions on dividends, AT1 coupon payments, and variable remuneration.

- **`cet1_headroom_mm`**: Dollar amount of CET1 above the target requirement. A positive value means there is surplus capital; negative means additional capital must be raised or RWA reduced.

## Return-on-RWA (RoRWA)

### Function: `calculate_rorwa(positions)`

RoRWA is the **fundamental capital efficiency metric** used by bank strats to rank positions and allocate scarce capital:

```
RoRWA = Expected Return / Risk Weight
```

**Interpretation:**
A position with expected return 5.5% and risk weight 20% has RoRWA = 0.275×. A position with return 13% and risk weight 100% has RoRWA = 0.130×. The first position generates more economic return per unit of regulatory capital consumed, and should be grown at the expense of the second.

The function returns positions sorted by RoRWA descending, with each entry including:
- `capital_charge`: `RWA × TARGET_CET1_RATIO` — the dollar amount of CET1 "tied up" by this position

**Note:** Sovereign bonds rated AAA-AA have RoRWA = infinity because their risk weight is 0%. They generate return without consuming any capital. This is why the optimizer aggressively grows sovereign holdings — they are "free" from a capital perspective.

## Marginal RWA Impact

### Function: `marginal_rwa_impact(portfolio, new_position)`

Pre-trade capital check. Before booking a new trade, this function computes:

1. **`delta_rwa_mm`**: Additional RWA from the new trade
2. **`delta_cet1_ratio`**: How the CET1 ratio would change
3. **`implied_capital_cost`**: `delta_RWA × TARGET_CET1 × 12%` — the economic cost of tying up capital (at a 12% cost of equity)
4. **`hurdle_return`**: Minimum return the trade must generate to be capital-accretive: `cost_of_equity × TARGET_CET1 × risk_weight`
5. **`is_accretive`**: `True` if the trade's expected return exceeds the hurdle

**Example:** A BBB-rated corporate loan with 75% risk weight requires a minimum return of `0.12 × 0.08 × 0.75 = 0.72%` to cover its capital cost. Any return above 0.72% is economically accretive.
