# Data Model

**Source file:** `gs_resource_optimizer/models/portfolio.py`

The data model defines three core dataclasses and five enums that represent a bank's balance sheet for regulatory capital and liquidity analysis.

## Enums

### `AssetClass`
Classifies positions into Basel III exposure categories that determine which risk weight table is used:

| Value | Description | Risk Weight Source |
|-------|-------------|-------------------|
| `SOVEREIGN` | Government bonds, central bank claims | `SOVEREIGN_RISK_WEIGHTS` in `basel3.py` |
| `FINANCIAL_INSTITUTION` | Bank exposures, covered bonds | `BANK_RISK_WEIGHTS` |
| `CORPORATE` | Investment-grade and high-yield loans | `CORPORATE_RISK_WEIGHTS` |
| `RETAIL` | Consumer credit cards, auto loans | Fixed 75% |
| `RESIDENTIAL_MORTGAGE` | Mortgage book | Fixed 35% |
| `COMMERCIAL_RE` | CRE / CMBS | Fixed 100% |
| `EQUITY` | Listed equities, PE investments | Fixed 250% |
| `DERIVATIVES` | Handled by SA-CCR, not credit SA | Placeholder 100% |

### `RatingCategory`
Maps to Basel III external credit assessment buckets. Each asset class has a lookup table that maps these to risk weights:

| Value | Example S&P Ratings |
|-------|-------------------|
| `AAA_AA` | AAA, AA+, AA, AA- |
| `A` | A+, A, A- |
| `BBB` | BBB+, BBB, BBB- |
| `BB_B` | BB+, BB, BB-, B+, B, B- |
| `BELOW_B` | CCC and below |
| `UNRATED` | No external rating |

### `HQLACategory`
Basel III Liquidity Coverage Ratio classification. Determines the haircut applied when counting an asset toward the HQLA buffer:

| Category | Haircut | Eligible Assets |
|----------|---------|-----------------|
| `LEVEL_1` | 0% | Cash, central bank reserves, 0%-RW sovereign bonds |
| `LEVEL_2A` | 15% | 20%-RW sovereign bonds, AA- covered bonds |
| `LEVEL_2B_RMBS` | 25% | Residential mortgage-backed securities |
| `LEVEL_2B_CORPORATE` | 50% | A+/A- rated corporate bonds |
| `LEVEL_2B_EQUITY` | 50% | Common equity shares in major indices |
| `NON_HQLA` | 100% (ineligible) | Everything else |

Haircuts are stored in the `HQLA_HAIRCUTS` dictionary and used in both the LCR calculation (`liquidity.py:calculate_hqla`) and the optimizer's pre-computed coefficient vectors.

### `FundingType`
Classifies the liability/funding behind each asset position. Used by both LCR (outflow rates) and NSFR (ASF factors):

| Type | LCR Outflow Rate | NSFR ASF Factor | Description |
|------|-----------------|-----------------|-------------|
| `RETAIL_STABLE` | 3% | 95% | Insured retail deposits |
| `RETAIL_LESS_STABLE` | 10% | 90% | Uninsured retail deposits |
| `SMALL_BIZ_STABLE` | 5% | 95% | Small business operational |
| `SMALL_BIZ_LESS_STABLE` | 10% | 90% | Small business non-operational |
| `OPERATIONAL_DEPOSIT` | 25% | 50% | Clearing, custody, cash mgmt |
| `NON_OPERATIONAL_FINANCIAL` | 100% | 0% | Unsecured financial institution |
| `UNSECURED_WHOLESALE` | 75% | 50% | Non-financial wholesale |
| `SECURED_LEVEL1` | 0% | 0% | Secured by Level 1 HQLA |
| `SECURED_LEVEL2A` | 15% | 0% | Secured by Level 2A HQLA |
| `SECURED_OTHER` | 25% | 50% | Other secured |
| `EQUITY` | 0% | 100% | Equity capital |
| `TIER1_CAPITAL` | 0% | 100% | CET1 + AT1 |
| `TIER2_CAPITAL` | 0% | 100% | Subordinated debt |

### `DerivativeType`
Used exclusively by SA-CCR to look up supervisory factors and correlations:

| Type | Supervisory Factor | Correlation |
|------|--------------------|-------------|
| `INTEREST_RATE` | 0.50% | 50% |
| `FX` | 4.0% | 15% |
| `CREDIT_IG` | 0.50% | 50% |
| `CREDIT_SG` | 5.0% | 50% |
| `EQUITY` | 32% | 80% |
| `COMMODITY_ENERGY` | 40% | 40% |
| `COMMODITY_METALS` | 18% | 40% |
| `COMMODITY_OTHER` | 18% | 40% |

## Core Dataclasses

### `Position`

Represents a single on-balance-sheet position or derivative trade. This is the atomic unit of the portfolio.

**Required fields:**

