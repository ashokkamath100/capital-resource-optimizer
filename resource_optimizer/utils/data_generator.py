"""
Synthetic portfolio generator for testing and demonstration.

Generates a realistic Global Banking & Markets portfolio spanning:
    - Investment banking loans (IG and HY corporates)
    - Sovereign bond holdings
    - Financial institution exposures
    - Retail / residential mortgage book
    - Derivatives book (rates, FX, credit) via netting sets
    - HQLA buffer (Level 1/2A/2B assets)

Capital and liquidity parameters are calibrated to a mid-sized G-SIB.
"""

import numpy as np
from typing import List, Tuple

from ..models.portfolio import (
    Portfolio, Position, NettingSet,
    AssetClass, RatingCategory, HQLACategory, FundingType, DerivativeType,
)


def generate_synthetic_portfolio(seed: int = 42) -> Portfolio:
    """
    Generate a synthetic banking portfolio for demonstration.

    Capital base: ~$50bn CET1, ~$600bn RWA, representing a mid-large G-SIB.

    Returns:
        Portfolio with 40 positions across asset classes.
    """
    rng = np.random.default_rng(seed)

    portfolio = Portfolio(
        cet1_capital=50_000.0,       # $50bn CET1
        additional_tier1=8_000.0,    # $8bn AT1
        tier2_capital=12_000.0,      # $12bn Tier 2
        hqla_buffer=15_000.0,        # $15bn external HQLA (cash + central bank reserves)
    )

    positions = []
    pid = 0

    def next_id(prefix: str) -> str:
        nonlocal pid
        pid += 1
        return f"{prefix}-{pid:03d}"

    # ── 1. Sovereign bonds (Level 1 HQLA) ───────────────────────────────────
    sovereigns = [
        ("US Treasuries 2Y", RatingCategory.AAA_AA, 40_000, 2.0, 0.045, HQLACategory.LEVEL_1, "sovereign"),
        ("US Treasuries 10Y", RatingCategory.AAA_AA, 30_000, 10.0, 0.042, HQLACategory.LEVEL_1, "sovereign"),
        ("German Bunds 5Y", RatingCategory.AAA_AA, 15_000, 5.0, 0.035, HQLACategory.LEVEL_1, "sovereign"),
        ("UK Gilts 7Y", RatingCategory.AAA_AA, 10_000, 7.0, 0.038, HQLACategory.LEVEL_1, "sovereign"),
        ("Japan JGBs 10Y", RatingCategory.AAA_AA, 8_000, 10.0, 0.020, HQLACategory.LEVEL_1, "sovereign"),
        ("Brazil Sov Bonds", RatingCategory.BB_B, 3_000, 5.0, 0.085, HQLACategory.NON_HQLA, "EM"),
    ]
    for name, rating, notional, mat, ret, hqla, sector in sovereigns:
        positions.append(Position(
            id=next_id("SOV"), name=name,
            asset_class=AssetClass.SOVEREIGN, rating=rating,
            notional=float(notional), maturity_years=mat,
            expected_return=ret, hqla_category=hqla,
            funding_type=FundingType.SECURED_LEVEL1,
            residual_maturity_funding=rng.uniform(0.25, 2.0),
            min_notional=notional * 0.20, max_notional=notional * 2.0,
            sector=sector,
        ))

    # ── 2. Financial institution exposures ──────────────────────────────────
    banks = [
        ("JPMorgan Senior", RatingCategory.A, 5_000, 3.0, 0.065, "financials"),
        ("Prime Bank Senior", RatingCategory.A, 4_500, 2.0, 0.068, "financials"),
        ("Deutsche Bank Sr", RatingCategory.BBB, 3_000, 1.5, 0.090, "financials"),
        ("UBS Covered Bond", RatingCategory.AAA_AA, 6_000, 5.0, 0.040, "financials"),
        ("MUFG Subordinated", RatingCategory.BBB, 2_000, 5.0, 0.095, "financials"),
        ("Barclays AT1", RatingCategory.BB_B, 1_500, 10.0, 0.110, "financials"),
    ]
    hqla_cats = [HQLACategory.NON_HQLA, HQLACategory.NON_HQLA,
                  HQLACategory.NON_HQLA, HQLACategory.LEVEL_2A,
                  HQLACategory.NON_HQLA, HQLACategory.NON_HQLA]
    # Funding maturities: mix of very short-term (1-7 days) and term funding
    fi_funding_mats = [1/365, 3/365, 7/365, 0.5, 1.0, 2.0]
    fi_funding_types = [
        FundingType.NON_OPERATIONAL_FINANCIAL,
        FundingType.NON_OPERATIONAL_FINANCIAL,
        FundingType.NON_OPERATIONAL_FINANCIAL,
        FundingType.UNSECURED_WHOLESALE,
        FundingType.UNSECURED_WHOLESALE,
        FundingType.UNSECURED_WHOLESALE,
    ]
    for (name, rating, notional, mat, ret, sector), hqla, fmat, ftype in zip(
            banks, hqla_cats, fi_funding_mats, fi_funding_types):
        positions.append(Position(
            id=next_id("FI"), name=name,
            asset_class=AssetClass.FINANCIAL_INSTITUTION, rating=rating,
            notional=float(notional), maturity_years=mat,
            expected_return=ret, hqla_category=hqla,
            funding_type=ftype,
            residual_maturity_funding=fmat,
            min_notional=notional * 0.10, max_notional=notional * 2.5,
            sector=sector,
        ))

    # ── 3. Investment-grade corporates ───────────────────────────────────────
    ig_corps = [
        ("Apple Term Loan", RatingCategory.AAA_AA, 4_000, 3.0, 0.055, "technology"),
        ("Microsoft Revolver", RatingCategory.AAA_AA, 3_500, 2.0, 0.052, "technology"),
        ("Amazon Bond", RatingCategory.A, 5_000, 5.0, 0.070, "technology"),
        ("ExxonMobil Term", RatingCategory.A, 4_500, 4.0, 0.072, "energy"),
        ("Shell Revolving", RatingCategory.A, 3_000, 3.0, 0.068, "energy"),
        ("JPM Bridge Loan", RatingCategory.A, 8_000, 0.5, 0.110, "financials"),
        ("Healthcare IG", RatingCategory.BBB, 6_000, 7.0, 0.085, "healthcare"),
        ("Telecom IG Corp", RatingCategory.BBB, 4_000, 5.0, 0.080, "telecom"),
        ("Consumer Staples", RatingCategory.A, 3_500, 4.0, 0.075, "consumer"),
        ("Industrial Corp", RatingCategory.BBB, 4_000, 6.0, 0.082, "industrial"),
    ]
    for name, rating, notional, mat, ret, sector in ig_corps:
        positions.append(Position(
            id=next_id("CORP"), name=name,
            asset_class=AssetClass.CORPORATE, rating=rating,
            notional=float(notional), maturity_years=mat,
            expected_return=ret, hqla_category=HQLACategory.NON_HQLA,
            funding_type=FundingType.UNSECURED_WHOLESALE,
            residual_maturity_funding=rng.uniform(0.5, 3.0),
            min_notional=notional * 0.05, max_notional=notional * 2.0,
            sector=sector,
        ))

    # ── 4. High-yield / leveraged lending ────────────────────────────────────
    hy_corps = [
        ("LBO Financing A", RatingCategory.BB_B, 3_000, 7.0, 0.130, "private_equity"),
        ("HY Energy Bond", RatingCategory.BB_B, 2_500, 5.0, 0.125, "energy"),
        ("Distressed RE Loan", RatingCategory.BELOW_B, 1_200, 3.0, 0.160, "real_estate"),
        ("Leveraged Revolver", RatingCategory.BB_B, 4_000, 6.0, 0.140, "private_equity"),
    ]
    for name, rating, notional, mat, ret, sector in hy_corps:
        positions.append(Position(
            id=next_id("HY"), name=name,
            asset_class=AssetClass.CORPORATE, rating=rating,
            notional=float(notional), maturity_years=mat,
            expected_return=ret, hqla_category=HQLACategory.NON_HQLA,
            funding_type=FundingType.UNSECURED_WHOLESALE,
            residual_maturity_funding=rng.uniform(0.25, 1.5),
            min_notional=notional * 0.00, max_notional=notional * 1.5,
            sector=sector,
        ))

    # ── 5. Retail & mortgage book ─────────────────────────────────────────────
    retail = [
        ("Residential Mortgages Prime", RatingCategory.AAA_AA, 25_000, 25.0, 0.055,
         AssetClass.RESIDENTIAL_MORTGAGE, HQLACategory.LEVEL_2B_RMBS, "retail"),
        ("Residential Mortgages NonQM", RatingCategory.BBB, 8_000, 20.0, 0.075,
         AssetClass.RESIDENTIAL_MORTGAGE, HQLACategory.NON_HQLA, "retail"),
        ("Credit Card Portfolio", RatingCategory.UNRATED, 12_000, 3.0, 0.130,
         AssetClass.RETAIL, HQLACategory.NON_HQLA, "retail"),
        ("Auto Loans ABS", RatingCategory.AAA_AA, 6_000, 4.0, 0.060,
         AssetClass.RETAIL, HQLACategory.LEVEL_2B_CORPORATE, "retail"),
        ("Student Loans", RatingCategory.UNRATED, 4_000, 10.0, 0.065,
         AssetClass.RETAIL, HQLACategory.NON_HQLA, "retail"),
    ]
    for name, rating, notional, mat, ret, ac, hqla, sector in retail:
        positions.append(Position(
            id=next_id("RETAIL"), name=name,
            asset_class=ac, rating=rating,
            notional=float(notional), maturity_years=mat,
            expected_return=ret, hqla_category=hqla,
            funding_type=FundingType.RETAIL_STABLE,
            residual_maturity_funding=rng.uniform(1.0, 5.0),
            min_notional=notional * 0.50, max_notional=notional * 1.5,
            sector=sector,
        ))

    # ── 6. Commercial real estate ─────────────────────────────────────────────
    cre = [
        ("NYC Office CMBS", RatingCategory.BBB, 5_000, 7.0, 0.090, "real_estate"),
        ("Industrial REIT Loan", RatingCategory.BBB, 3_500, 5.0, 0.085, "real_estate"),
        ("Multifamily CRE", RatingCategory.A, 4_000, 10.0, 0.080, "real_estate"),
    ]
    for name, rating, notional, mat, ret, sector in cre:
        positions.append(Position(
            id=next_id("CRE"), name=name,
            asset_class=AssetClass.COMMERCIAL_RE, rating=rating,
            notional=float(notional), maturity_years=mat,
            expected_return=ret, hqla_category=HQLACategory.NON_HQLA,
            funding_type=FundingType.UNSECURED_WHOLESALE,
            residual_maturity_funding=rng.uniform(0.5, 2.0),
            min_notional=0.0, max_notional=notional * 1.5,
            sector=sector,
        ))

    # ── 7. Equity investments ─────────────────────────────────────────────────
    equities = [
        ("Listed Equity Book", RatingCategory.UNRATED, 3_000, 1.0, 0.100, "equity_book"),
        ("PE / Illiquid Equity", RatingCategory.UNRATED, 2_000, 7.0, 0.150, "private_equity"),
    ]
    for name, rating, notional, mat, ret, sector in equities:
        positions.append(Position(
            id=next_id("EQ"), name=name,
            asset_class=AssetClass.EQUITY, rating=rating,
            notional=float(notional), maturity_years=mat,
            expected_return=ret, hqla_category=HQLACategory.LEVEL_2B_EQUITY,
            funding_type=FundingType.EQUITY,
            residual_maturity_funding=5.0,
            min_notional=0.0, max_notional=notional * 2.0,
            sector=sector,
        ))

    portfolio.positions = positions
    return portfolio


