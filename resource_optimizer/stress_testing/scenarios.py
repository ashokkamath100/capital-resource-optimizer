"""
CCAR / Stress Testing Engine.

Implements stress scenarios aligned with the Federal Reserve's Comprehensive
Capital Analysis and Review (CCAR) framework and the Dodd-Frank Act Stress
Testing (DFAST) requirements.

Stress scenarios shock:
    - Risk weights (credit quality deterioration → rating migration)
    - Expected returns (spread widening, fee compression)
    - HQLA haircuts (liquidity stress)
    - Funding outflow rates (bank run / wholesale funding withdrawal)
    - LCR/NSFR ratios (liquidity crisis)

Three standard CCAR scenarios:
    - Baseline:    Mild economic conditions, stable credit
    - Adverse:     Moderate recession, credit spread widening
    - Severely Adverse: Severe global recession, financial market dislocation
"""

import copy
import numpy as np
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ..models.portfolio import Portfolio, Position, AssetClass, RatingCategory, HQLACategory
from ..models.basel3 import calculate_credit_rwa, calculate_capital_ratios, TARGET_CET1_RATIO
from ..models.liquidity import calculate_lcr, calculate_nsfr
from ..models.sacr import calculate_portfolio_sacr


# ─────────────────────────────────────────────────────────────────────────────
# Scenario definition
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class CCARScenario:
    """
    A macro stress scenario with shocks to portfolio parameters.

    Shocks are multiplicative or additive depending on the parameter.
    """
    name:        str
    description: str

    # Credit: rating migration (downgrades → higher risk weights)
    rating_downgrade_notches: Dict[RatingCategory, int] = field(default_factory=dict)
    # e.g. {RatingCategory.AAA_AA: 2} means AAA-AA positions downgraded 2 notches

    # Return shocks (additive, e.g. -0.02 = spread widens 200bps → returns ↓2%)
    return_shock_by_class: Dict[AssetClass, float] = field(default_factory=dict)
    # e.g. {AssetClass.CORPORATE: -0.03} means corporate returns drop 3%

    # Capital shock: reduction in CET1 from stressed P&L and credit losses
    cet1_shock_pct: float = 0.0          # Fraction of CET1 lost (e.g. 0.10 = 10%)
    credit_loss_rate: float = 0.0         # Fraction of notional lost to defaults

    # Liquidity shocks
    outflow_rate_multiplier: float = 1.0  # e.g. 1.5 = outflow rates × 1.5x
    hqla_haircut_add: float = 0.0         # Additional haircut on HQLA assets
    funding_withdrawal_pct: float = 0.0   # Fraction of wholesale funding withdrawn

    # Market risk: RWA multiplier (captures FRTB / VaR scaling)
    market_rwa_multiplier: float = 1.0

    # Qualitative flags
    is_baseline: bool = False


# ─────────────────────────────────────────────────────────────────────────────
# Standard CCAR scenarios (calibrated to 2019/2020 Fed scenarios)
# ─────────────────────────────────────────────────────────────────────────────

