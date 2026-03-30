# Portfolio Optimization

**Source file:** `gs_resource_optimizer/optimization/optimizer.py`
**Solver:** `scipy.optimize.minimize` with SLSQP (Sequential Least Squares Programming)

## Problem Statement

The core question this module answers: **Given a fixed capital base, how should we allocate notional across positions to maximize expected P&L while satisfying all regulatory constraints?**

This is the exact problem Resource Management Strats at major investment banks solve daily — optimizing the deployment of scarce resources (capital, liquidity) across Global Banking & Markets businesses.

## Mathematical Formulation

### Decision Variables

```
x = [x₁, x₂, ..., xₙ]
```

Where `xᵢ` is the **notional amount** (in USD millions) for position `i`. The optimizer adjusts these notionals to maximize the objective.

### Objective Function

```
maximize:  f(x) = Σ xᵢ × rᵢ
```

Where `rᵢ` is the expected annual return for position `i`. Since `scipy.optimize.minimize` minimizes, the code negates the objective:

```python
def _objective(self, x):
    return -np.dot(x, self.returns)
```

The gradient is analytic (no finite-difference approximation needed):

```python
def _objective_grad(self, x):
    return -self.returns   # Constant — objective is linear
```

### Constraints

Five constraint families, all formulated as `g(x) ≥ 0` for scipy's `ineq` constraint type:

#### 1. Capital Constraint (RWA Budget)

```
g₁(x) = max_rwa − Σ xᵢ × rwᵢ ≥ 0
```

Where:
- `max_rwa = CET1_Capital / TARGET_CET1_RATIO` (capital-implied maximum RWA)
- `rwᵢ` = Basel III risk weight for position i

**Interpretation:** Total RWA must not exceed the level at which the CET1 ratio would breach 8.0%.

With $50bn CET1 and 8% target: `max_rwa = 50,000 / 0.08 = $625,000mm`.

```python
def _capital_constraint(self, x):
    return self.max_rwa - np.dot(x, self.risk_weights)
```

#### 2. LCR Constraint

```
g₂(x) = LCR(x) − LCR_TARGET ≥ 0
```

Where `LCR(x) = HQLA(x) / NetOutflows(x)`.

LCR is a **nonlinear** function of x because it involves a ratio. The HQLA numerator and outflow denominator are each linear in x, but their ratio is not. SLSQP handles this correctly.

```python
def _lcr(self, x):
    hqla     = self.portfolio.hqla_buffer + np.dot(x, self.hqla_coeff)
    outflows = np.dot(x, self.outflow_coeff)
    inflows  = np.dot(x, self.inflow_coeff)
    cap_inf  = min(inflows, 0.75 * outflows)
    net_out  = max(outflows - cap_inf, 1e-9)
    return hqla / net_out
```

#### 3. NSFR Constraint

```
g₃(x) = NSFR(x) − NSFR_TARGET ≥ 0
```

Where `NSFR(x) = (ASF_capital + Σ xᵢ × asfᵢ) / (Σ xᵢ × rsfᵢ)`.

Also nonlinear (ratio of two linear functions).

```python
def _nsfr(self, x):
    asf = total_capital + np.dot(x, self.asf_coeff)
    rsf = np.dot(x, self.rsf_coeff)
    return asf / max(rsf, 1e-9)
```

#### 4. Variable Bounds

```
min_notionalᵢ ≤ xᵢ ≤ min(max_notionalᵢ, 3 × current_notionalᵢ)
```

Position-level bounds encode business constraints:
- **Lower bounds**: Committed facilities, regulatory minimums
- **Upper bounds**: Market capacity, concentration policy (capped at 3× current to prevent unrealistic growth)

Passed to scipy as the `bounds` parameter (not as explicit constraints).

#### 5. Sector Concentration

```
g₅ₛ(x) = 0.35 × Σ xᵢ − Σ xᵢ × I[sectorᵢ = s] ≥ 0    ∀ sector s
```

No single sector may exceed 35% of total portfolio notional. One constraint is generated per unique sector in the portfolio.

The constraint uses a closure to capture the sector mask:

```python
def make_constraint(mask):
    def con(x):
        total   = np.sum(x)
        sec_tot = np.dot(x, mask)
        return 0.35 * total - sec_tot
    return con
```

## Vectorized Pre-computation

### Why vectorize?

The SLSQP solver evaluates the objective and all constraints **hundreds of times** during optimization (typically 200–300 iterations). If each evaluation required iterating over all 36 positions and checking Python-level conditions, optimization would be slow.

Instead, `__init__` pre-computes six coefficient vectors:

| Vector | Shape | Meaning |
|--------|-------|---------|
| `self.returns` | (n,) | Expected return per position |
| `self.risk_weights` | (n,) | Basel III risk weight per position |
| `self.hqla_coeff` | (n,) | HQLA contribution per $1 notional |
| `self.outflow_coeff` | (n,) | 30-day outflow per $1 notional |
| `self.inflow_coeff` | (n,) | 30-day inflow per $1 notional |
| `self.asf_coeff` | (n,) | ASF (stable funding) per $1 notional |
| `self.rsf_coeff` | (n,) | RSF (required funding) per $1 notional |

All metric evaluations then reduce to `np.dot(x, coeff)` — a single vectorized operation.

### How coefficients are computed

**HQLA coefficient** for position i:
```python
if hqla_category != NON_HQLA and not is_encumbered:
    hqla_coeff[i] = 1.0 - HQLA_HAIRCUTS[hqla_category]
else:
    hqla_coeff[i] = 0.0
```

