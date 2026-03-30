# Dashboard & CLI

**Source files:** `main.py` (CLI), `dashboard.py` (Streamlit)

## Command-Line Interface

### Running

```bash
cd gs_resource_optimizer/
python main.py
```

### Pipeline Stages

The CLI runs five stages sequentially, printing results to stdout:

| Stage | Description | Time |
|-------|-------------|------|
| [1/5] Portfolio Generation | Creates 36 positions + 4 netting sets | < 1ms |
| [2/5] Baseline Metrics | Credit RWA, SA-CCR, Capital Ratios, LCR, NSFR, RoRWA ranking | < 10ms |
| [3/5] Portfolio Optimization | SLSQP solver + before/after comparison + rebalancing actions | 1–5s |
| [4/5] CCAR Stress Testing | All 5 scenarios + pass/fail summary | < 100ms |
| [5/5] Efficient Frontier | 10-point Return-vs-RWA sweep | 10–50s |

### Output Sections

**Capital Adequacy Table** — Shows Credit Risk RWA, SA-CCR RWA, total RWA, all capital ratios with traffic-light status indicators, and remaining RWA capacity.

**Liquidity Metrics Table** — HQLA stock, net cash outflows, LCR, available/required stable funding, NSFR with GREEN/AMBER/RED status labels.

**Top 10 by RoRWA** — Position ranking by Return-on-Risk-Weighted-Assets. This table directly answers: "Which positions generate the most return per unit of regulatory capital consumed?"

**Optimization Results** — Before/after comparison of P&L, RWA, CET1 ratio, LCR, NSFR. Highlights the P&L improvement, capital freed/used, and which constraints are binding at the optimum.

**Top 10 Rebalancing Actions** — Shows how the optimizer recommends changing each position's notional, with the delta and RoRWA for each.

**CCAR Scenario Results** — Post-stress CET1 ratio, LCR, NSFR, credit losses, and pass/fail for each of the five scenarios.

**Efficient Frontier** — Table of (RWA Budget, Maximum P&L, P&L/RWA ratio) showing the trade-off between capital consumption and profitability.

### Formatting Helpers

| Function | Purpose | Example Output |
|----------|---------|----------------|
| `fmt_mm(x)` | Format USD millions | `$      50,000mm` |
| `fmt_pct(x)` | Format as percentage | `8.00%` |
| `fmt_ratio(x)` | Format as ratio | `0.2750×` |
| `color_status(val, good, warn)` | Traffic-light indicator | `✅  50.24%` |

---

## Streamlit Dashboard

### Running

```bash
pip install streamlit plotly
streamlit run dashboard.py
```

Opens in browser at `http://localhost:8501`.

### Sidebar Controls

| Control | Range | Default | Effect |
|---------|-------|---------|--------|
| LCR Target | 1.00–1.50× | 1.10× | Optimizer's minimum LCR constraint |
| NSFR Target | 1.00–1.30× | 1.05× | Optimizer's minimum NSFR constraint |
| CET1 Target | 6–15% | 8% | Display reference only (not an optimizer input) |
| Section | 6 pages | Portfolio Overview | Controls which page is rendered |

Changing the LCR or NSFR slider re-runs the optimizer with the new target. Results are cached via `@st.cache_data`, so only the first computation is slow.

### Page 1: Portfolio Overview

**Key Performance Indicators (KPIs):**
- Number of positions
- Total notional (in $bn)
- CET1 capital
- Total RWA
- Annual P&L

**Visualizations:**

- **Treemap** (left): Portfolio notional broken down by Asset Class → Sector. Uses Plotly's `px.treemap` with blue color scale by notional size. Shows concentration at a glance.

- **Horizontal Bar Chart** (right): RWA by asset class, sorted ascending. Red color scale highlights the most capital-intensive asset classes. Corporate and retail exposures typically dominate.

- **Position-Level Table**: Full detail for every non-derivative position. Columns: Name, Class, Rating, Notional, Risk Weight, RWA, RWA%, RoRWA. Uses Streamlit's `st.dataframe` with formatted strings.

### Page 2: Capital Metrics

**Gauge Charts (row of 4):**
Each gauge uses Plotly's `go.Indicator` with `mode="gauge+number+delta"`:

| Gauge | Range | Warning | Good |
|-------|-------|---------|------|
| CET1 Ratio | 0–25% | 7% | 8% |
| Tier 1 Ratio | 0–20% | 8% | 10% |
| Total Capital Ratio | 0–25% | 10% | 12% |
| Leverage Ratio | 0–10% | 3% | 5% |

Color coding: red zone (below warning), amber zone (warning–good), green zone (above good).

