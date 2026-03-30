# SA-CCR: Standardized Approach for Counterparty Credit Risk

**Source file:** `gs_resource_optimizer/models/sacr.py`
**Regulatory reference:** BCBS d424 (SA-CCR, March 2014; implemented January 2022)

## Background

SA-CCR replaced the Current Exposure Method (CEM) and Standardised Method (SM) for calculating the Exposure at Default (EAD) of derivative positions. It is the current Basel III/IV standard for measuring counterparty credit risk.

The key innovation of SA-CCR over CEM is that it:
- Recognizes **netting** within legal netting agreements
- Uses **risk-sensitive supervisory factors** by asset class
- Captures **correlation** between trades in the same asset class bucket
- Includes a **multiplier** that reduces PFE when the portfolio is out-of-the-money

## Master Formula

```
EAD = α × (RC + PFE)
```

Where:
- **α = 1.4** — Regulatory scaling factor (accounts for wrong-way risk and model uncertainty)
- **RC** — Replacement Cost (current exposure net of margin)
- **PFE** — Potential Future Exposure (forward-looking risk measure)

## Replacement Cost (RC)

For a margined netting set:

```
RC = max(V − C, 0)
```

Where:
- **V** = Net mark-to-market value (sum of all `replacement_cost` fields in the netting set)
- **C** = Margin threshold / collateral posted (`margin_threshold` on `NettingSet`)

**Implementation:** `calculate_sacr()` at line 157–160 of `sacr.py`

If V > C (portfolio is in-the-money above the threshold), there is positive replacement cost. If V ≤ C, RC = 0 and the multiplier will also reduce PFE.

## Potential Future Exposure (PFE)

```
PFE = Multiplier × AggregateAddOn
```

### Trade-Level Add-On

Each derivative trade contributes an add-on:

```
AddOn_i = SF_i × d_i × MF_i
```

Where:
- **SF_i** — Supervisory Factor (from `SUPERVISORY_FACTORS` table)
- **d_i** — Adjusted Notional
- **MF_i** — Maturity Factor

**Implementation:** `trade_level_addon()` at line 94 of `sacr.py`

### Supervisory Factors

From BCBS d424 Table 2, these represent the expected volatility of each asset class:

| Asset Class | Factor | Interpretation |
|-------------|--------|----------------|
| Interest Rate | 0.50% | Low vol (rates move slowly) |
| FX | 4.0% | Moderate FX volatility |
| Credit IG | 0.50% | IG spread changes are small |
| Credit SG | 5.0% | HY spreads are volatile |
| Equity | 32% | High equity volatility |
| Commodity Energy | 40% | Extreme commodity vol |
| Commodity Metals | 18% | Moderate commodity vol |

### Maturity Factor

For **margined** trades (CSA in place):
```
MF = sqrt(MPOR / 250)
```
Where MPOR = Margin Period of Risk (typically 10 business days for standard CSAs).

For **unmargined** trades:
```
MF = sqrt(min(M, 1 year))
```
Where M = remaining maturity in years.

**Implementation:** `maturity_factor()` at line 54 of `sacr.py`

### Adjusted Notional

For **interest rate** derivatives, the adjusted notional uses supervisory duration:

```
d = delta_notional × SD(S, E)
SD(S, E) = (exp(-0.05 × S) − exp(-0.05 × E)) / 0.05
```

Where S = start date and E = end date (maturity) in years. This converts interest rate notional into a duration-adjusted measure.

For **all other** asset classes, the adjusted notional is simply the `delta_notional` (risk-adjusted notional that incorporates option delta for non-linear positions).

**Implementation:** `adjusted_notional()` at line 81, `supervisory_duration()` at line 68

### Add-On Aggregation with Correlation

Within each asset class bucket, individual add-ons are aggregated using supervisory correlation:

```
AddOn_bucket = sqrt( ρ² × (Σ AddOn_i)² + (1 − ρ²) × Σ AddOn_i² )
```

This formula decomposes the aggregate into:
- **Systematic component**: `ρ² × (Σ AddOn_i)²` — all trades moving together
- **Idiosyncratic component**: `(1 − ρ²) × Σ AddOn_i²` — independent trade-level risk

When ρ = 1 (perfect correlation), `AddOn_bucket = |Σ AddOn_i|` — full offset possible.
When ρ = 0 (independence), `AddOn_bucket = sqrt(Σ AddOn_i²)` — Pythagorean aggregation.

The final `AggregateAddOn` is the **sum across all asset class buckets** (no cross-bucket netting).

**Implementation:** `aggregate_addons()` at line 113 of `sacr.py`

### PFE Multiplier

The multiplier reduces PFE when the netting set is deeply out-of-the-money:

```
multiplier = min(1, 0.05 + 0.95 × exp((V − C) / (2 × 0.95 × AggAddOn)))
```

- When V − C is large and positive (in-the-money), multiplier ≈ 1.0 (no reduction)
- When V − C is deeply negative (out-of-the-money), multiplier approaches the floor of 0.05
- This captures the economic reality that a deeply OTM portfolio has less future exposure risk

**Implementation:** Lines 168–172 of `sacr.py`

## CCR RWA

Once EAD is computed, it is converted to risk-weighted assets:

```
CCR_RWA = EAD × Counterparty_Risk_Weight
```

The code uses a simplified 50% risk weight (equivalent to an A-rated bank counterparty under the ECRA). In production, this would use the counterparty's actual risk weight from the credit risk tables.

## Portfolio-Level Aggregation

`calculate_portfolio_sacr(netting_sets)` iterates over all netting sets and sums EAD and RWA:

```python
total_ead = Σ EAD_j   for each netting set j
total_rwa = Σ RWA_j
```

**No cross-netting-set offset is allowed** — each netting set is computed independently. This reflects the legal reality that netting is only enforceable within a single netting agreement.

## Worked Example

Consider the JPMorgan Chase netting set in the demo portfolio (4 interest rate swaps):

| Trade | Notional | Maturity | MTM |
|-------|----------|----------|-----|
| IRS 5Y Receiver | $10,000mm | 5Y | +$120mm |
| IRS 10Y Payer | $15,000mm | 10Y | -$80mm |
| IRS 2Y Receiver | $8,000mm | 2Y | +$45mm |
| IRS 30Y Payer | $5,000mm | 30Y | -$200mm |

1. **V** = 120 + (-80) + 45 + (-200) = **-$115mm**
2. **C** = $500mm (margin threshold)
3. **RC** = max(-115 - 500, 0) = **$0** (deeply OTM)
4. **Add-ons**: Each trade's add-on uses `SF=0.005`, maturity factor, and supervisory duration
5. **Multiplier** < 1.0 because V - C < 0 (portfolio is OTM, PFE is reduced)
6. **EAD** = 1.4 × (0 + multiplier × AggAddOn)
