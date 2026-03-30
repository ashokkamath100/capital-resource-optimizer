"""
Basel III Standardized Approach (SA) for Credit Risk RWA.

Implements BCBS d457 (Basel III: Finalising post-crisis reforms) risk weights
for the credit risk standardized approach, capital adequacy ratio calculations,
and return-on-RWA analytics used for capital allocation decisions.

Key regulatory references:
    - BCBS d457: Basel III SA credit risk framework
    - BCBS d424: SA-CCR
    - CRR II / CRD V (EU implementation)
    - US Basel III final rule
"""

import numpy as np
from typing import Dict, List, Optional
from .portfolio import Portfolio, Position, AssetClass, RatingCategory


# ─────────────────────────────────────────────────────────────────────────────
# Risk weight tables (Basel III SA, post-2017 finalisation)
# ─────────────────────────────────────────────────────────────────────────────

CORPORATE_RISK_WEIGHTS: Dict[RatingCategory, float] = {
    RatingCategory.AAA_AA: 0.20,
    RatingCategory.A:      0.50,
    RatingCategory.BBB:    0.75,
    RatingCategory.BB_B:   1.00,
    RatingCategory.BELOW_B: 1.50,
    RatingCategory.UNRATED: 0.85,
}

BANK_RISK_WEIGHTS: Dict[RatingCategory, float] = {
    RatingCategory.AAA_AA:  0.20,
    RatingCategory.A:       0.30,
    RatingCategory.BBB:     0.50,
    RatingCategory.BB_B:    1.00,
    RatingCategory.BELOW_B: 1.50,
    RatingCategory.UNRATED: 0.50,
}

SOVEREIGN_RISK_WEIGHTS: Dict[RatingCategory, float] = {
    RatingCategory.AAA_AA:  0.00,
    RatingCategory.A:       0.20,
    RatingCategory.BBB:     0.50,
    RatingCategory.BB_B:    1.00,
    RatingCategory.BELOW_B: 1.50,
    RatingCategory.UNRATED: 1.00,
}

# Capital requirement thresholds (as fraction of RWA)
CET1_MINIMUM        = 0.045   # 4.5%  — Basel III hard minimum
TIER1_MINIMUM       = 0.060   # 6.0%
TOTAL_CAPITAL_MIN   = 0.080   # 8.0%
CONSERVATION_BUFFER = 0.025   # 2.5%  — must be CET1
GSIB_SURCHARGE      = 0.010   # 1.0%  — Bucket 1 assumption
COUNTERCYCLICAL_MAX = 0.025   # 2.5%  — Jurisdiction-specific, assume 0 here

# Target CET1 ratio (minimum + all buffers)
TARGET_CET1_RATIO = CET1_MINIMUM + CONSERVATION_BUFFER + GSIB_SURCHARGE  # 8.0%


# ─────────────────────────────────────────────────────────────────────────────
# Risk weight assignment
# ─────────────────────────────────────────────────────────────────────────────

def get_risk_weight(position: Position) -> float:
    """
    Return the Basel III SA risk weight for a given position.

    Args:
        position: A Position object with asset class and rating.

    Returns:
        Risk weight as a decimal (e.g. 0.75 = 75%).
    """
    ac = position.asset_class

    if ac == AssetClass.SOVEREIGN:
        return SOVEREIGN_RISK_WEIGHTS.get(position.rating, 1.00)

    elif ac == AssetClass.FINANCIAL_INSTITUTION:
        # External Ratings-Based Approach (ERBA)
        return BANK_RISK_WEIGHTS.get(position.rating, 0.50)

    elif ac == AssetClass.CORPORATE:
        # Investment-grade corporates (IG) or SME
        rw = CORPORATE_RISK_WEIGHTS.get(position.rating, 0.85)
        # SME adjustment: 85% of corporate weight, not applied here
        return rw

    elif ac == AssetClass.RETAIL:
        # Qualifying revolving / other retail
        return 0.75

    elif ac == AssetClass.RESIDENTIAL_MORTGAGE:
        # Loan-splitting approach: 35% for ≤80% LTV (simplified)
        return 0.35

    elif ac == AssetClass.COMMERCIAL_RE:
        # Income-producing RE
        return 1.00

    elif ac == AssetClass.EQUITY:
        # Listed equities held in banking book
        return 2.50

    elif ac == AssetClass.DERIVATIVES:
        # Handled by SA-CCR; return 1.0 as placeholder
        return 1.00

    return 1.00


# ─────────────────────────────────────────────────────────────────────────────
# Credit RWA calculation
# ─────────────────────────────────────────────────────────────────────────────

