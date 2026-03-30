# Regulatory Reference

This document maps every calculation in the codebase to its authoritative regulatory source. Use this as a cross-reference when discussing the project's methodology in interviews or presentations.

---

## BCBS d457 — Basel III: Finalising Post-Crisis Reforms (December 2017)

**Code:** `models/basel3.py`

The revised standardized approach for credit risk, effective January 2023.

### Risk Weight Tables

| Code Constant | BCBS Reference | Section |
|--------------|----------------|---------|
| `SOVEREIGN_RISK_WEIGHTS` | Table 1 — Exposures to sovereigns and central banks | CRE20.7 |
| `BANK_RISK_WEIGHTS` | Table 5 — External Credit Risk Assessment Approach | CRE20.17 |
| `CORPORATE_RISK_WEIGHTS` | Table 6 — General corporate exposures | CRE20.28 |
| Retail: 75% | Regulatory retail portfolio | CRE20.44 |
| Residential mortgage: 35% | Risk weight for LTV ≤ 80% | CRE20.71 |
| Commercial RE: 100% | Income-producing real estate | CRE20.85 |
| Equity (banking book): 250% | Speculative equity holdings | CRE20.52(3) |

### Capital Ratios

| Code Constant | Value | BCBS Reference |
|--------------|-------|----------------|
| `CET1_MINIMUM` | 4.5% | CAP10.3(1) — Minimum CET1 capital ratio |
| `TIER1_MINIMUM` | 6.0% | CAP10.3(2) — Minimum Tier 1 capital ratio |
| `TOTAL_CAPITAL_MIN` | 8.0% | CAP10.3(3) — Minimum total capital ratio |
| `CONSERVATION_BUFFER` | 2.5% | RBC25.2 — Capital conservation buffer |
| `GSIB_SURCHARGE` | 1.0% | RBC25.7 — G-SIB additional loss absorbency (Bucket 1) |

### Maximum Distributable Amount (MDA)

When CET1 falls below `CET1_MINIMUM + CONSERVATION_BUFFER = 7.0%`, the bank faces restrictions on distributions:

| CET1 Range | Max Distribution |
|-----------|-----------------|
| ≥ 7.0% | No restriction |
| 6.375%–7.0% | 60% of earnings |
| 5.75%–6.375% | 40% |
| 5.125%–5.75% | 20% |
| < 5.125% | 0% |

**Code reference:** `mda_restricted` flag in `calculate_capital_ratios()` (line 195 of `basel3.py`)

### Leverage Ratio

```
Leverage Ratio = Tier 1 Capital / Total Exposure Measure ≥ 3%
```

**BCBS reference:** LEV10 — Leverage ratio framework. The code uses a simplified total exposure = total notional (ignoring off-balance-sheet items and derivative exposure add-ons).

---

## BCBS d424 — SA-CCR (March 2014, effective January 2022)

**Code:** `models/sacr.py`

### Master Formula

```
EAD = α × (RC + PFE)
```

| Symbol | Code | BCBS Reference |
|--------|------|----------------|
| α = 1.4 | `ALPHA` | CRE52.2 — Regulatory alpha factor |
| RC = max(V − C, 0) | `calculate_sacr()` line 160 | CRE52.7 — Replacement cost for margined NS |
| PFE = multiplier × AggAddOn | line 174 | CRE52.14 — Potential future exposure |

### Replacement Cost (Margined)

```
RC = max(V − C, TH + MTA − NICA, 0)
```

The code uses the simplified form `max(V − C, 0)` where C = margin threshold. The full formula includes independent collateral amount (NICA) which is set to 0 in the demo.

**BCBS reference:** CRE52.7

### Maturity Factor

| Condition | Formula | Code Line | BCBS Reference |
|-----------|---------|-----------|----------------|
| Margined | MF = √(MPOR / 250) | line 63 | CRE52.49(2) |
| Unmargined | MF = √(min(M, 1)) | line 65 | CRE52.49(1) |

Standard MPOR = 10 business days for bilateral CSAs.

### Supervisory Factors (Table 2)

