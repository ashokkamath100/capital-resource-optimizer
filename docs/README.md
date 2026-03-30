# Capital & Liquidity Resource Optimizer — Documentation Index

## Overview

The Capital & Liquidity Resource Optimizer is a Python framework for **capital and liquidity resource management** in a Global Banking & Markets context. It implements the core regulatory calculations and optimization techniques used by quantitative strategists to maximize business profitability while satisfying Basel III capital requirements, LCR/NSFR liquidity constraints, and CCAR stress-testing standards.

## Documentation Contents

| Document | Description |
|----------|-------------|
| [Architecture Overview](./01_architecture.md) | System design, module layout, data flow, and dependency graph |
| [Data Model](./02_data_model.md) | `Position`, `NettingSet`, and `Portfolio` dataclasses — fields, enums, and design rationale |
| [Basel III Credit Risk (SA)](./03_basel3_credit_rwa.md) | Standardized Approach risk weights, CET1/Tier 1/Total Capital ratios, RoRWA analytics, and marginal RWA pre-trade checks |
| [SA-CCR (Derivatives)](./04_sacr_derivatives.md) | Counterparty Credit Risk for derivatives — Replacement Cost, PFE, add-on aggregation with correlation, EAD formula |
| [Liquidity: LCR & NSFR](./05_liquidity_lcr_nsfr.md) | Liquidity Coverage Ratio and Net Stable Funding Ratio — HQLA stock, outflow/inflow rates, ASF/RSF factors, regulatory caps |
| [Portfolio Optimization](./06_optimization.md) | SLSQP constrained optimization — objective function, constraint formulation, vectorized metric computation, efficient frontier, shadow prices |
| [CCAR Stress Testing](./07_stress_testing.md) | Scenario engine — rating migration, return shocks, credit losses, capital depletion, and the five built-in Fed-calibrated scenarios |
| [Synthetic Data Generator](./08_data_generator.md) | How the demo portfolio is constructed — 36 positions across 7 asset classes, 4 derivative netting sets, calibrated to a mid-large G-SIB |
| [Dashboard & CLI](./09_dashboard_cli.md) | Streamlit dashboard pages and the command-line runner — how to launch, what each view shows, and how parameters interact |
| [Regulatory Reference](./10_regulatory_reference.md) | Mapping of code implementations to BCBS standards (d457, d424, d238, d295), US rule citations, and key formulas |

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Run command-line demo
python main.py

# Launch interactive dashboard
streamlit run dashboard.py
```

## Project Structure

```
gs_resource_optimizer/
├── main.py                          # CLI entry point
├── dashboard.py                     # Streamlit interactive dashboard
├── requirements.txt
├── docs/                            # This documentation
└── gs_resource_optimizer/           # Python package
    ├── __init__.py
    ├── models/
    │   ├── portfolio.py             # Core data model (Position, Portfolio, NettingSet)
    │   ├── basel3.py                # Basel III SA credit risk RWA
    │   ├── sacr.py                  # SA-CCR (Standardized Approach for CCR)
    │   └── liquidity.py             # LCR and NSFR
    ├── optimization/
    │   └── optimizer.py             # ResourceOptimizer (SLSQP), EfficientFrontier
    ├── stress_testing/
    │   └── scenarios.py             # CCAR ScenarioEngine, 5 built-in scenarios
    └── utils/
        └── data_generator.py        # Synthetic portfolio and netting set generation
```
