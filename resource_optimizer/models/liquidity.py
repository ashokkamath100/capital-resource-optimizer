"""
Basel III Liquidity Coverage Ratio (LCR) and Net Stable Funding Ratio (NSFR).

LCR (BCBS d238): Ensures banks have sufficient HQLA to survive a 30-day
stressed outflow scenario. Minimum ratio: 100%.

NSFR (BCBS d295): Ensures banks fund long-term assets with stable funding.
Promotes resilience over a 1-year horizon. Minimum ratio: 100%.

Both metrics are key inputs to the resource optimization framework alongside
capital (RWA) constraints.
"""

import numpy as np
from typing import Dict, List
from .portfolio import (
    Portfolio, Position, NettingSet,
    AssetClass, HQLACategory, FundingType, HQLA_HAIRCUTS,
)


# ─────────────────────────────────────────────────────────────────────────────
# LCR Parameters (BCBS d238)
# ─────────────────────────────────────────────────────────────────────────────

# Cash inflow rates (as fraction of receivable)
LCR_INFLOW_RATES: Dict[str, float] = {
    "loans_to_retail":          0.50,   # 50% inflow recognition
    "loans_to_financial":       1.00,
    "loans_to_non_financial":   0.50,
    "reverse_repo_level1":      0.00,   # Fully rolled, no inflow assumed
    "reverse_repo_level2a":     0.15,
    "reverse_repo_other":       0.50,
    "securities_inflows":       1.00,
    "other_inflows":            0.50,
}

# Cash outflow rates by funding type
LCR_OUTFLOW_RATES: Dict[FundingType, float] = {
    FundingType.RETAIL_STABLE:             0.03,   # 3% (insured, stable)
    FundingType.RETAIL_LESS_STABLE:        0.10,   # 10%
    FundingType.SMALL_BIZ_STABLE:          0.05,
    FundingType.SMALL_BIZ_LESS_STABLE:     0.10,
    FundingType.OPERATIONAL_DEPOSIT:       0.25,   # 25% for operational deposits
    FundingType.NON_OPERATIONAL_FINANCIAL: 1.00,   # 100% run-off for unsecured
    FundingType.UNSECURED_WHOLESALE:       0.75,
    FundingType.SECURED_LEVEL1:            0.00,   # Secured by L1 — no run-off
    FundingType.SECURED_LEVEL2A:           0.15,
    FundingType.SECURED_OTHER:             0.25,
    FundingType.EQUITY:                    0.00,
    FundingType.TIER1_CAPITAL:             0.00,
    FundingType.TIER2_CAPITAL:             0.00,
}

# Level 2 caps (fraction of total HQLA after haircuts)
LEVEL2_CAP       = 0.40   # Level 2A + 2B ≤ 40% of HQLA
LEVEL2B_CAP      = 0.15   # Level 2B ≤ 15% of HQLA
INFLOW_CAP_RATIO = 0.75   # Total inflows ≤ 75% of total outflows

LCR_MINIMUM = 1.00
LCR_TARGET  = 1.10   # Internal buffer above regulatory minimum


# ─────────────────────────────────────────────────────────────────────────────
# NSFR Parameters (BCBS d295)
# ─────────────────────────────────────────────────────────────────────────────

# Available Stable Funding (ASF) factors — liability side
ASF_FACTORS: Dict[FundingType, float] = {
    FundingType.TIER1_CAPITAL:             1.00,
    FundingType.TIER2_CAPITAL:             1.00,
    FundingType.EQUITY:                    1.00,
    FundingType.RETAIL_STABLE:             0.95,   # Stable retail deposits
    FundingType.RETAIL_LESS_STABLE:        0.90,
    FundingType.SMALL_BIZ_STABLE:          0.95,
    FundingType.SMALL_BIZ_LESS_STABLE:     0.90,
    FundingType.OPERATIONAL_DEPOSIT:       0.50,
    FundingType.NON_OPERATIONAL_FINANCIAL: 0.00,
    FundingType.UNSECURED_WHOLESALE:       0.50,   # <1yr maturity
    FundingType.SECURED_LEVEL1:            0.00,
    FundingType.SECURED_LEVEL2A:           0.00,
    FundingType.SECURED_OTHER:             0.50,
}

