"""
Capital & Liquidity Resource Optimizer.

Solves the portfolio optimization problem of maximizing expected P&L subject
to regulatory capital (Basel III CET1), liquidity (LCR, NSFR), and
concentration constraints using scipy's SLSQP solver.

Problem formulation:
    maximize:    Σ  notional_i × return_i
    subject to:
        (1) Σ notional_i × rw_i ≤ CET1 / TARGET_CET1_RATIO   [Capital]
        (2) LCR(notional) ≥ LCR_TARGET                        [Liquidity - LCR]
        (3) NSFR(notional) ≥ NSFR_TARGET                      [Liquidity - NSFR]
        (4) notional_i_min ≤ notional_i ≤ notional_i_max      [Bounds]
        (5) Σ notional_i × I[sector_i == s] ≤ MAX_SECTOR_PCT  [Concentration]

The objective is linear; constraints (1), (2), (3), (5) are functions of
the decision vector. scipy.optimize.minimize with SLSQP handles nonlinear
constraints (LCR/NSFR) efficiently.
"""

import numpy as np
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from scipy.optimize import minimize, OptimizeResult

from ..models.portfolio import Portfolio, Position, AssetClass, HQLA_HAIRCUTS, HQLACategory
from ..models.portfolio import FundingType
from ..models.basel3 import get_risk_weight, TARGET_CET1_RATIO, calculate_capital_ratios
from ..models.liquidity import (
    LCR_TARGET, NSFR_TARGET, LCR_OUTFLOW_RATES, ASF_FACTORS, RSF_FACTORS, LCR_MINIMUM,
)


# ─────────────────────────────────────────────────────────────────────────────
# Result data structures
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class OptimizationResult:
    """Holds the output of a single optimization run."""
    success:              bool
    message:              str
    iterations:           int
    original_pnl_mm:      float
    optimized_pnl_mm:     float
    pnl_improvement_mm:   float
    pnl_improvement_pct:  float
    original_rwa_mm:      float
    optimized_rwa_mm:     float
    original_cet1_ratio:  float
    optimized_cet1_ratio: float
    original_lcr:         float
    optimized_lcr:        float
    original_nsfr:        float
    optimized_nsfr:        float
    original_notionals:   np.ndarray
    optimized_notionals:  np.ndarray
    position_ids:         List[str]
    binding_constraints:  List[str] = field(default_factory=list)
    shadow_prices:        Dict[str, float] = field(default_factory=dict)

    @property
    def capital_freed_mm(self) -> float:
        return self.original_rwa_mm - self.optimized_rwa_mm


@dataclass
class EfficientFrontier:
    """Pareto frontier of return vs RWA for portfolio construction."""
    returns:     List[float]     # Expected P&L at each frontier point
    rwas:        List[float]     # Total RWA at each frontier point
    lcrs:        List[float]     # LCR at each frontier point
    notional_paths: List[np.ndarray]  # Position notionals at each point


# ─────────────────────────────────────────────────────────────────────────────
# Optimizer
# ─────────────────────────────────────────────────────────────────────────────

