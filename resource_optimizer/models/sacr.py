"""
SA-CCR: Standardized Approach for Counterparty Credit Risk.

Implements BCBS d424 for derivative EAD (Exposure at Default) calculation.
SA-CCR replaced CEM and SM in 2017 and is the current Basel III standard
for measuring counterparty credit risk on derivative portfolios.

Structure:
    EAD = α × (RC + PFE)

    where:
        α   = 1.4 (regulatory scaling factor)
        RC  = Replacement Cost (current exposure net of margin)
        PFE = Potential Future Exposure = Multiplier × AggregateAddOn
"""

import numpy as np
from typing import Dict, List
from .portfolio import Position, NettingSet, DerivativeType


# ─────────────────────────────────────────────────────────────────────────────
# SA-CCR Parameters (BCBS d424, Table 2)
# ─────────────────────────────────────────────────────────────────────────────

ALPHA = 1.4  # Regulatory alpha

SUPERVISORY_FACTORS: Dict[str, float] = {
    DerivativeType.INTEREST_RATE.value:     0.005,
    DerivativeType.FX.value:               0.040,
    DerivativeType.CREDIT_IG.value:        0.005,
    DerivativeType.CREDIT_SG.value:        0.050,
    DerivativeType.EQUITY.value:           0.320,
    DerivativeType.COMMODITY_ENERGY.value: 0.400,
    DerivativeType.COMMODITY_METALS.value: 0.180,
    DerivativeType.COMMODITY_OTHER.value:  0.180,
}

SUPERVISORY_CORRELATIONS: Dict[str, float] = {
    DerivativeType.INTEREST_RATE.value:     0.50,
    DerivativeType.FX.value:               0.15,
    DerivativeType.CREDIT_IG.value:        0.50,
    DerivativeType.CREDIT_SG.value:        0.50,
    DerivativeType.EQUITY.value:           0.80,
    DerivativeType.COMMODITY_ENERGY.value: 0.40,
    DerivativeType.COMMODITY_METALS.value: 0.40,
    DerivativeType.COMMODITY_OTHER.value:  0.40,
}

# Maturity bucket supervisory durations (IR trades only)
# ─────────────────────────────────────────────────────────────────────────────


def maturity_factor(maturity_years: float, is_margined: bool = False,
                    mpor_days: int = 10) -> float:
    """
    Compute SA-CCR maturity factor (MF).

    For margined trades: MF = sqrt(MPOR / 250)
    For unmargined trades: MF = sqrt(min(M, 1 year))
    """
    if is_margined:
        return np.sqrt(mpor_days / 250.0)
    else:
        return np.sqrt(min(maturity_years, 1.0))


def supervisory_duration(start_years: float, end_years: float) -> float:
    """
    Supervisory duration (SD) for interest rate trades.

    SD = (exp(-0.05 × S) − exp(-0.05 × E)) / 0.05

    Args:
        start_years: Start date of accrual period in years.
        end_years:   End date (maturity) in years.
    """
    return (np.exp(-0.05 * start_years) - np.exp(-0.05 * end_years)) / 0.05


def adjusted_notional(position: Position) -> float:
    """
    Compute SA-CCR adjusted notional (d) for a derivative position.

    For IR derivatives: d = trade notional × supervisory duration
    For all others:     d = delta_notional (risk-adjusted notional)
    """
    if position.derivative_type == DerivativeType.INTEREST_RATE:
        sd = supervisory_duration(position.start_years, position.maturity_years)
        return position.delta_notional * sd
    return position.delta_notional


def trade_level_addon(position: Position) -> float:
    """
    Compute trade-level add-on contribution.

    AddOn_i = SF_i × δ_i × d_i × MF_i

    where:
        SF_i = supervisory factor
        δ_i  = delta (sign: +1 long, -1 short)
        d_i  = adjusted notional
        MF_i = maturity factor
    """
    dtype = position.derivative_type.value
    sf  = SUPERVISORY_FACTORS.get(dtype, 0.05)
    mf  = maturity_factor(position.maturity_years, position.is_margined)
    d   = adjusted_notional(position)
    return sf * d * mf


