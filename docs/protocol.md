# Research protocol

## Decision and target

Every Monday, an inventory planner proposes stock targets for the next seven days.
A warehouse planner schedules regular picking shifts for each day of that week.
Both policies use information through the previous Sunday. The output is a plan
for review. The batch never writes to a purchasing or scheduling system.

Observed gross units sold are the target. The UCI Online Retail II study uses
positive merchandise sales for the United Kingdom, excluding cancelled invoices,
returns and non-merchandise codes. Selection fixes the 80 highest-volume SKUs
using only the first 26 complete weeks. Staffing measures unit throughput for
that same assortment, using one unit of picking work per unit sold.

## Time and evidence

| Window | Use | Information boundary |
| --- | --- | --- |
| Fit | Learn point forecasts and freeze the assortment | Ends 40 weeks before the last complete Sunday |
| Calibration · 12 weeks | Estimate scaled signed errors by model and decision | Fit models are frozen |
| Selection · 12 weeks | Choose each model's policy quantile and the default model per decision | Compare operating costs and service guardrails |
| Holdout · 16 weeks | Report accuracy, cost, uncertainty and failures | No fit, calibration or selection |
| Next issue | Score one Monday using newly observed lag values | Models and policy selection stay frozen for this run |

Each holdout origin is one week apart. Its prediction may use sales from earlier
holdout weeks, as a live Monday batch would. Targets within the origin week are
unavailable to every feature. Models are fitted once per run to isolate the value
of newly available lag observations. Weekly SKU and daily warehouse models use
the same issue clock. Calendar features are pre-known.

The baseline repeats the previous week's observed sales, including the matching
weekday at the warehouse. Apply the same residual-calibration procedure to this
baseline and to the tree model. Also report the cost of acting on the raw naive
point prediction as a reference for the value of policy tuning.

## Operating assumptions

Inventory is replenished before Monday sales. Start each comparison window from
zero simulated on-hand, carry excess stock between weeks, and lose demand above
available stock. Each lost unit costs £4 and each end-of-week unit costs £0.45.
A stock target determines an order only after subtracting current on-hand. The
published plan exposes the stock target because measured on-hand is unavailable.

Staffing has a planned shift capacity of 160 units and cost of £120 per shift.
A shift can process the configured number of units. Excess units incur £2.25 per
unit of flex capacity. Scheduled shifts are whole integers, rounded up from the
policy's capacity target. Both workloads and costs are simulation assumptions.

Choose the quantile with the lowest selection-period cost among q50, q65, q75,
q85, q90 and q95. The ML policy must also beat the tuned baseline by at least 2%
and stay within one percentage point of baseline service on the selection window.
Service means unit fill for inventory and share of workload covered by regular
staffing capacity. Otherwise select the tuned baseline. Holdout comparisons
report both models even when the baseline is selected.

Report WAPE, signed bias, and MAE for point accuracy. Use paired moving-block
bootstrap over weeks for the ML-versus-tuned-baseline cost delta, and vary shortage
prices while holding actions fixed to show where a decision changes sign.
Show cost components, service trade-offs, and difficult weeks. Simulated costs,
capacity and unmet units are counterfactual proxies.

## Acceptance checks

A future-sales mutation cannot alter a feature at the same issue. Every output
row can be traced to an origin, target and immutable data and policy version.
Controlled fixtures verify stock carryover, shift rounding, evaluation windows,
promotion gates, artifact activation and rollback. The offline synthetic smoke
test must produce a batch, publish it, and serve it without network access.
A separate UCI run supplies the research evidence.