**Outflow coefficient** (only for short-term funding):
```python
if residual_maturity_funding <= 30/365:
    outflow_coeff[i] = LCR_OUTFLOW_RATES[funding_type]
else:
    outflow_coeff[i] = 0.0
```

**ASF coefficient** (funding stability × maturity adjustment):
```python
raw = ASF_FACTORS[funding_type]
if residual_maturity_funding > 1.0:    asf_coeff[i] = raw
elif residual_maturity_funding > 0.5:  asf_coeff[i] = raw * 0.75
else:                                   asf_coeff[i] = 0.0
```

**RSF coefficient** (asset illiquidity × maturity adjustment):
```python
base = RSF_FACTORS[hqla_category]
if maturity_years < 0.5:   rsf_coeff[i] = base * 0.10
elif maturity_years < 1.0: rsf_coeff[i] = base * 0.80
else:                       rsf_coeff[i] = base
```

## SLSQP Solver

### Why SLSQP?

SLSQP (Sequential Least Squares Programming) was chosen because:

1. **Handles nonlinear inequality constraints** — LCR and NSFR are ratio constraints (nonlinear in x)
2. **Respects variable bounds** — position min/max notionals
3. **Fast convergence** — typically 200–300 iterations for 36 variables
4. **Analytic gradient support** — we provide the gradient, so no finite-difference overhead
5. **Available in scipy** — no external solver needed

### Solver Parameters

```python
minimize(
    fun=self._objective,
    x0=self.orig_notionals,      # Start from current portfolio
    jac=self._objective_grad,    # Analytic gradient
    method="SLSQP",
    bounds=self.bounds,
    constraints=constraints,     # Capital + LCR + NSFR + sectors
    options={"maxiter": 1000, "ftol": 1e-9, "disp": verbose},
)
```

- **`x0`**: Initial guess is the current portfolio — warm-starting from a feasible point
- **`ftol`**: Function tolerance of 1e-9 ensures high precision
- **`maxiter`**: 1000 iterations (usually converges in 200–300)

## Output: `OptimizationResult`

The result dataclass captures the full before/after comparison:

| Field | Description |
|-------|-------------|
| `success` | Whether the solver converged |
| `iterations` | Number of SLSQP iterations |
| `original_pnl_mm` / `optimized_pnl_mm` | P&L before and after |
| `pnl_improvement_mm` / `_pct` | Absolute and percentage improvement |
| `original_rwa_mm` / `optimized_rwa_mm` | RWA consumed |
| `original_cet1_ratio` / `optimized_cet1_ratio` | Capital ratio impact |
| `original_lcr` / `optimized_lcr` | LCR ratio change |
| `original_nsfr` / `optimized_nsfr` | NSFR ratio change |
| `binding_constraints` | Which constraints are active at optimum |
| `shadow_prices` | Estimated Lagrange multipliers |
| `capital_freed_mm` | RWA delta (negative = more RWA used) |

### Binding Constraints

A constraint is **binding** if its slack is near zero at the optimum (within tolerance 1e-4):

```python
if abs(self._capital_constraint(x_opt)) < 1e-4:
    binding.append("capital_rwa")
```

Binding constraints indicate which resources are the bottleneck. In the demo portfolio, NSFR is typically binding — the bank cannot grow further because it would breach the stable funding requirement.

### Shadow Prices

Shadow prices (Lagrange multipliers) measure the **marginal value of relaxing a constraint by one unit**:

- **Capital shadow price**: How much additional P&L could be generated if the RWA budget increased by $1mm
- **LCR shadow price**: How much additional P&L from relaxing the LCR target by 1%

Estimated via finite differences:

```python
self.max_rwa += 1.0   # Relax by $1mm
obj_relaxed = self._total_pnl(x_opt)
self.max_rwa -= 1.0
shadow["capital"] = obj_relaxed - self._total_pnl(x_opt)
```

## Efficient Frontier

### Function: `compute_efficient_frontier(n_points=20)`

Generates the Pareto frontier of **Return vs. RWA** by sweeping the RWA budget constraint:

```python
rwa_grid = linspace(actual_rwa * 0.30, min(actual_rwa * 1.20, max_rwa), n_points)

for rwa_budget in rwa_grid:
    self.max_rwa = rwa_budget
    result = self.optimize()
    # Record (rwa, return, lcr, notionals)
```

**Output:** `EfficientFrontier` dataclass with parallel arrays:
- `returns`: Maximum achievable P&L at each RWA level
- `rwas`: Actual RWA used (may be less than budget if another constraint binds)
- `lcrs`: LCR at each point
- `notional_paths`: Full notional vector at each point (for portfolio decomposition)

The frontier reveals the **trade-off between capital consumption and profitability**. Points on the frontier are Pareto-optimal — you cannot increase return without using more capital, and vice versa.

## RoRWA Attribution

### Function: `rorwa_attribution(x)`

Decomposes portfolio P&L by position, ranked by Return-on-RWA:

```
RoRWA = expected_return / risk_weight
```

Each position's attribution includes:

| Field | Formula | Interpretation |
|-------|---------|----------------|
| `annual_pnl_mm` | notional × return | Gross P&L contribution |
| `capital_charge` | RWA × TARGET_CET1 × COST_OF_EQUITY | Economic cost of capital |
| `economic_pnl` | annual_pnl − capital_charge | P&L after capital cost |
| `hqla_contrib` | notional × hqla_coeff | Contribution to HQLA buffer |

**`economic_pnl`** is the key decision metric: positions with negative economic P&L are destroying value (their return doesn't cover their capital cost) and should be reduced or exited.