# Required Stable Funding (RSF) factors — asset side
# Keyed by (HQLACategory, maturity bucket: "short" <6mo, "mid" 6-12mo, "long" >1yr)
RSF_FACTORS: Dict[HQLACategory, float] = {
    HQLACategory.LEVEL_1:          0.05,
    HQLACategory.LEVEL_2A:         0.15,
    HQLACategory.LEVEL_2B_RMBS:    0.25,
    HQLACategory.LEVEL_2B_CORPORATE: 0.50,
    HQLACategory.LEVEL_2B_EQUITY:  0.50,
    HQLACategory.NON_HQLA:         1.00,   # Illiquid assets require full stable funding
}

# Maturity-based RSF adjustments for loan book
LOAN_RSF_BY_MATURITY: Dict[str, Dict[str, float]] = {
    "retail": {
        "short": 0.50,   # <6 months
        "mid":   0.85,   # 6–12 months
        "long":  0.85,   # >12 months
    },
    "wholesale_non_financial": {
        "short": 0.10,
        "mid":   0.50,
        "long":  1.00,
    },
    "financial": {
        "short": 0.10,
        "mid":   0.50,
        "long":  1.00,
    },
}

NSFR_MINIMUM = 1.00
NSFR_TARGET  = 1.05


# ─────────────────────────────────────────────────────────────────────────────
# LCR Calculation
# ─────────────────────────────────────────────────────────────────────────────

def calculate_hqla(portfolio: Portfolio) -> Dict:
    """
    Calculate the HQLA stock from eligible positions plus external buffers.

    Level 2B capped at 15% of HQLA, Level 2A+2B capped at 40%.

    Returns:
        dict with level breakdown and total eligible HQLA.
    """
    level1   = portfolio.hqla_buffer   # External cash / central bank reserves
    level2a  = 0.0
    level2b  = 0.0

    for pos in portfolio.get_hqla_positions():
        notional = pos.notional
        cat      = pos.hqla_category
        haircut  = HQLA_HAIRCUTS[cat]
        eligible = notional * (1 - haircut)

        if cat == HQLACategory.LEVEL_1:
            level1 += eligible
        elif cat == HQLACategory.LEVEL_2A:
            level2a += eligible
        elif cat in (HQLACategory.LEVEL_2B_RMBS, HQLACategory.LEVEL_2B_CORPORATE,
                     HQLACategory.LEVEL_2B_EQUITY):
            level2b += eligible

    # Apply caps before combining
    # Step 1: Uncapped sum
    hqla_uncapped = level1 + level2a + level2b

    # Step 2: Level 2B cap (15% of total)
    level2b_capped = min(level2b, 0.15 * hqla_uncapped) if hqla_uncapped > 0 else 0.0

    # Step 3: Level 2 cap (40% of total)
    level2_total   = level2a + level2b_capped
    level2_capped  = min(level2_total, 0.40 * (level1 + level2_total)) if level1 > 0 else level2_total

    total_hqla = level1 + min(level2_capped, level2a + level2b_capped)

    return {
        "level_1_mm":         level1,
        "level_2a_mm":        level2a,
        "level_2b_mm":        level2b,
        "level_2b_capped_mm": level2b_capped,
        "level_2_capped_mm":  level2_capped,
        "total_hqla_mm":      total_hqla,
    }


def calculate_lcr_outflows(portfolio: Portfolio) -> Dict:
    """
    Calculate 30-day stressed cash outflows.

    Each liability is assigned an outflow rate based on its stability
    (FundingType). Derivative outflows estimated from netting set MTM.
    """
    outflows_by_type: Dict[str, float] = {}
    total_outflows = 0.0

    for pos in portfolio.positions:
        # Only count outflows for liabilities (funding positions)
        # Here we model them as the funding behind each asset
        rate      = LCR_OUTFLOW_RATES.get(pos.funding_type, 0.50)
        # Only short-term funding (<= 30 days) is at risk of run-off
        is_short_funding = pos.residual_maturity_funding <= (30 / 365)
        if is_short_funding:
            outflow = pos.notional * rate
        else:
            outflow = 0.0

        label = pos.funding_type.value
        outflows_by_type[label] = outflows_by_type.get(label, 0.0) + outflow
        total_outflows          += outflow

    # Derivative outflows: net negative MTM × 100% (simplified)
    for pos in portfolio.get_derivative_positions():
        if pos.replacement_cost < 0:
            outflow = abs(pos.replacement_cost)
            outflows_by_type["derivatives"] = outflows_by_type.get("derivatives", 0.0) + outflow
            total_outflows += outflow

    return {
        "by_funding_type":    outflows_by_type,
        "total_outflows_mm":  total_outflows,
    }