CCAR_SCENARIOS: Dict[str, CCARScenario] = {
    "baseline": CCARScenario(
        name="Baseline",
        description=(
            "Mild growth environment. Unemployment falls to 3.5%, "
            "GDP grows 2%, equity markets stable. Credit losses minimal."
        ),
        rating_downgrade_notches={},
        return_shock_by_class={},
        cet1_shock_pct=0.01,
        credit_loss_rate=0.002,
        outflow_rate_multiplier=1.0,
        hqla_haircut_add=0.0,
        funding_withdrawal_pct=0.0,
        market_rwa_multiplier=1.0,
        is_baseline=True,
    ),

    "adverse": CCARScenario(
        name="Adverse",
        description=(
            "Moderate US recession. Unemployment rises to 7%, "
            "GDP contracts 1.5%, IG spreads widen 150bps, HY widens 350bps, "
            "equity prices fall 30%, commercial RE prices fall 15%."
        ),
        rating_downgrade_notches={
            RatingCategory.AAA_AA: 1,
            RatingCategory.A:      1,
            RatingCategory.BBB:    2,
            RatingCategory.BB_B:   2,
        },
        return_shock_by_class={
            AssetClass.CORPORATE:           -0.015,
            AssetClass.FINANCIAL_INSTITUTION: -0.010,
            AssetClass.COMMERCIAL_RE:       -0.030,
            AssetClass.EQUITY:              -0.100,
            AssetClass.SOVEREIGN:           -0.005,
        },
        cet1_shock_pct=0.08,
        credit_loss_rate=0.015,
        outflow_rate_multiplier=1.25,
        hqla_haircut_add=0.05,
        funding_withdrawal_pct=0.10,
        market_rwa_multiplier=1.20,
    ),

    "severely_adverse": CCARScenario(
        name="Severely Adverse",
        description=(
            "Severe global recession with financial market dislocation. "
            "Unemployment surges to 10%, GDP contracts 5%, equity falls 55%, "
            "IG spreads widen 300bps, HY widens 700bps, commercial RE falls 35%, "
            "VIX spikes to 70. Wholesale funding markets freeze."
        ),
        rating_downgrade_notches={
            RatingCategory.AAA_AA: 2,
            RatingCategory.A:      2,
            RatingCategory.BBB:    3,
            RatingCategory.BB_B:   3,
            RatingCategory.UNRATED: 2,
        },
        return_shock_by_class={
            AssetClass.CORPORATE:             -0.030,
            AssetClass.FINANCIAL_INSTITUTION: -0.025,
            AssetClass.COMMERCIAL_RE:         -0.060,
            AssetClass.EQUITY:                -0.200,
            AssetClass.SOVEREIGN:             -0.010,
            AssetClass.RETAIL:                -0.020,
            AssetClass.RESIDENTIAL_MORTGAGE:  -0.015,
        },
        cet1_shock_pct=0.20,
        credit_loss_rate=0.040,
        outflow_rate_multiplier=1.75,
        hqla_haircut_add=0.15,
        funding_withdrawal_pct=0.35,
        market_rwa_multiplier=1.65,
    ),

    "rate_shock": CCARScenario(
        name="Interest Rate Shock (+300bps)",
        description=(
            "Rapid 300bp rate rise. Bond portfolios suffer mark-to-market losses. "
            "Funding costs spike. NIM improves but unrealised losses erode CET1."
        ),
        return_shock_by_class={
            AssetClass.SOVEREIGN:   -0.080,   # Duration losses
            AssetClass.CORPORATE:   -0.040,
            AssetClass.FINANCIAL_INSTITUTION: -0.035,
        },
        cet1_shock_pct=0.06,
        credit_loss_rate=0.003,
        outflow_rate_multiplier=1.10,
        hqla_haircut_add=0.08,     # Rate shock increases HQLA haircuts
        market_rwa_multiplier=1.15,
    ),

    "liquidity_crisis": CCARScenario(
        name="Liquidity Crisis",
        description=(
            "Idiosyncratic liquidity stress: wholesale funding withdraws rapidly, "
            "HQLA markets become illiquid. Models 2012-style funding stress."
        ),
        outflow_rate_multiplier=2.50,
        hqla_haircut_add=0.20,
        funding_withdrawal_pct=0.60,
        cet1_shock_pct=0.03,
        credit_loss_rate=0.005,
        market_rwa_multiplier=1.10,
    ),
}


# ─────────────────────────────────────────────────────────────────────────────
# Result
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class StressResult:
    """Results from running a stress scenario on a portfolio."""
    scenario_name:     str
    scenario:          CCARScenario

    # Capital
    pre_stress_cet1_ratio:  float
    post_stress_cet1_ratio: float
    cet1_depletion_pct:     float      # % of CET1 consumed by scenario
    passes_cet1_minimum:    bool
    cet1_shortfall_mm:      float

    # Liquidity
    pre_stress_lcr:   float
    post_stress_lcr:  float
    pre_stress_nsfr:  float
    post_stress_nsfr: float
    passes_lcr:       bool
    passes_nsfr:      bool

    # P&L
    stressed_pnl_mm:   float
    baseline_pnl_mm:   float
    pnl_impact_mm:     float

    # RWA
    pre_stress_rwa_mm:  float
    post_stress_rwa_mm: float
    rwa_increase_mm:    float

    # Credit losses
    credit_losses_mm: float

    # Detailed breakdown
    rwa_by_class:  Dict[str, float] = field(default_factory=dict)