def calculate_credit_rwa(portfolio: Portfolio) -> Dict:
    """
    Calculate Basel III SA credit risk RWA across the portfolio.

    Non-derivative positions only — derivative CCR RWA is handled by SA-CCR.

    Returns:
        dict with keys:
            by_position: list of per-position breakdown dicts
            by_asset_class: dict of total RWA per asset class
            total_rwa: aggregate RWA in USD millions
    """
    by_position = []
    by_asset_class: Dict[str, float] = {}
    total_rwa = 0.0

    for pos in portfolio.get_non_derivative_positions():
        rw = get_risk_weight(pos)
        rwa = pos.notional * rw
        total_rwa += rwa

        ac_label = pos.asset_class.value
        by_asset_class[ac_label] = by_asset_class.get(ac_label, 0.0) + rwa

        by_position.append({
            "id":           pos.id,
            "name":         pos.name,
            "asset_class":  ac_label,
            "rating":       pos.rating.value,
            "notional":     pos.notional,
            "risk_weight":  rw,
            "rwa":          rwa,
            "rwa_pct":      0.0,          # filled below
            "return_on_rwa": pos.expected_return / rw if rw > 0 else float("inf"),
        })

    # Back-fill RWA contribution percentages
    for item in by_position:
        item["rwa_pct"] = item["rwa"] / total_rwa if total_rwa > 0 else 0.0

    return {
        "by_position":   by_position,
        "by_asset_class": by_asset_class,
        "total_rwa":     total_rwa,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Capital adequacy ratios
# ─────────────────────────────────────────────────────────────────────────────

def calculate_capital_ratios(portfolio: Portfolio, total_rwa: float) -> Dict:
    """
    Calculate Basel III capital adequacy ratios and buffer headroom.

    Args:
        portfolio: Portfolio with capital stack defined.
        total_rwa: Total risk-weighted assets (credit + market + operational).

    Returns:
        dict with CET1 ratio, Tier 1 ratio, Total Capital ratio, headrooms,
        and Maximum Distributable Amount (MDA) restriction status.
    """
    eps = 1e-9  # Avoid division by zero

    cet1_ratio   = portfolio.cet1_capital  / (total_rwa + eps)
    tier1_ratio  = portfolio.tier1_capital / (total_rwa + eps)
    total_ratio  = portfolio.total_capital / (total_rwa + eps)

    # Buffer headroom: how much RWA can grow before breaching target
    max_rwa_at_target = portfolio.cet1_capital / TARGET_CET1_RATIO
    rwa_capacity      = max_rwa_at_target - total_rwa

    # CET1 headroom in dollar terms above the MDA restriction point
    mda_threshold  = (CET1_MINIMUM + CONSERVATION_BUFFER) * total_rwa
    cet1_headroom  = portfolio.cet1_capital - (TARGET_CET1_RATIO * total_rwa)
    mda_restricted = portfolio.cet1_capital < mda_threshold

    # Leverage ratio (simplified — ignore off-balance-sheet, assume EAD = notional)
    total_exposure = portfolio.total_notional
    leverage_ratio = portfolio.tier1_capital / (total_exposure + eps)

    return {
        "cet1_ratio":          cet1_ratio,
        "tier1_ratio":         tier1_ratio,
        "total_capital_ratio": total_ratio,
        "leverage_ratio":      leverage_ratio,
        "cet1_headroom_mm":    cet1_headroom,
        "rwa_capacity_mm":     rwa_capacity,
        "mda_restricted":      mda_restricted,
        "total_rwa_mm":        total_rwa,
        "cet1_capital_mm":     portfolio.cet1_capital,
        "tier1_capital_mm":    portfolio.tier1_capital,
        "total_capital_mm":    portfolio.total_capital,
        "thresholds": {
            "cet1_minimum":        CET1_MINIMUM,
            "target_cet1":         TARGET_CET1_RATIO,
            "conservation_buffer": CONSERVATION_BUFFER,
            "gsib_surcharge":      GSIB_SURCHARGE,
            "total_capital_min":   TOTAL_CAPITAL_MIN,
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# Return-on-RWA (RoRWA) analytics — core capital allocation metric
# ─────────────────────────────────────────────────────────────────────────────

def calculate_rorwa(positions: List[Position]) -> List[Dict]:
    """
    Rank positions by Return on Risk-Weighted Assets (RoRWA).

    RoRWA = Expected Return / Risk Weight

    This is the fundamental capital efficiency metric: it measures how much
    economic return is generated per unit of regulatory capital consumed.

    Args:
        positions: List of non-derivative positions.

    Returns:
        List of dicts sorted by RoRWA descending.
    """
    results = []
    for pos in positions:
        if pos.is_derivative:
            continue
        rw = get_risk_weight(pos)
        rorwa = pos.expected_return / rw if rw > 0 else float("inf")
        rwa   = pos.notional * rw

        results.append({
            "id":             pos.id,
            "name":           pos.name,
            "asset_class":    pos.asset_class.value,
            "notional_mm":    pos.notional,
            "expected_return": pos.expected_return,
            "risk_weight":    rw,
            "rwa_mm":         rwa,
            "annual_pnl_mm":  pos.annual_pnl,
            "rorwa":          rorwa,
            "capital_charge": rwa * TARGET_CET1_RATIO,  # Implied capital tie-up
        })

    results.sort(key=lambda x: x["rorwa"], reverse=True)
    return results


def marginal_rwa_impact(portfolio: Portfolio, new_position: Position) -> Dict:
    """
    Compute marginal impact on capital ratios of adding a new position.

    Useful for pre-trade capital checks and pricing capital into new trades.

    Args:
        portfolio: Current portfolio.
        new_position: Proposed new trade.

    Returns:
        dict with delta RWA, delta CET1 ratio, implied funding cost.
    """
    current_rwa = calculate_credit_rwa(portfolio)["total_rwa"]
    rw          = get_risk_weight(new_position)
    delta_rwa   = new_position.notional * rw

    current_ratios = calculate_capital_ratios(portfolio, current_rwa)
    new_ratios     = calculate_capital_ratios(portfolio, current_rwa + delta_rwa)

    # Capital cost: delta RWA × CET1 target × cost of equity (assume 12%)
    cost_of_equity       = 0.12
    implied_capital_cost = delta_rwa * TARGET_CET1_RATIO * cost_of_equity

    return {
        "delta_rwa_mm":          delta_rwa,
        "delta_cet1_ratio":      new_ratios["cet1_ratio"] - current_ratios["cet1_ratio"],
        "new_cet1_ratio":        new_ratios["cet1_ratio"],
        "implied_capital_cost":  implied_capital_cost,
        "rorwa":                 new_position.expected_return / rw if rw > 0 else float("inf"),
        "hurdle_return":         cost_of_equity * TARGET_CET1_RATIO * rw,
        "is_accretive":          new_position.expected_return > cost_of_equity * TARGET_CET1_RATIO * rw,
    }
