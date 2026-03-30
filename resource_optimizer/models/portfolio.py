"""
Portfolio data structures for capital and liquidity management.

Defines the core data model for positions, netting sets, and portfolios
used throughout the capital and liquidity calculation framework.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, List


class AssetClass(Enum):
    SOVEREIGN = "sovereign"
    FINANCIAL_INSTITUTION = "financial_institution"
    CORPORATE = "corporate"
    RETAIL = "retail"
    RESIDENTIAL_MORTGAGE = "residential_mortgage"
    COMMERCIAL_RE = "commercial_real_estate"
    EQUITY = "equity"
    DERIVATIVES = "derivatives"


class RatingCategory(Enum):
    AAA_AA = "AAA-AA"
    A = "A"
    BBB = "BBB"
    BB_B = "BB-B"
    BELOW_B = "Below B"
    UNRATED = "Unrated"


class HQLACategory(Enum):
    """
    High Quality Liquid Asset categories per Basel III LCR framework.

    Level 1: 0% haircut (cash, central bank reserves, 0% RW sovereign bonds)
    Level 2A: 15% haircut (20% RW sovereign bonds, covered bonds rated AA-)
    Level 2B: 25-50% haircut (RMBS, corporates rated A+/A-, common equities)
    NON_HQLA: Not eligible as liquid assets
    """
    LEVEL_1 = "level_1"
    LEVEL_2A = "level_2a"
    LEVEL_2B_RMBS = "level_2b_rmbs"
    LEVEL_2B_CORPORATE = "level_2b_corporate"
    LEVEL_2B_EQUITY = "level_2b_equity"
    NON_HQLA = "non_hqla"


# LCR haircuts by HQLA category
HQLA_HAIRCUTS = {
    HQLACategory.LEVEL_1: 0.00,
    HQLACategory.LEVEL_2A: 0.15,
    HQLACategory.LEVEL_2B_RMBS: 0.25,
    HQLACategory.LEVEL_2B_CORPORATE: 0.50,
    HQLACategory.LEVEL_2B_EQUITY: 0.50,
    HQLACategory.NON_HQLA: 1.00,  # Not eligible
}


class FundingType(Enum):
    """Liability funding types for LCR outflow and NSFR ASF calculations."""
    RETAIL_STABLE = "retail_stable"           # Insured, stable deposits
    RETAIL_LESS_STABLE = "retail_less_stable" # Less stable retail deposits
    SMALL_BIZ_STABLE = "small_biz_stable"
    SMALL_BIZ_LESS_STABLE = "small_biz_less_stable"
    OPERATIONAL_DEPOSIT = "operational_deposit"
    NON_OPERATIONAL_FINANCIAL = "non_operational_financial"
    UNSECURED_WHOLESALE = "unsecured_wholesale"
    SECURED_LEVEL1 = "secured_level1"         # Secured by L1 HQLA
    SECURED_LEVEL2A = "secured_level2a"
    SECURED_OTHER = "secured_other"
    EQUITY = "equity"
    TIER1_CAPITAL = "tier1_capital"
    TIER2_CAPITAL = "tier2_capital"


class DerivativeType(Enum):
    INTEREST_RATE = "interest_rate"
    FX = "fx"
    CREDIT_IG = "credit_ig"       # Investment grade CDS
    CREDIT_SG = "credit_sg"       # Sub-investment grade CDS
    EQUITY = "equity"
    COMMODITY_ENERGY = "commodity_energy"
    COMMODITY_METALS = "commodity_metals"
    COMMODITY_OTHER = "commodity_other"


@dataclass
class Position:
    """
    Represents a single position in the portfolio.

    Captures all attributes needed for capital (Basel III SA), liquidity
    (LCR/NSFR), and SA-CCR derivative calculations.
    """
    id: str
    name: str
    asset_class: AssetClass
    rating: RatingCategory
    notional: float               # USD millions
    maturity_years: float
    expected_return: float        # Annual return as decimal (e.g. 0.05 = 5%)

    # Liquidity classification
    hqla_category: HQLACategory = HQLACategory.NON_HQLA
    is_encumbered: bool = False   # Pledged as collateral

    # Book classification
    is_trading_book: bool = False

    # Derivative-specific fields (used only if asset_class == DERIVATIVES)
    is_derivative: bool = False
    derivative_type: DerivativeType = DerivativeType.FX
    replacement_cost: float = 0.0     # Current mark-to-market value (USD mm)
    delta_notional: float = 0.0       # Risk-adjusted notional for SA-CCR
    is_margined: bool = True
    start_years: float = 0.0          # For interest rate: accrual start date

    # Funding side (liabilities against this asset)
    funding_type: FundingType = FundingType.UNSECURED_WHOLESALE
    residual_maturity_funding: float = 0.5  # Funding maturity in years

    # Optimization bounds (notional)
    min_notional: float = 0.0
    max_notional: float = float("inf")

    # Sector for concentration limits
    sector: str = "other"

    @property
    def effective_notional(self) -> float:
        """Notional adjusted for HQLA haircut (for liquidity calculations)."""
        haircut = HQLA_HAIRCUTS.get(self.hqla_category, 1.0)
        return self.notional * (1 - haircut)

    @property
    def annual_pnl(self) -> float:
        """Expected annual P&L in USD millions."""
        return self.notional * self.expected_return


@dataclass
class NettingSet:
    """
    A netting set groups derivative positions that can be offset
    under a legally enforceable netting agreement (e.g. ISDA CSA).
    """
    id: str
    counterparty: str
    positions: List[Position] = field(default_factory=list)
    margin_threshold: float = 0.0   # USD millions
    minimum_transfer_amount: float = 0.0
    is_margined: bool = True

    @property
    def net_mtm(self) -> float:
        return sum(p.replacement_cost for p in self.positions)


@dataclass
class Portfolio:
    """
    A portfolio of positions and netting sets with aggregated risk metrics.

    Capital is specified exogenously (regulatory capital stack) while
    positions represent the asset side to be optimized.
    """
    positions: List[Position] = field(default_factory=list)
    netting_sets: List[NettingSet] = field(default_factory=list)

    # Capital stack (USD millions)
    cet1_capital: float = 0.0
    additional_tier1: float = 0.0
    tier2_capital: float = 0.0

    # Liquidity buffer
    hqla_buffer: float = 0.0   # External HQLA not in positions (cash, etc.)

    @property
    def tier1_capital(self) -> float:
        return self.cet1_capital + self.additional_tier1

    @property
    def total_capital(self) -> float:
        return self.cet1_capital + self.additional_tier1 + self.tier2_capital

    @property
    def total_notional(self) -> float:
        return sum(p.notional for p in self.positions)

    @property
    def total_annual_pnl(self) -> float:
        return sum(p.annual_pnl for p in self.positions)

    def get_positions_by_class(self, asset_class: AssetClass) -> List[Position]:
        return [p for p in self.positions if p.asset_class == asset_class]

    def get_non_derivative_positions(self) -> List[Position]:
        return [p for p in self.positions if not p.is_derivative]

    def get_derivative_positions(self) -> List[Position]:
        return [p for p in self.positions if p.is_derivative]

    def get_hqla_positions(self) -> List[Position]:
        return [p for p in self.positions
                if p.hqla_category != HQLACategory.NON_HQLA and not p.is_encumbered]

    def __len__(self) -> int:
        return len(self.positions)