def calculate_lcr_inflows(portfolio: Portfolio) -> Dict:
    """
    Calculate 30-day cash inflows from maturing assets.

    Total inflows capped at 75% of outflows to prevent full offset.
    """
    total_inflows = 0.0

    for pos in portfolio.get_non_derivative_positions():
        is_maturing = pos.maturity_years <= (30 / 365)
        if is_maturing:
            # Inflow rate depends on counterparty type
            if pos.asset_class == AssetClass.FINANCIAL_INSTITUTION:
                rate = LCR_INFLOW_RATES["loans_to_financial"]
            elif pos.asset_class in (AssetClass.RETAIL, AssetClass.RESIDENTIAL_MORTGAGE):
                rate = LCR_INFLOW_RATES["loans_to_retail"]
            else:
                rate = LCR_INFLOW_RATES["loans_to_non_financial"]

            total_inflows += pos.notional * rate

    return {
        "total_inflows_mm":    total_inflows,
        "inflow_cap_applied":  False,   # Updated in main function
    }


def calculate_lcr(portfolio: Portfolio) -> Dict:
    """
    Full LCR calculation for the portfolio.

    LCR = HQLA / max(Total Net Cash Outflows, 0)
    Net Cash Outflows = Total Outflows − min(Total Inflows, 75% × Outflows)

    Returns:
        Comprehensive dict with HQLA, outflows, inflows, net outflows, LCR,
        and buffer vs. regulatory minimum.
    """
    hqla_result     = calculate_hqla(portfolio)
    outflow_result  = calculate_lcr_outflows(portfolio)
    inflow_result   = calculate_lcr_inflows(portfolio)

    total_outflows  = outflow_result["total_outflows_mm"]
    raw_inflows     = inflow_result["total_inflows_mm"]

    # Cap inflows at 75% of outflows
    max_inflows     = INFLOW_CAP_RATIO * total_outflows
    capped_inflows  = min(raw_inflows, max_inflows)
    cap_applied     = raw_inflows > max_inflows

    net_outflows    = max(total_outflows - capped_inflows, 0.0)
    total_hqla      = hqla_result["total_hqla_mm"]
    lcr             = total_hqla / net_outflows if net_outflows > 0 else float("inf")
    shortfall       = max(net_outflows - total_hqla, 0.0)

    return {
        "hqla":              hqla_result,
        "outflows":          outflow_result,
        "inflows":           {**inflow_result, "capped_inflows_mm": capped_inflows,
                              "inflow_cap_applied": cap_applied},
        "total_outflows_mm": total_outflows,
        "total_inflows_mm":  capped_inflows,
        "net_outflows_mm":   net_outflows,
        "total_hqla_mm":     total_hqla,
        "lcr":               lcr,
        "lcr_pct":           lcr * 100,
        "lcr_minimum":       LCR_MINIMUM,
        "lcr_target":        LCR_TARGET,
        "passes_minimum":    lcr >= LCR_MINIMUM,
        "passes_target":     lcr >= LCR_TARGET,
        "hqla_shortfall_mm": shortfall,
        "surplus_hqla_mm":   max(total_hqla - net_outflows, 0.0),
    }


# ─────────────────────────────────────────────────────────────────────────────
# NSFR Calculation
# ─────────────────────────────────────────────────────────────────────────────

def calculate_asf(portfolio: Portfolio) -> Dict:
    """
    Calculate Available Stable Funding (ASF).

    ASF = Σ (Liability amount × ASF factor)

    Capital always receives 100% ASF. Liabilities with maturity > 1 year
    receive higher ASF factors than short-term funding.
    """
    # Capital
    asf_capital = (portfolio.cet1_capital * ASF_FACTORS[FundingType.TIER1_CAPITAL] +
                   portfolio.additional_tier1 * ASF_FACTORS[FundingType.TIER1_CAPITAL] +
                   portfolio.tier2_capital * ASF_FACTORS[FundingType.TIER2_CAPITAL])

    asf_liabilities = 0.0
    asf_by_type: Dict[str, float] = {}

    for pos in portfolio.positions:
        factor = ASF_FACTORS.get(pos.funding_type, 0.50)
        # Adjust for maturity: funding > 1 year fully stable
        if pos.residual_maturity_funding > 1.0:
            effective_factor = factor
        elif pos.residual_maturity_funding > 0.5:
            effective_factor = factor * 0.75   # Partial stability
        else:
            effective_factor = 0.0             # Short-term = no stable funding

        asf = pos.notional * effective_factor
        asf_liabilities += asf
        label = pos.funding_type.value
        asf_by_type[label] = asf_by_type.get(label, 0.0) + asf

    total_asf = asf_capital + asf_liabilities

    return {
        "asf_capital_mm":     asf_capital,
        "asf_liabilities_mm": asf_liabilities,
        "total_asf_mm":       total_asf,
        "by_funding_type":    asf_by_type,
    }