def aggregate_addons(positions: List[Position]) -> float:
    """
    Aggregate trade-level add-ons across asset classes with correlation.

    For each asset class bucket:
        AddOn_bucket = sqrt( ρ² × (Σ AddOn_i)² + (1-ρ²) × Σ AddOn_i² )

    This captures imperfect correlation across trades in the same bucket.
    The final aggregate is the sum across buckets (no cross-bucket offset).
    """
    # Group by asset class
    buckets: Dict[str, List[float]] = {}
    for pos in positions:
        dtype = pos.derivative_type.value
        addon = trade_level_addon(pos)
        buckets.setdefault(dtype, []).append(addon)

    total_agg = 0.0
    for dtype, addons in buckets.items():
        rho = SUPERVISORY_CORRELATIONS.get(dtype, 0.50)
        arr = np.array(addons)
        addon_sum    = np.sum(arr)
        addon_sum_sq = np.sum(arr ** 2)
        bucket_addon = np.sqrt(rho**2 * addon_sum**2 + (1 - rho**2) * addon_sum_sq)
        total_agg += bucket_addon

    return total_agg


def calculate_sacr(netting_set: NettingSet) -> Dict:
    """
    Full SA-CCR EAD calculation for a netting set.

    Args:
        netting_set: NettingSet object with derivative positions.

    Returns:
        dict with RC, PFE, EAD, and breakdown.
    """
    positions = netting_set.positions
    if not positions:
        return {"rc": 0, "pfe": 0, "ead": 0, "rwa": 0}

    # ── Replacement Cost ────────────────────────────────────────────────────
    mtm_values = [p.replacement_cost for p in positions]
    V = sum(mtm_values)                                    # Portfolio MTM
    C = netting_set.margin_threshold                       # Collateral posted
    rc = max(V - C, 0.0)                                   # RC = max(V-C, 0)

    # ── Aggregate Add-On ────────────────────────────────────────────────────
    agg_addon = aggregate_addons(positions)

    # ── PFE Multiplier ──────────────────────────────────────────────────────
    # multiplier = min(1, 0.05 + 0.95 × exp(V - C) / (2 × 0.95 × AggAddOn))
    # Captures reduction in PFE when MTM is deeply negative (out-of-the-money)
    floor = 0.05
    if agg_addon > 0:
        multiplier = min(1.0, floor + (1 - floor) * np.exp((V - C) / (2 * (1 - floor) * agg_addon)))
    else:
        multiplier = 1.0

    pfe = multiplier * agg_addon
    ead = ALPHA * (rc + pfe)

    # CCR RWA: EAD × counterparty risk weight (assume 50% = A-rated bank)
    counterparty_rw = 0.50
    ccr_rwa = ead * counterparty_rw

    return {
        "counterparty":      netting_set.counterparty,
        "net_mtm_mm":        V,
        "collateral_mm":     C,
        "replacement_cost":  rc,
        "aggregate_addon":   agg_addon,
        "multiplier":        multiplier,
        "pfe":               pfe,
        "ead":               ead,
        "ccr_rwa":           ccr_rwa,
        "alpha":             ALPHA,
        "n_trades":          len(positions),
        "by_asset_class":    _breakdown_by_class(positions),
    }


def calculate_portfolio_sacr(netting_sets: List[NettingSet]) -> Dict:
    """
    Aggregate SA-CCR across all netting sets in the portfolio.
    """
    results = []
    total_ead  = 0.0
    total_rwa  = 0.0

    for ns in netting_sets:
        r = calculate_sacr(ns)
        results.append(r)
        total_ead += r["ead"]
        total_rwa += r["ccr_rwa"]

    return {
        "netting_sets":  results,
        "total_ead_mm":  total_ead,
        "total_rwa_mm":  total_rwa,
    }


def _breakdown_by_class(positions: List[Position]) -> Dict:
    """Per-asset-class add-on breakdown for reporting."""
    breakdown: Dict[str, float] = {}
    for pos in positions:
        dtype = pos.derivative_type.value
        addon = trade_level_addon(pos)
        breakdown[dtype] = breakdown.get(dtype, 0.0) + addon
    return breakdown