def generate_netting_sets(seed: int = 42) -> List[NettingSet]:
    """
    Generate synthetic derivative netting sets (rates, FX, credit, equity).

    Returns:
        List of NettingSet objects for SA-CCR calculation.
    """
    rng = np.random.default_rng(seed + 1)
    netting_sets = []
    pid = 0

    def next_id(prefix: str) -> str:
        nonlocal pid
        pid += 1
        return f"D-{prefix}-{pid:03d}"

    # ── Interest rate derivatives ─────────────────────────────────────────────
    ns_rates = NettingSet(
        id="NS-RATES-001", counterparty="JPMorgan Chase",
        is_margined=True, margin_threshold=500.0,
    )
    rate_trades = [
        (10_000, 5.0, 0.0, 120.0),     # 5Y receiver IRS — in the money
        (15_000, 10.0, 0.0, -80.0),    # 10Y payer — slight OTM
        (8_000, 2.0, 0.0, 45.0),       # 2Y receiver
        (5_000, 30.0, 0.0, -200.0),    # 30Y payer — long duration
    ]
    for notional, mat, start, rc in rate_trades:
        ns_rates.positions.append(Position(
            id=next_id("IRS"), name=f"IRS {mat}Y",
            asset_class=AssetClass.DERIVATIVES, rating=RatingCategory.A,
            notional=float(notional), maturity_years=mat,
            expected_return=0.002, hqla_category=HQLACategory.NON_HQLA,
            is_derivative=True, derivative_type=DerivativeType.INTEREST_RATE,
            replacement_cost=float(rc), delta_notional=float(notional),
            is_margined=True, start_years=float(start),
            funding_type=FundingType.UNSECURED_WHOLESALE,
        ))
    netting_sets.append(ns_rates)

    # ── FX derivatives ────────────────────────────────────────────────────────
    ns_fx = NettingSet(
        id="NS-FX-001", counterparty="Deutsche Bank",
        is_margined=True, margin_threshold=100.0,
    )
    fx_trades = [
        (2_000, 0.5, 15.0),
        (3_500, 1.0, -25.0),
        (1_800, 2.0, 8.0),
    ]
    for notional, mat, rc in fx_trades:
        ns_fx.positions.append(Position(
            id=next_id("FX"), name=f"FX Fwd {int(mat*12)}M",
            asset_class=AssetClass.DERIVATIVES, rating=RatingCategory.BBB,
            notional=float(notional), maturity_years=mat,
            expected_return=0.001, hqla_category=HQLACategory.NON_HQLA,
            is_derivative=True, derivative_type=DerivativeType.FX,
            replacement_cost=float(rc), delta_notional=float(notional),
            is_margined=True,
            funding_type=FundingType.UNSECURED_WHOLESALE,
        ))
    netting_sets.append(ns_fx)

    # ── Credit derivatives ─────────────────────────────────────────────────────
    ns_credit = NettingSet(
        id="NS-CDS-001", counterparty="Prime Broker",
        is_margined=True, margin_threshold=50.0,
    )
    cds_trades = [
        (1_000, 5.0, DerivativeType.CREDIT_IG, 12.0),
        (500, 5.0, DerivativeType.CREDIT_SG, -35.0),
        (800, 3.0, DerivativeType.CREDIT_IG, 5.0),
    ]
    for notional, mat, dtype, rc in cds_trades:
        ns_credit.positions.append(Position(
            id=next_id("CDS"), name=f"CDS {dtype.value} {int(mat)}Y",
            asset_class=AssetClass.DERIVATIVES, rating=RatingCategory.A,
            notional=float(notional), maturity_years=mat,
            expected_return=0.003, hqla_category=HQLACategory.NON_HQLA,
            is_derivative=True, derivative_type=dtype,
            replacement_cost=float(rc), delta_notional=float(notional),
            is_margined=True,
            funding_type=FundingType.UNSECURED_WHOLESALE,
        ))
    netting_sets.append(ns_credit)

    # ── Equity derivatives ─────────────────────────────────────────────────────
    ns_eq = NettingSet(
        id="NS-EQ-001", counterparty="Morgan Stanley",
        is_margined=True, margin_threshold=200.0,
    )
    eq_trades = [
        (1_500, 1.0, 80.0),
        (2_000, 2.0, -120.0),
    ]
    for notional, mat, rc in eq_trades:
        ns_eq.positions.append(Position(
            id=next_id("EQ"), name=f"Equity Swap {int(mat)}Y",
            asset_class=AssetClass.DERIVATIVES, rating=RatingCategory.A,
            notional=float(notional), maturity_years=mat,
            expected_return=0.005, hqla_category=HQLACategory.NON_HQLA,
            is_derivative=True, derivative_type=DerivativeType.EQUITY,
            replacement_cost=float(rc), delta_notional=float(notional),
            is_margined=True,
            funding_type=FundingType.UNSECURED_WHOLESALE,
        ))
    netting_sets.append(ns_eq)

    return netting_sets
