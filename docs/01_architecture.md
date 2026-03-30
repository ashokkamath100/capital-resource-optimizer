# Architecture Overview

## System Design

The Capital & Liquidity Resource Optimizer is organized as a layered Python package where each layer depends only on the layers beneath it. This ensures clean separation between data representation, regulatory calculation engines, optimization logic, and presentation.

```
┌─────────────────────────────────────────────────────────────────┐
│                    Presentation Layer                            │
│         main.py (CLI)  ·  dashboard.py (Streamlit)              │
├─────────────────────────────────────────────────────────────────┤
│                    Application Layer                             │
│   optimization/optimizer.py   ·   stress_testing/scenarios.py   │
├─────────────────────────────────────────────────────────────────┤
│                    Calculation Layer                             │
│   models/basel3.py   ·   models/sacr.py   ·   models/liquidity.py│
├─────────────────────────────────────────────────────────────────┤
│                    Data Layer                                    │
│   models/portfolio.py   ·   utils/data_generator.py             │
└─────────────────────────────────────────────────────────────────┘
```

## Module Dependency Graph

```
portfolio.py ◄──── basel3.py ◄──── optimizer.py ◄──── main.py
     │                                   ▲               │
     ├──────── sacr.py                   │               │
     │                                   │               │
     ├──────── liquidity.py ─────────────┘               │
     │                                                   │
     └──────── data_generator.py ────────────────────────┘
                                                         │
               scenarios.py ─────────────────────────────┘
                   │
                   ├──── basel3.py
                   ├──── liquidity.py
                   └──── sacr.py
```

**Key dependency rules:**

1. `portfolio.py` has zero internal dependencies — it defines pure data structures and enums only.
2. `basel3.py`, `sacr.py`, and `liquidity.py` each depend on `portfolio.py` but never on each other. They are independent calculation engines that can be tested in isolation.
3. `optimizer.py` depends on `portfolio.py`, `basel3.py`, and `liquidity.py` because it must compute all three resource metrics during optimization.
4. `scenarios.py` depends on all three calculation engines because stress testing re-evaluates every metric under shocked conditions.
5. `main.py` and `dashboard.py` sit at the top and orchestrate the full pipeline.

## Data Flow

The end-to-end pipeline from portfolio construction to actionable results:

```
                                         ┌──────────────┐
                                    ┌───►│ Credit RWA   │──┐
                                    │    │ (basel3.py)   │  │
┌────────────────┐    ┌──────────┐  │    └──────────────┘  │   ┌───────────────┐
│ data_generator │───►│ Portfolio │──┤                      ├──►│ Capital Ratios│
│  (synthetic)   │    │ object   │  │    ┌──────────────┐  │   │ CET1/T1/TC   │
└────────────────┘    └──────────┘  ├───►│ SA-CCR EAD   │──┘   └───────┬───────┘
                           │        │    │ (sacr.py)    │               │
                           │        │    └──────────────┘               │
                           │        │                                   ▼
                           │        │    ┌──────────────┐      ┌───────────────┐
                           │        ├───►│ LCR & NSFR   │─────►│ Optimizer     │
                           │        │    │(liquidity.py)│      │ (SLSQP)       │
                           │        │    └──────────────┘      └───────┬───────┘
                           │        │                                  │
                           │        │                                  ▼
                           │        │                          ┌───────────────┐
                           │        │                          │ Optimized     │
                           │        │                          │ Portfolio     │
                           │        │                          │ + Frontier    │
                           │        │                          └───────────────┘
                           │        │
                           │        │    ┌──────────────┐      ┌───────────────┐
                           │        └───►│ Stress Engine│─────►│ StressResult  │
                           │             │(scenarios.py)│      │ per scenario  │
                           │             └──────────────┘      └───────────────┘
                           │
                           ▼
                    ┌──────────────┐
                    │ Dashboard    │  ← renders all outputs
                    │ (Streamlit)  │
                    └──────────────┘
```

## Key Design Decisions

### 1. Dataclass-based data model

All core entities (`Position`, `NettingSet`, `Portfolio`) are Python `dataclass` objects. This provides:
- Type-annotated fields with defaults
- Automatic `__init__`, `__repr__`, and `__eq__`
- Easy deep-copying for stress testing (via `copy.deepcopy`)
- No ORM overhead — the system operates entirely in-memory

### 2. Dict-based return values from calculation functions

Functions like `calculate_credit_rwa()` and `calculate_lcr()` return nested `dict` objects rather than custom result classes. This was chosen because:
- Results are consumed immediately by the dashboard and CLI
- Dicts serialize naturally to JSON for API extension
- The calculation functions are pure (no side effects) — the dicts are their only output

The one exception is `OptimizationResult` and `StressResult`, which are `dataclass` objects because they carry many fields and benefit from attribute access and type safety.

### 3. Vectorized optimization internals

The `ResourceOptimizer` pre-computes per-position coefficients (`hqla_coeff`, `outflow_coeff`, `asf_coeff`, `rsf_coeff`) as NumPy arrays during `__init__`. This allows all constraint evaluations during optimization to be expressed as `np.dot(x, coeff)` operations — extremely fast even at 1000+ iterations.

### 4. Immutable-portfolio stress testing

The `ScenarioEngine` never modifies the original `Portfolio`. Each scenario run:
1. `copy.deepcopy()` the portfolio
2. Applies shocks to the copy
3. Recomputes all metrics on the copy
4. Returns results without side effects

This ensures scenarios are independent and can be run in any order.

### 5. No database or external dependencies

The entire system runs in-memory with a synthetic data generator. This is intentional — the project demonstrates the quantitative methodology and optimization framework, not data pipeline engineering. The `generate_synthetic_portfolio()` function produces a realistic 36-position G-SIB portfolio calibrated to real-world parameters.

## Performance Characteristics

| Operation | Typical Time | Notes |
|-----------|-------------|-------|
| Portfolio generation | < 1ms | Deterministic (seeded RNG) |
| Credit RWA calculation | < 1ms | O(n) scan of positions |
| SA-CCR (4 netting sets) | < 1ms | O(n) per netting set |
| LCR + NSFR | < 1ms | O(n) scan |
| Single optimization | 1–5s | SLSQP, ~200–300 iterations |
| Efficient frontier (10 pts) | 10–50s | 10 independent optimizations |
| All 5 stress scenarios | < 100ms | 5 × deepcopy + recalculate |
| Full `main.py` pipeline | ~30s | Dominated by frontier computation |