class ResourceOptimizer:
    """
    Portfolio optimizer that minimizes regulatory resource consumption
    (Capital, LCR, NSFR) while maximizing risk-adjusted returns.

    Usage:
        optimizer = ResourceOptimizer(portfolio)
        result = optimizer.optimize()
    """

    MAX_SECTOR_CONCENTRATION = 0.35   # No single sector > 35% of total notional
    MAX_ASSET_CLASS_CONC     = 0.50   # No single asset class > 50%
    COST_OF_EQUITY           = 0.12   # 12% hurdle rate for capital

    def __init__(self, portfolio: Portfolio,
                 lcr_target: float = LCR_TARGET,
                 nsfr_target: float = NSFR_TARGET,
                 rwa_budget_override: Optional[float] = None):
        """
        Args:
            portfolio:            Base portfolio to optimize.
            lcr_target:           Minimum acceptable LCR ratio.
            nsfr_target:          Minimum acceptable NSFR ratio.
            rwa_budget_override:  If set, cap total RWA at this value (USD mm).
                                  Otherwise uses capital-implied maximum.
        """
        self.portfolio           = portfolio
        self.lcr_target          = lcr_target
        self.nsfr_target         = nsfr_target
        self.rwa_budget_override = rwa_budget_override

        # Extract static attributes from positions (do not change during optimization)
        positions           = portfolio.positions
        self.positions      = positions
        self.n              = len(positions)
        self.ids            = [p.id for p in positions]
        self.returns        = np.array([p.expected_return for p in positions])
        self.risk_weights   = np.array([get_risk_weight(p) for p in positions])
        self.orig_notionals = np.array([p.notional for p in positions])

        # Bounds: [min_notional, max_notional] per position
        self.bounds = [(p.min_notional, min(p.max_notional, p.notional * 3.0))
                       for p in positions]

        # Capital-implied RWA budget
        self.max_rwa = rwa_budget_override or (portfolio.cet1_capital / TARGET_CET1_RATIO)

        # Pre-compute static liquidity coefficients
        self._precompute_liquidity_coefficients()

    # ─────────────────────────────────────────────────────────────────────────
    # Pre-computation
    # ─────────────────────────────────────────────────────────────────────────

    def _precompute_liquidity_coefficients(self):
        """
        Pre-compute per-position LCR/NSFR coefficients.

        Since LCR and NSFR are linear functions of notional (given fixed
        ratios/factors), we can express them as dot products for speed.
        """
        positions = self.positions
        n         = self.n

        # ── LCR coefficients ────────────────────────────────────────────────
        self.hqla_coeff    = np.zeros(n)   # Contribution to HQLA per $1 notional
        self.outflow_coeff = np.zeros(n)   # 30-day outflow per $1 notional
        self.inflow_coeff  = np.zeros(n)   # 30-day inflow per $1 notional

        for i, pos in enumerate(positions):
            # HQLA contribution
            if pos.hqla_category != HQLACategory.NON_HQLA and not pos.is_encumbered:
                haircut = HQLA_HAIRCUTS[pos.hqla_category]
                self.hqla_coeff[i] = 1.0 - haircut

            # Outflow (short-term funding only)
            if pos.residual_maturity_funding <= (30 / 365):
                self.outflow_coeff[i] = LCR_OUTFLOW_RATES.get(pos.funding_type, 0.50)

            # Inflow (maturing assets)
            if pos.maturity_years <= (30 / 365) and not pos.is_derivative:
                if pos.asset_class == AssetClass.FINANCIAL_INSTITUTION:
                    self.inflow_coeff[i] = 1.00
                elif pos.asset_class in (AssetClass.RETAIL, AssetClass.RESIDENTIAL_MORTGAGE):
                    self.inflow_coeff[i] = 0.50
                else:
                    self.inflow_coeff[i] = 0.50

        # ── NSFR coefficients ───────────────────────────────────────────────
        self.asf_coeff = np.zeros(n)   # ASF per $1 notional
        self.rsf_coeff = np.zeros(n)   # RSF per $1 notional

        for i, pos in enumerate(positions):
            # ASF factor (based on funding stability and maturity)
            raw_factor = ASF_FACTORS.get(pos.funding_type, 0.50)
            if pos.residual_maturity_funding > 1.0:
                self.asf_coeff[i] = raw_factor
            elif pos.residual_maturity_funding > 0.5:
                self.asf_coeff[i] = raw_factor * 0.75
            else:
                self.asf_coeff[i] = 0.0

            # RSF factor
            base_rsf = RSF_FACTORS.get(pos.hqla_category, 1.00)
            if pos.maturity_years < 0.5:
                self.rsf_coeff[i] = base_rsf * 0.10
            elif pos.maturity_years < 1.0:
                self.rsf_coeff[i] = base_rsf * 0.80
            else:
                self.rsf_coeff[i] = base_rsf

    # ─────────────────────────────────────────────────────────────────────────
    # Metric calculations (vectorized for speed during optimization)
    # ─────────────────────────────────────────────────────────────────────────

    def _total_rwa(self, x: np.ndarray) -> float:
        return float(np.dot(x, self.risk_weights))

    def _total_pnl(self, x: np.ndarray) -> float:
        return float(np.dot(x, self.returns))

    def _lcr(self, x: np.ndarray) -> float:
        """Compute LCR from notional vector x."""
        hqla         = self.portfolio.hqla_buffer + float(np.dot(x, self.hqla_coeff))
        outflows     = float(np.dot(x, self.outflow_coeff))
        raw_inflows  = float(np.dot(x, self.inflow_coeff))
        cap_inflows  = min(raw_inflows, 0.75 * outflows)
        net_outflows = max(outflows - cap_inflows, 1e-9)
        return hqla / net_outflows

    def _nsfr(self, x: np.ndarray) -> float:
        """Compute NSFR from notional vector x."""
        asf_liab = float(np.dot(x, self.asf_coeff))
        asf_cap  = (self.portfolio.cet1_capital + self.portfolio.additional_tier1 +
                    self.portfolio.tier2_capital)
        asf      = asf_cap + asf_liab
        rsf      = float(np.dot(x, self.rsf_coeff))
        return asf / max(rsf, 1e-9)

    # ─────────────────────────────────────────────────────────────────────────
    # Constraint functions (must be >= 0 for scipy)
    # ─────────────────────────────────────────────────────────────────────────

    def _capital_constraint(self, x: np.ndarray) -> float:
        """RWA budget constraint: max_rwa - total_rwa >= 0."""
        return self.max_rwa - self._total_rwa(x)

    def _lcr_constraint(self, x: np.ndarray) -> float:
        """LCR constraint: LCR - target >= 0."""
        return self._lcr(x) - self.lcr_target

    def _nsfr_constraint(self, x: np.ndarray) -> float:
        """NSFR constraint: NSFR - target >= 0."""
        return self._nsfr(x) - self.nsfr_target

    def _sector_constraints(self) -> List[Dict]:
        """
        Concentration constraints: each sector ≤ MAX_SECTOR_CONCENTRATION
        of total portfolio notional.
        """
        sectors = set(p.sector for p in self.positions)
        constraints = []
        for sector in sectors:
            sector_mask = np.array([1.0 if p.sector == sector else 0.0
                                    for p in self.positions])

            def make_constraint(mask):
                def con(x):
                    total   = np.sum(x)
                    sec_tot = np.dot(x, mask)
                    return self.MAX_SECTOR_CONCENTRATION * total - sec_tot
                return con

            constraints.append({"type": "ineq", "fun": make_constraint(sector_mask)})
        return constraints

    # ─────────────────────────────────────────────────────────────────────────
    # Objective
    # ─────────────────────────────────────────────────────────────────────────

    def _objective(self, x: np.ndarray) -> float:
        """Negative P&L (minimize for scipy)."""
        return -self._total_pnl(x)

    def _objective_grad(self, x: np.ndarray) -> np.ndarray:
        """Analytic gradient of objective (negative returns vector)."""
        return -self.returns

    # ─────────────────────────────────────────────────────────────────────────
    # Main optimization
    # ─────────────────────────────────────────────────────────────────────────

    def optimize(self, verbose: bool = False) -> OptimizationResult:
        """
        Run constrained portfolio optimization.

        Uses SLSQP (Sequential Least Squares Programming), which handles
        general nonlinear equality and inequality constraints and respects
        variable bounds. Typically converges in < 100 iterations for
        portfolios of 50–200 positions.

        Returns:
            OptimizationResult with pre/post metrics and optimal notionals.
        """
        x0 = self.orig_notionals.copy()

        constraints = [
            {"type": "ineq", "fun": self._capital_constraint},
            {"type": "ineq", "fun": self._lcr_constraint},
            {"type": "ineq", "fun": self._nsfr_constraint},
        ] + self._sector_constraints()

        result: OptimizeResult = minimize(
            fun=self._objective,
            x0=x0,
            jac=self._objective_grad,
            method="SLSQP",
            bounds=self.bounds,
            constraints=constraints,
            options={"maxiter": 1000, "ftol": 1e-9, "disp": verbose},
        )

        x_opt = np.maximum(result.x, 0.0)  # Enforce non-negativity

        # ── Pre/post metrics ────────────────────────────────────────────────
        orig_pnl   = self._total_pnl(x0)
        opt_pnl    = self._total_pnl(x_opt)
        orig_rwa   = self._total_rwa(x0)
        opt_rwa    = self._total_rwa(x_opt)
        orig_lcr   = self._lcr(x0)
        opt_lcr    = self._lcr(x_opt)
        orig_nsfr  = self._nsfr(x0)
        opt_nsfr   = self._nsfr(x_opt)

        orig_cap   = calculate_capital_ratios(self.portfolio, orig_rwa)
        opt_cap    = calculate_capital_ratios(self.portfolio, opt_rwa)

        # ── Identify binding constraints ─────────────────────────────────────
        binding = []
        tol = 1e-4
        if abs(self._capital_constraint(x_opt)) < tol:
            binding.append("capital_rwa")
        if abs(self._lcr_constraint(x_opt)) < tol:
            binding.append("lcr")
        if abs(self._nsfr_constraint(x_opt)) < tol:
            binding.append("nsfr")

        # ── Shadow prices (finite difference approximation) ──────────────────
        shadow_prices = self._estimate_shadow_prices(x_opt, constraints)

        return OptimizationResult(
            success=result.success,
            message=result.message,
            iterations=result.nit,
            original_pnl_mm=orig_pnl,
            optimized_pnl_mm=opt_pnl,
            pnl_improvement_mm=opt_pnl - orig_pnl,
            pnl_improvement_pct=(opt_pnl - orig_pnl) / abs(orig_pnl) * 100 if orig_pnl != 0 else 0,
            original_rwa_mm=orig_rwa,
            optimized_rwa_mm=opt_rwa,
            original_cet1_ratio=orig_cap["cet1_ratio"],
            optimized_cet1_ratio=opt_cap["cet1_ratio"],
            original_lcr=orig_lcr,
            optimized_lcr=opt_lcr,
            original_nsfr=orig_nsfr,
            optimized_nsfr=opt_nsfr,
            original_notionals=x0,
            optimized_notionals=x_opt,
            position_ids=self.ids,
            binding_constraints=binding,
            shadow_prices=shadow_prices,
        )

    def _estimate_shadow_prices(self, x_opt: np.ndarray,
                                constraints: List[Dict]) -> Dict[str, float]:
        """
        Estimate shadow prices (Lagrange multipliers) via finite differences.

        Shadow price of constraint c: δ(objective) / δ(constraint RHS)
        Interpreted as: the P&L gain from relaxing a constraint by $1mm.
        """
        eps = 1.0   # $1mm perturbation
        shadow = {}

        # Capital shadow price: relax RWA budget by $1mm
        self.max_rwa += eps
        obj_relaxed = self._total_pnl(x_opt)
        self.max_rwa -= eps
        shadow["capital_shadow_price"] = (obj_relaxed - self._total_pnl(x_opt))

        # LCR shadow price: relax target by 1%
        self.lcr_target -= 0.01
        result_lcr = minimize(self._objective, x_opt, jac=self._objective_grad,
                              method="SLSQP", bounds=self.bounds,
                              constraints=constraints,
                              options={"maxiter": 100, "ftol": 1e-6})
        shadow["lcr_shadow_price"] = (-result_lcr.fun - self._total_pnl(x_opt))
        self.lcr_target += 0.01

        return shadow

    # ─────────────────────────────────────────────────────────────────────────
    # Efficient Frontier
    # ─────────────────────────────────────────────────────────────────────────

    def compute_efficient_frontier(self, n_points: int = 20) -> EfficientFrontier:
        """
        Compute the Return-vs-RWA efficient frontier.

        Sweeps the RWA budget from a conservative level to the maximum
        allowed by capital, finding the optimal portfolio at each point.
        This generates the Pareto frontier of return vs capital efficiency.

        Args:
            n_points: Number of frontier points to compute.

        Returns:
            EfficientFrontier with return and RWA arrays.
        """
        # Sweep from 30% to 120% of the actual current-portfolio RWA
        actual_rwa = float(np.dot(self.orig_notionals, self.risk_weights))
        min_rwa   = actual_rwa * 0.30
        max_rwa   = min(actual_rwa * 1.20, self.max_rwa)
        rwa_grid  = np.linspace(min_rwa, max_rwa, n_points)

        returns_list  = []
        rwa_list      = []
        lcr_list      = []
        notional_list = []

        orig_max_rwa = self.max_rwa

        for rwa_budget in rwa_grid:
            self.max_rwa = rwa_budget
            result = self.optimize()

            if result.success or result.optimized_pnl_mm > 0:
                returns_list.append(result.optimized_pnl_mm)
                rwa_list.append(result.optimized_rwa_mm)
                lcr_list.append(result.optimized_lcr)
                notional_list.append(result.optimized_notionals.copy())

        self.max_rwa = orig_max_rwa

        return EfficientFrontier(
            returns=returns_list,
            rwas=rwa_list,
            lcrs=lcr_list,
            notional_paths=notional_list,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # Capital-return attribution
    # ─────────────────────────────────────────────────────────────────────────

    def rorwa_attribution(self, x: Optional[np.ndarray] = None) -> List[Dict]:
        """
        Attribute P&L to positions ranked by Return-on-RWA.

        RoRWA = annual_pnl / rwa = expected_return / risk_weight

        This is the primary metric for deciding which positions to grow vs trim.

        Args:
            x: Notional vector (defaults to original notionals).
        """
        if x is None:
            x = self.orig_notionals

        results = []
        for i, pos in enumerate(self.positions):
            notional = x[i]
            rw       = self.risk_weights[i]
            rwa      = notional * rw
            pnl      = notional * self.returns[i]
            rorwa    = self.returns[i] / rw if rw > 0 else float("inf")

            results.append({
                "id":             pos.id,
                "name":           pos.name,
                "asset_class":    pos.asset_class.value,
                "sector":         pos.sector,
                "notional_mm":    notional,
                "risk_weight":    rw,
                "rwa_mm":         rwa,
                "annual_pnl_mm":  pnl,
                "rorwa":          rorwa,
                "capital_charge": rwa * TARGET_CET1_RATIO * self.COST_OF_EQUITY,
                "economic_pnl":   pnl - rwa * TARGET_CET1_RATIO * self.COST_OF_EQUITY,
                "hqla_contrib":   notional * self.hqla_coeff[i],
            })

        results.sort(key=lambda r: r["rorwa"], reverse=True)
        return results