| Field | Type | Unit | Description |
|-------|------|------|-------------|
| `id` | `str` | — | Unique identifier (e.g. `"SOV-001"`) |
| `name` | `str` | — | Human-readable name (e.g. `"US Treasuries 2Y"`) |
| `asset_class` | `AssetClass` | — | Exposure category for risk weighting |
| `rating` | `RatingCategory` | — | External credit rating bucket |
| `notional` | `float` | USD millions | Face value / principal amount |
| `maturity_years` | `float` | years | Time to maturity |
| `expected_return` | `float` | decimal | Annual return (e.g. `0.05` = 5%) |

**Optional fields (with defaults):**

| Field | Default | Purpose |
|-------|---------|---------|
| `hqla_category` | `NON_HQLA` | LCR eligibility classification |
| `is_encumbered` | `False` | If `True`, excluded from HQLA (pledged as collateral) |
| `is_trading_book` | `False` | Book classification (banking vs trading) |
| `is_derivative` | `False` | Derivative flag — routes to SA-CCR instead of credit SA |
| `derivative_type` | `FX` | SA-CCR asset class (only used when `is_derivative=True`) |
| `replacement_cost` | `0.0` | Current MTM value in USD mm (derivatives only) |
| `delta_notional` | `0.0` | Risk-adjusted notional for SA-CCR add-on calculation |
| `is_margined` | `True` | Whether CSA/margin agreement applies |
| `start_years` | `0.0` | Accrual start for IR trades (supervisory duration input) |
| `funding_type` | `UNSECURED_WHOLESALE` | Liability type backing this asset |
| `residual_maturity_funding` | `0.5` | Remaining maturity of the funding in years |
| `min_notional` | `0.0` | Lower bound for optimizer |
| `max_notional` | `inf` | Upper bound for optimizer |
| `sector` | `"other"` | Sector label for concentration limits |

**Computed properties:**

- `effective_notional` → `notional * (1 - haircut)` — HQLA-adjusted value
- `annual_pnl` → `notional * expected_return` — Expected annual P&L in USD mm

### `NettingSet`

Groups derivative positions under a single ISDA netting agreement. SA-CCR computes EAD at the netting-set level because trades within a netting set can offset each other.

| Field | Type | Description |
|-------|------|-------------|
| `id` | `str` | Netting set identifier |
| `counterparty` | `str` | Legal entity name of the counterparty |
| `positions` | `List[Position]` | Derivative positions in this set |
| `margin_threshold` | `float` | Margin threshold amount in USD mm |
| `minimum_transfer_amount` | `float` | MTA in USD mm |
| `is_margined` | `bool` | Whether a CSA is in place |

**Computed property:** `net_mtm` → sum of `replacement_cost` across all positions.

### `Portfolio`

Top-level container holding all positions, netting sets, and the regulatory capital stack.

| Field | Type | Description |
|-------|------|-------------|
| `positions` | `List[Position]` | All positions (assets) |
| `netting_sets` | `List[NettingSet]` | Derivative netting sets |
| `cet1_capital` | `float` | Common Equity Tier 1 capital (USD mm) |
| `additional_tier1` | `float` | Additional Tier 1 instruments (USD mm) |
| `tier2_capital` | `float` | Tier 2 subordinated debt (USD mm) |
| `hqla_buffer` | `float` | External HQLA not in positions (cash at central bank) |

**Computed properties:**

- `tier1_capital` → `cet1_capital + additional_tier1`
- `total_capital` → `cet1_capital + additional_tier1 + tier2_capital`
- `total_notional` → sum of all position notionals
- `total_annual_pnl` → sum of all position `annual_pnl`

**Filter methods:**

- `get_positions_by_class(asset_class)` — filter by asset class
- `get_non_derivative_positions()` — banking book positions
- `get_derivative_positions()` — derivative trades
- `get_hqla_positions()` — HQLA-eligible, unencumbered positions

## Design Rationale

### Why a single `Position` class for both loans and derivatives?

The optimizer needs to operate on a single flat vector of notionals. Using a unified `Position` class — with derivative-specific fields defaulting to zero — allows the optimizer to treat all positions identically through its vectorized coefficient arrays. Derivative-specific logic (SA-CCR) checks `is_derivative` and branches accordingly.

### Why `funding_type` on the asset side?

In a real bank, liabilities fund assets. Each asset position carries metadata about *how it is funded* (`funding_type`, `residual_maturity_funding`). This allows the LCR outflow calculation and NSFR ASF calculation to be computed directly from the position list without maintaining a separate liability model. This is a simplification — a production system would have explicit liability positions — but it captures the essential funding stability dynamics needed for the optimization.

### Why `min_notional` and `max_notional` on positions?

These bounds encode business constraints:
- Regulatory requirements (e.g. minimum HQLA holdings)
- Committed credit facilities that cannot be unwound
- Market capacity limits (maximum realistic size for a position)

The optimizer respects these as variable bounds in the SLSQP formulation.
