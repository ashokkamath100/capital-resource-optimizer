# Synthetic Data Generator

**Source file:** `gs_resource_optimizer/utils/data_generator.py`

## Purpose

The data generator creates a **realistic but synthetic** portfolio of a mid-large G-SIB (Global Systemically Important Bank), calibrated to approximate real-world parameters. It enables the full framework to run end-to-end without external data dependencies, making the project self-contained for demonstration and testing.

## Portfolio Calibration

### Capital Stack

| Component | Value | Rationale |
|-----------|-------|-----------|
| CET1 Capital | $50,000mm ($50bn) | Mid-range for large US BHCs (JPM ~$220bn, Citi ~$120bn) |
| Additional Tier 1 | $8,000mm | ~16% of CET1 (typical AT1/CET1 ratio) |
| Tier 2 Capital | $12,000mm | ~24% of CET1 |
| Total Capital | $70,000mm | |
| HQLA Buffer | $15,000mm | External cash/central bank reserves not in positions |

### Portfolio Composition

The generator creates **36 positions** across 7 asset classes, plus **4 derivative netting sets** with 13 trades total.

**Total notional: ~$257 billion**

## Asset Class Breakdown

### 1. Sovereign Bonds (6 positions, ~$106bn)

```python
sovereigns = [
    ("US Treasuries 2Y",  AAA_AA, $40,000mm, 2Y,  4.50%, LEVEL_1, "sovereign"),
    ("US Treasuries 10Y", AAA_AA, $30,000mm, 10Y, 4.20%, LEVEL_1, "sovereign"),
    ("German Bunds 5Y",   AAA_AA, $15,000mm, 5Y,  3.50%, LEVEL_1, "sovereign"),
    ("UK Gilts 7Y",       AAA_AA, $10,000mm, 7Y,  3.80%, LEVEL_1, "sovereign"),
    ("Japan JGBs 10Y",    AAA_AA, $8,000mm,  10Y, 2.00%, LEVEL_1, "sovereign"),
    ("Brazil Sov Bonds",  BB_B,   $3,000mm,  5Y,  8.50%, NON_HQLA, "EM"),
]
```

**Design choices:**
- First five are all AAA-AA rated → 0% risk weight, Level 1 HQLA → zero capital consumption, full liquidity credit
- Brazil bonds are BB-B → 100% risk weight, not HQLA-eligible → capital-consuming EM exposure
- Funded by secured repos (`SECURED_LEVEL1`) with random maturities 0.25–2.0 years
- Optimizer bounds: 20%–200% of original notional (can shrink to 20% but double in size)

### 2. Financial Institution Exposures (6 positions, ~$22bn)

```python
banks = [
    ("JPMorgan Senior",   A,      $5,000mm, 3Y,  6.50%),
    ("Prime Bank Senior", A,      $4,500mm, 2Y,  6.80%),
    ("Deutsche Bank Sr",  BBB,    $3,000mm, 1.5Y, 9.00%),
    ("UBS Covered Bond",  AAA_AA, $6,000mm, 5Y,  4.00%),
    ("MUFG Subordinated", BBB,    $2,000mm, 5Y,  9.50%),
    ("Barclays AT1",      BB_B,   $1,500mm, 10Y, 11.00%),
]
```

**Design choices:**
- Mix of A-rated senior (30% RW), BBB subordinated (50% RW), BB-B AT1 (100% RW)
- UBS Covered Bond is Level 2A HQLA (15% haircut)
- **Key feature:** First three positions have very short-term funding (1, 3, 7 days) as `NON_OPERATIONAL_FINANCIAL` — these generate 100% LCR outflows and drive the LCR constraint
- Last three have term funding (0.5–2.0 years) as `UNSECURED_WHOLESALE`
- This funding structure creates the tension between short-term liquidity needs and profitability that the optimizer must balance

### 3. Investment-Grade Corporates (10 positions, ~$45.5bn)

```python
ig_corps = [
    ("Apple Term Loan",     AAA_AA, $4,000mm, 3Y,   5.50%, "technology"),
    ("Microsoft Revolver",  AAA_AA, $3,500mm, 2Y,   5.20%, "technology"),
    ("Amazon Bond",         A,      $5,000mm, 5Y,   7.00%, "technology"),
    ("ExxonMobil Term",     A,      $4,500mm, 4Y,   7.20%, "energy"),
    ("Shell Revolving",     A,      $3,000mm, 3Y,   6.80%, "energy"),
    ("JPM Bridge Loan",     A,      $8,000mm, 0.5Y, 11.00%, "financials"),
    ("Healthcare IG",       BBB,    $6,000mm, 7Y,   8.50%, "healthcare"),
    ("Telecom IG Corp",     BBB,    $4,000mm, 5Y,   8.00%, "telecom"),
    ("Consumer Staples",    A,      $3,500mm, 4Y,   7.50%, "consumer"),
    ("Industrial Corp",     BBB,    $4,000mm, 6Y,   8.20%, "industrial"),
]
```

**Design choices:**
- Spans 7 sectors for concentration constraint testing
- AAA-AA corporates (20% RW) have the highest RoRWA among non-sovereign positions
- JPM Bridge Loan: short maturity (6 months), high return (11%) — represents a typical IB bridge financing
- Funded by unsecured wholesale with 0.5–3.0 year maturities

### 4. High-Yield / Leveraged Lending (4 positions, ~$10.7bn)