def calculate_rsf(portfolio: Portfolio) -> Dict:
    """
    Calculate Required Stable Funding (RSF).

    RSF = Σ (Asset amount × RSF factor)

    HQLA assets require less stable funding; illiquid long-term assets
    require full stable funding coverage.
    """
    rsf_total = 0.0
    rsf_by_class: Dict[str, float] = {}

    for pos in portfolio.get_non_derivative_positions():
        base_rsf = RSF_FACTORS.get(pos.hqla_category, 1.00)

        # Maturity adjustment: assets maturing within 6 months may qualify for lower RSF
        if pos.maturity_years < 0.5:
            if pos.hqla_category == HQLACategory.LEVEL_1:
                factor = 0.05   # Near-zero for overnight Level 1
            else:
                factor = min(base_rsf, 0.50)
        elif pos.maturity_years < 1.0:
            factor = base_rsf * 0.80
        else:
            factor = base_rsf

        rsf = pos.notional * factor
        rsf_total += rsf
        label = pos.asset_class.value
        rsf_by_class[label] = rsf_by_class.get(label, 0.0) + rsf

    # Derivatives: 20% add-on for gross negative MTM as potential collateral drain
    for pos in portfolio.get_derivative_positions():
        if pos.replacement_cost < 0:
            rsf = abs(pos.replacement_cost) * 0.20
            rsf_total += rsf
            rsf_by_class["derivatives"] = rsf_by_class.get("derivatives", 0.0) + rsf

    return {
        "total_rsf_mm":   rsf_total,
        "by_asset_class": rsf_by_class,
    }


def calculate_nsfr(portfolio: Portfolio) -> Dict:
    """
    Full NSFR calculation for the portfolio.

    NSFR = ASF / RSF ≥ 100%

    Returns:
        dict with ASF, RSF, NSFR ratio, surplus/shortfall, and pass/fail.
    """
    asf_result = calculate_asf(portfolio)
    rsf_result = calculate_rsf(portfolio)

    total_asf  = asf_result["total_asf_mm"]
    total_rsf  = rsf_result["total_rsf_mm"]

    nsfr       = total_asf / total_rsf if total_rsf > 0 else float("inf")
    shortfall  = max(total_rsf - total_asf, 0.0)

    return {
        "asf":              asf_result,
        "rsf":              rsf_result,
        "total_asf_mm":     total_asf,
        "total_rsf_mm":     total_rsf,
        "nsfr":             nsfr,
        "nsfr_pct":         nsfr * 100,
        "nsfr_minimum":     NSFR_MINIMUM,
        "nsfr_target":      NSFR_TARGET,
        "passes_minimum":   nsfr >= NSFR_MINIMUM,
        "passes_target":    nsfr >= NSFR_TARGET,
        "asf_shortfall_mm": shortfall,
        "surplus_asf_mm":   max(total_asf - total_rsf, 0.0),
    }


def liquidity_summary(portfolio: Portfolio) -> Dict:
    """Return combined LCR + NSFR summary with traffic-light status."""
    lcr  = calculate_lcr(portfolio)
    nsfr = calculate_nsfr(portfolio)

    def status(ratio: float, target: float, minimum: float) -> str:
        if ratio >= target:   return "GREEN"
        if ratio >= minimum:  return "AMBER"
        return "RED"

    return {
        "lcr":         lcr,
        "nsfr":        nsfr,
        "lcr_status":  status(lcr["lcr"],  LCR_TARGET,  LCR_MINIMUM),
        "nsfr_status": status(nsfr["nsfr"], NSFR_TARGET, NSFR_MINIMUM),
    }