**BCBS reference:** CRE52.46

| Asset Class | Code Key | Factor |
|-------------|----------|--------|
| Interest Rate | `interest_rate` | 0.50% |
| Foreign Exchange | `fx` | 4.0% |
| Credit (IG) | `credit_ig` | 0.50% |
| Credit (SG) | `credit_sg` | 5.0% |
| Equity (single name) | `equity` | 32% |
| Commodity (electricity) | `commodity_energy` | 40% |
| Commodity (metals) | `commodity_metals` | 18% |

### Supervisory Duration (Interest Rates Only)

```
SD(S, E) = (e^(-0.05S) − e^(-0.05E)) / 0.05
```

**Code:** `supervisory_duration()` at line 68
**BCBS reference:** CRE52.42 — Adjusted notional for interest rate trades

### Add-On Aggregation

Within an asset class bucket:

```
AddOn_bucket = √(ρ² × (Σ AddOn_i)² + (1 − ρ²) × Σ AddOn_i²)
```

**Code:** `aggregate_addons()` at line 113
**BCBS reference:** CRE52.51 — Aggregation within hedging sets

### PFE Multiplier

```
multiplier = min(1, floor + (1 − floor) × exp(V / (2 × (1 − floor) × AggAddOn)))
```

Where floor = 0.05.

**Code:** Lines 168–172
**BCBS reference:** CRE52.20 — Multiplier formula

---

## BCBS d238 — Liquidity Coverage Ratio (January 2013)

**Code:** `models/liquidity.py` (LCR section)

### Master Formula

```
LCR = Stock of HQLA / Total net cash outflows over 30 days ≥ 100%
```

**BCBS reference:** LCR10.1

### HQLA Classification and Haircuts

| Level | Code Constant | Haircut | BCBS Reference |
|-------|--------------|---------|----------------|
| Level 1 | `LEVEL_1` | 0% | LCR20.3 |
| Level 2A | `LEVEL_2A` | 15% | LCR20.11 |
| Level 2B (RMBS) | `LEVEL_2B_RMBS` | 25% | LCR20.18(1) |
| Level 2B (Corporate/Equity) | `LEVEL_2B_CORPORATE/EQUITY` | 50% | LCR20.18(3)(4) |

### HQLA Caps

| Cap | Value | BCBS Reference |
|-----|-------|----------------|
| Level 2 total | ≤ 40% of HQLA | LCR20.21 |
| Level 2B | ≤ 15% of HQLA | LCR20.22 |

**Code:** `calculate_hqla()` at lines 151–161

### Outflow Rates

| Funding Category | Rate | Code Constant | BCBS Reference |
|-----------------|------|---------------|----------------|
| Stable retail deposits | 3% | `RETAIL_STABLE: 0.03` | LCR30.12 |
| Less stable retail | 10% | `RETAIL_LESS_STABLE: 0.10` | LCR30.15 |
| Operational deposits | 25% | `OPERATIONAL_DEPOSIT: 0.25` | LCR30.21 |
| Non-operational (financial) | 100% | `NON_OPERATIONAL_FINANCIAL: 1.00` | LCR30.29(3) |
| Unsecured wholesale | 75% | `UNSECURED_WHOLESALE: 0.75` | LCR30.29(2) |
| Secured (L1 collateral) | 0% | `SECURED_LEVEL1: 0.00` | LCR30.34(1) |

### Inflow Cap

```
Total inflows ≤ 75% × Total outflows
```

**Code:** `INFLOW_CAP_RATIO = 0.75`
**BCBS reference:** LCR40.5

---

## BCBS d295 — Net Stable Funding Ratio (October 2014)

**Code:** `models/liquidity.py` (NSFR section)

### Master Formula

```
NSFR = Available Stable Funding (ASF) / Required Stable Funding (RSF) ≥ 100%
```

**BCBS reference:** NSF10.1

### ASF Factors