```python
hy_corps = [
    ("LBO Financing A",    BB_B,    $3,000mm, 7Y,  13.00%, "private_equity"),
    ("HY Energy Bond",     BB_B,    $2,500mm, 5Y,  12.50%, "energy"),
    ("Distressed RE Loan", BELOW_B, $1,200mm, 3Y,  16.00%, "real_estate"),
    ("Leveraged Revolver", BB_B,    $4,000mm, 6Y,  14.00%, "private_equity"),
]
```

**Design choices:**
- High returns (12.5–16%) but heavy capital consumption (100–150% RW)
- Distressed RE at 150% RW (Below B rating) → worst capital efficiency
- Min notional = 0 for these positions — optimizer can fully exit them
- Tests whether high absolute returns justify high capital costs

### 5. Retail & Mortgage Book (5 positions, ~$55bn)

```python
retail = [
    ("Residential Mortgages Prime", AAA_AA, $25,000mm, 25Y, 5.50%, LEVEL_2B_RMBS),
    ("Residential Mortgages NonQM", BBB,    $8,000mm,  20Y, 7.50%, NON_HQLA),
    ("Credit Card Portfolio",       Unrated,$12,000mm, 3Y,  13.00%, NON_HQLA),
    ("Auto Loans ABS",             AAA_AA, $6,000mm,  4Y,  6.00%, LEVEL_2B_CORPORATE),
    ("Student Loans",              Unrated, $4,000mm,  10Y, 6.50%, NON_HQLA),
]
```

**Design choices:**
- Prime mortgages are Level 2B RMBS (25% haircut) — provides HQLA with moderate haircut
- Credit cards at 13% return but 75% RW (retail) — high absolute return, moderate capital efficiency
- Funded by retail stable deposits (3% outflow, 95% ASF factor) — the most stable funding
- Min notional = 50% of original — can't exit retail portfolios quickly

### 6. Commercial Real Estate (3 positions, ~$12.5bn)

```python
cre = [
    ("NYC Office CMBS",     BBB, $5,000mm, 7Y,  9.00%, "real_estate"),
    ("Industrial REIT Loan", BBB, $3,500mm, 5Y,  8.50%, "real_estate"),
    ("Multifamily CRE",     A,   $4,000mm, 10Y, 8.00%, "real_estate"),
]
```

All 100% risk weight regardless of rating (CRE-specific treatment). Susceptible to adverse and severely adverse scenarios (-3% to -6% return shock).

### 7. Equity Investments (2 positions, ~$5bn)

```python
equities = [
    ("Listed Equity Book",   Unrated, $3,000mm, 1Y, 10.00%),
    ("PE / Illiquid Equity", Unrated, $2,000mm, 7Y, 15.00%),
]
```

250% risk weight — most capital-intensive positions. Despite high returns (10–15%), the RoRWA (0.04×–0.06×) is poor compared to IG corporates.

## Derivative Netting Sets

### Function: `generate_netting_sets(seed=42)`

Creates 4 netting sets with 13 derivative trades:

### NS-RATES-001: JPMorgan Chase (Interest Rate Swaps)

| Trade | Notional | Maturity | MTM |
|-------|----------|----------|-----|
| IRS 5Y Receiver | $10,000mm | 5Y | +$120mm |
| IRS 10Y Payer | $15,000mm | 10Y | -$80mm |
| IRS 2Y Receiver | $8,000mm | 2Y | +$45mm |
| IRS 30Y Payer | $5,000mm | 30Y | -$200mm |

Margin threshold: $500mm. Net MTM: -$115mm (out-of-the-money overall).

### NS-FX-001: Deutsche Bank (FX Forwards)

| Trade | Notional | Maturity | MTM |
|-------|----------|----------|-----|
| FX Fwd 6M | $2,000mm | 0.5Y | +$15mm |
| FX Fwd 12M | $3,500mm | 1Y | -$25mm |
| FX Fwd 24M | $1,800mm | 2Y | +$8mm |

Margin threshold: $100mm.

### NS-CDS-001: Prime Broker (Credit Derivatives)

| Trade | Notional | Maturity | Type | MTM |
|-------|----------|----------|------|-----|
| CDS IG 5Y | $1,000mm | 5Y | Credit IG | +$12mm |
| CDS SG 5Y | $500mm | 5Y | Credit SG | -$35mm |
| CDS IG 3Y | $800mm | 3Y | Credit IG | +$5mm |

Margin threshold: $50mm. Mix of IG and SG supervisory factors.

### NS-EQ-001: Morgan Stanley (Equity Swaps)

| Trade | Notional | Maturity | MTM |
|-------|----------|----------|-----|
| Equity Swap 1Y | $1,500mm | 1Y | +$80mm |
| Equity Swap 2Y | $2,000mm | 2Y | -$120mm |

Margin threshold: $200mm. High supervisory factor (32%) drives large add-on.

## Reproducibility

Both functions accept a `seed` parameter for deterministic output:

```python
portfolio    = generate_synthetic_portfolio(seed=42)
netting_sets = generate_netting_sets(seed=42)   # Uses seed+1 internally
```

The random number generator (`np.random.default_rng(seed)`) is used only for:
- Funding maturity jitter (within specified ranges)
- This ensures slightly different funding profiles across positions while maintaining reproducibility

All notionals, returns, ratings, and structural parameters are hardcoded — only the funding maturity is randomized.