**Capital Stack Bar Chart** (left): Stacked bars for CET1, AT1, Tier 2, and Total Capital. Red dashed line at `8% × RWA` shows the minimum required capital.

**RWA Pie Chart** (right): Donut chart breaking down RWA by risk type — Credit Risk, SA-CCR, Market Risk (estimated at 5% of total), Operational Risk (estimated at 8%).

**RoRWA Bar Chart**: Horizontal bar chart of top 20 positions by RoRWA, colored by asset class. Vertical dashed line at RoRWA = 1.0× marks the breakeven point. Positions to the right are capital-efficient; positions to the left are capital-intensive.

### Page 3: Liquidity (LCR / NSFR)

**Gauge Charts (2):**
- LCR gauge: range 0.5–2.5×, warning at 1.0×, good at 1.1×
- NSFR gauge: range 0.5–2.5×, warning at 1.0×, good at 1.05×

**LCR Bar Chart** (left): Level 1, Level 2A, Level 2B HQLA bars plus Net Outflows bar. Red dashed line at net outflows level shows the minimum HQLA required. Visual comparison shows the HQLA cushion.

**NSFR Bar Chart** (right): ASF Capital, ASF Liabilities, and RSF Required. Shows whether the available stable funding covers the requirement.

**Outflow Breakdown**: Bar chart of 30-day cash outflows by funding type. Non-operational financial at 100% outflow typically dominates. This reveals which funding sources are driving the LCR constraint.

### Page 4: SA-CCR (Derivatives)

**Header KPIs:**
- Total EAD across all netting sets
- Total CCR RWA
- Number of netting sets

**Expandable Netting Set Cards**: One expander per counterparty, showing:
- Net MTM, Replacement Cost, PFE, Multiplier
- Bar chart of SA-CCR add-on by asset class (IR, FX, Credit, Equity)

### Page 5: Capital Optimization

**Solver Status Banner**: Green "Converged" or orange warning with message. Iteration count displayed.

**KPI Row (5 metrics)**:
- P&L Improvement (absolute + percentage delta)
- Capital Freed (RWA reduction, negative if more RWA used)
- CET1 Ratio (post-optimization, with delta)
- LCR (post-optimization, with delta)
- NSFR (post-optimization, with delta)

**Binding Constraints Info Box**: Blue info banner listing which constraints are active at the optimum (e.g. "nsfr"). This tells the analyst which resource is the bottleneck.

**Before/After Bar Chart** (left): Grouped bars comparing P&L, RWA, CET1, LCR, NSFR before and after optimization.

**Efficient Frontier Scatter Plot** (right): Line + markers plot of maximum P&L vs. RWA budget. Markers are colored by LCR (using RdYlGn colorscale — red=low LCR, green=high LCR). Gold star marks the current optimal portfolio. Hovering shows detailed values.

**Rebalancing Waterfall**: Bar chart of position-level notional changes, colored by delta (green=increase, red=decrease). Only shows positions with |delta| > $100mm to reduce noise. Horizontal dashed line at zero separates increases from decreases.

### Page 6: CCAR Stress Testing

**Overall Result Banner**: Pass/fail, worst CET1 ratio, worst scenario name.

**Scenario Selector**: Dropdown to select a specific scenario for detailed view.

**Selected Scenario KPIs (4)**:
- Post-stress CET1 ratio (with delta from pre-stress)
- Post-stress LCR (with delta)
- Post-stress NSFR (with delta)
- Credit losses

**Pass/Fail Alert**: Green success box if passing, red error box with shortfall amount if failing.

**CET1 Across Scenarios** (left): Grouped bar chart — pre-stress vs. post-stress CET1 for each scenario. Orange dashed line at 7% (target CET1), red dashed line at 4.5% (hard minimum). Post-stress bars are color-coded green/amber/red based on where they fall.

**LCR Across Scenarios** (right): Same structure for LCR. Red dashed line at 100% minimum.

**Full Comparison Table**: Streamlit dataframe with all metrics for all scenarios — CET1 pre/post/delta, LCR post, NSFR post, P&L impact, credit losses, RWA increase, and pass/fail icons for each metric.

### Caching Strategy

Three cached functions prevent redundant computation:

```python
@st.cache_data
def load_portfolio():           # Cached: portfolio generation
@st.cache_data
def run_optimization(_portfolio, lcr_target, nsfr_target):  # Re-run if targets change
@st.cache_data
def run_stress(_portfolio):     # Cached: stress testing
```

The `_portfolio` prefix tells Streamlit not to hash the portfolio object (it uses object identity instead). Optimization re-runs when the user changes LCR or NSFR sliders.