# ─────────────────────────────────────────────────────────────────────────────
# Rating migration helper
# ─────────────────────────────────────────────────────────────────────────────

RATING_LADDER = [
    RatingCategory.AAA_AA,
    RatingCategory.A,
    RatingCategory.BBB,
    RatingCategory.BB_B,
    RatingCategory.BELOW_B,
]


def downgrade_rating(rating: RatingCategory, notches: int) -> RatingCategory:
    """Migrate a rating down by `notches` in the rating ladder."""
    if rating == RatingCategory.UNRATED:
        return rating
    try:
        idx = RATING_LADDER.index(rating)
        new_idx = min(idx + notches, len(RATING_LADDER) - 1)
        return RATING_LADDER[new_idx]
    except ValueError:
        return RatingCategory.BELOW_B


# ─────────────────────────────────────────────────────────────────────────────
# Scenario Engine
# ─────────────────────────────────────────────────────────────────────────────

class ScenarioEngine:
    """
    Runs CCAR / stress scenarios against a portfolio.

    The engine applies parameter shocks to a copy of the portfolio,
    then recomputes all regulatory metrics. No positions are permanently
    modified — each run starts from the original portfolio.
    """

    def __init__(self, portfolio: Portfolio):
        self.portfolio = portfolio

    def _apply_shocks(self, portfolio: Portfolio, scenario: CCARScenario) -> Portfolio:
        """
        Apply scenario shocks to a portfolio copy.

        Modifies:
            - Position ratings (migration)
            - Position expected returns (spread widening)
            - CET1 capital (credit losses + stressed P&L)
            - LCR outflow assumptions (via outflow_rate_multiplier proxy)
        """
        from ..models.portfolio import HQLA_HAIRCUTS, HQLACategory

        stressed = copy.deepcopy(portfolio)

        total_credit_loss = 0.0

        for pos in stressed.positions:
            # ── Rating migration ──────────────────────────────────────────
            notches = scenario.rating_downgrade_notches.get(pos.rating, 0)
            if notches > 0:
                pos.rating = downgrade_rating(pos.rating, notches)

            # ── Return shocks ─────────────────────────────────────────────
            shock = scenario.return_shock_by_class.get(pos.asset_class, 0.0)
            pos.expected_return = max(pos.expected_return + shock, -0.50)

            # ── Credit losses ─────────────────────────────────────────────
            if not pos.is_derivative and scenario.credit_loss_rate > 0:
                loss = pos.notional * scenario.credit_loss_rate
                total_credit_loss += loss

            # ── HQLA haircut stress ───────────────────────────────────────
            if (pos.hqla_category != HQLACategory.NON_HQLA and
                    scenario.hqla_haircut_add > 0):
                # Temporarily apply additional haircut by adjusting notional
                pos.notional *= (1 - scenario.hqla_haircut_add)

            # ── Funding withdrawal ────────────────────────────────────────
            if (pos.funding_type.value in ("unsecured_wholesale", "non_operational_financial")
                    and scenario.funding_withdrawal_pct > 0):
                pos.notional *= (1 - scenario.funding_withdrawal_pct)

        # ── Capital depletion ─────────────────────────────────────────────
        # Stressed P&L × 9 months annualisation, plus credit losses
        stressed_pnl       = stressed.total_annual_pnl * (9 / 12)
        baseline_pnl       = portfolio.total_annual_pnl * (9 / 12)
        pnl_impact         = stressed_pnl - baseline_pnl
        cet1_depletion     = stressed.cet1_capital * scenario.cet1_shock_pct
        stressed.cet1_capital = max(
            stressed.cet1_capital - cet1_depletion - total_credit_loss, 0.0
        )

        return stressed, total_credit_loss, pnl_impact

    def run_scenario(self, scenario: CCARScenario) -> StressResult:
        """
        Run a single stress scenario and return results.

        Args:
            scenario: CCARScenario with shock parameters.

        Returns:
            StressResult with pre/post metrics and capital/liquidity pass/fail.
        """
        # ── Pre-stress baseline ───────────────────────────────────────────
        pre_rwa    = calculate_credit_rwa(self.portfolio)
        pre_cap    = calculate_capital_ratios(self.portfolio, pre_rwa["total_rwa"])
        pre_lcr_r  = calculate_lcr(self.portfolio)
        pre_nsfr_r = calculate_nsfr(self.portfolio)
        pre_pnl    = self.portfolio.total_annual_pnl * (9 / 12)

        # ── Apply shocks ──────────────────────────────────────────────────
        stressed, credit_losses, pnl_impact = self._apply_shocks(
            self.portfolio, scenario
        )

        # ── Post-stress metrics ───────────────────────────────────────────
        post_rwa    = calculate_credit_rwa(stressed)
        rwa_total   = post_rwa["total_rwa"] * scenario.market_rwa_multiplier
        post_cap    = calculate_capital_ratios(stressed, rwa_total)
        post_lcr_r  = calculate_lcr(stressed)
        post_nsfr_r = calculate_nsfr(stressed)
        post_pnl    = stressed.total_annual_pnl * (9 / 12)

        from ..models.basel3 import CET1_MINIMUM, CONSERVATION_BUFFER
        min_cet1    = (CET1_MINIMUM + CONSERVATION_BUFFER) * rwa_total
        shortfall   = max(min_cet1 - stressed.cet1_capital, 0.0)

        return StressResult(
            scenario_name=scenario.name,
            scenario=scenario,
            pre_stress_cet1_ratio=pre_cap["cet1_ratio"],
            post_stress_cet1_ratio=post_cap["cet1_ratio"],
            cet1_depletion_pct=(
                (pre_cap["cet1_ratio"] - post_cap["cet1_ratio"]) /
                pre_cap["cet1_ratio"] * 100
                if pre_cap["cet1_ratio"] > 0 else 0
            ),
            passes_cet1_minimum=post_cap["cet1_ratio"] >= (CET1_MINIMUM + CONSERVATION_BUFFER),
            cet1_shortfall_mm=shortfall,
            pre_stress_lcr=pre_lcr_r["lcr"],
            post_stress_lcr=post_lcr_r["lcr"],
            pre_stress_nsfr=pre_nsfr_r["nsfr"],
            post_stress_nsfr=post_nsfr_r["nsfr"],
            passes_lcr=post_lcr_r["lcr"] >= 1.00,
            passes_nsfr=post_nsfr_r["nsfr"] >= 1.00,
            stressed_pnl_mm=post_pnl,
            baseline_pnl_mm=pre_pnl,
            pnl_impact_mm=pnl_impact,
            pre_stress_rwa_mm=pre_rwa["total_rwa"],
            post_stress_rwa_mm=rwa_total,
            rwa_increase_mm=rwa_total - pre_rwa["total_rwa"],
            credit_losses_mm=credit_losses,
            rwa_by_class=post_rwa["by_asset_class"],
        )

    def run_all_scenarios(self, scenarios: Optional[Dict[str, CCARScenario]] = None
                          ) -> Dict[str, StressResult]:
        """
        Run all CCAR scenarios and return a summary dict.

        Args:
            scenarios: Dict of scenario_name → CCARScenario.
                       Defaults to all standard CCAR_SCENARIOS.

        Returns:
            Dict of scenario_name → StressResult.
        """
        if scenarios is None:
            scenarios = CCAR_SCENARIOS

        return {name: self.run_scenario(s) for name, s in scenarios.items()}

    def capital_adequacy_summary(self,
                                  results: Dict[str, StressResult]) -> Dict:
        """
        Summarize capital adequacy across all scenarios.

        Returns:
            Dict with worst-case scenario, minimum CET1 ratio, and overall pass/fail.
        """
        worst_cet1    = min(r.post_stress_cet1_ratio for r in results.values())
        worst_lcr     = min(r.post_stress_lcr for r in results.values())
        worst_nsfr    = min(r.post_stress_nsfr for r in results.values())
        all_pass      = all(r.passes_cet1_minimum and r.passes_lcr and r.passes_nsfr
                            for r in results.values())

        worst_scenario = min(results.items(), key=lambda kv: kv[1].post_stress_cet1_ratio)

        return {
            "all_pass":             all_pass,
            "worst_cet1_ratio":     worst_cet1,
            "worst_lcr":            worst_lcr,
            "worst_nsfr":           worst_nsfr,
            "worst_scenario_name":  worst_scenario[0],
            "worst_scenario":       worst_scenario[1],
            "total_credit_losses":  sum(r.credit_losses_mm for r in results.values()),
            "scenario_count":       len(results),
        }