| Category | Factor | Code Constant | BCBS Reference |
|----------|--------|---------------|----------------|
| Capital (CET1, AT1, T2) | 100% | `TIER1_CAPITAL: 1.00` | NSF20.5(1) |
| Stable retail deposits | 95% | `RETAIL_STABLE: 0.95` | NSF20.5(3) |
| Less stable retail | 90% | `RETAIL_LESS_STABLE: 0.90` | NSF20.7(2) |
| Operational deposits | 50% | `OPERATIONAL_DEPOSIT: 0.50` | NSF20.9(1) |
| Unsecured wholesale (<1yr) | 50% | `UNSECURED_WHOLESALE: 0.50` | NSF20.9(1) |
| Non-operational financial | 0% | `NON_OPERATIONAL_FINANCIAL: 0.00` | NSF20.11(3) |

### RSF Factors

| Asset Category | Factor | Code Constant | BCBS Reference |
|---------------|--------|---------------|----------------|
| Level 1 HQLA | 5% | `LEVEL_1: 0.05` | NSF30.7(2) |
| Level 2A HQLA | 15% | `LEVEL_2A: 0.15` | NSF30.9 |
| Level 2B HQLA | 25-50% | `LEVEL_2B_*` | NSF30.9 |
| Non-HQLA (all other) | 100% | `NON_HQLA: 1.00` | NSF30.13 |

---

## CCAR / DFAST — Federal Reserve Stress Testing

**Code:** `stress_testing/scenarios.py`

### Regulatory Framework

- **Dodd-Frank Act Section 165(i)** — Requires annual stress tests for BHCs with >$250bn assets
- **12 CFR 252 Subpart F** — Enhanced prudential standards for stress testing
- **FR Y-14A/Q** — Reporting forms for CCAR submissions

### Scenario Calibration

The five built-in scenarios are calibrated to the severity levels published in the Fed's annual supervisory stress test scenarios (2019/2020 vintages):

| Scenario | GDP Shock | Unemployment | Equity Drop | CRE Drop |
|----------|-----------|-------------|-------------|----------|
| Baseline | +2% | 3.5% | 0% | 0% |
| Adverse | -1.5% | 7% | -30% | -15% |
| Severely Adverse | -5% | 10% | -55% | -35% |

The Rate Shock (+300bps) and Liquidity Crisis scenarios are supplementary — they test risks not fully captured by the standard CCAR scenarios.

### Pass/Fail Criteria

A bank passes CCAR if, under every scenario:

| Metric | Minimum | Code Reference |
|--------|---------|----------------|
| CET1 Ratio | 4.5% + 2.5% buffer = 7.0% | `passes_cet1_minimum` |
| LCR | 100% | `passes_lcr` |
| NSFR | 100% | `passes_nsfr` |

**Note:** The actual Fed CCAR additionally evaluates supplementary leverage ratio (≥3%), Tier 1 leverage ratio (≥4%), and Total Capital ratio (≥8%). The code focuses on CET1, LCR, and NSFR as the most commonly binding constraints.

---

## US Implementation References

| US Rule | Basel Standard | Code Module |
|---------|----------------|-------------|
| 12 CFR 217 Subpart D | BCBS d457 (SA credit risk) | `basel3.py` |
| 12 CFR 217 Subpart E (final rule pending) | BCBS d424 (SA-CCR) | `sacr.py` |
| 12 CFR 249 (Regulation WW) | BCBS d238 (LCR) | `liquidity.py` |
| Proposed NSFR rule (2016-14132) | BCBS d295 (NSFR) | `liquidity.py` |
| 12 CFR 252 Subpart F | CCAR/DFAST | `scenarios.py` |

---

## Key Formulas Summary

```
RWA           = Σ Notionalᵢ × Risk_Weightᵢ
CET1_Ratio    = CET1_Capital / Total_RWA
EAD           = 1.4 × (max(V-C, 0) + multiplier × AggAddOn)
LCR           = HQLA / max(Outflows − min(Inflows, 0.75×Outflows), 0)
NSFR          = ASF / RSF
RoRWA         = Expected_Return / Risk_Weight
Economic_PnL  = PnL − RWA × CET1_Target × Cost_of_Equity
Shadow_Price  = Δ(Objective) / Δ(Constraint_RHS)
```
