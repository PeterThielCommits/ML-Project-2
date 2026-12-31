# Demand Planning Lab

I built an end-to-end retail forecasting study around two Monday decisions: how
much inventory to make available, and how many warehouse shifts to book. The
pipeline compares a seasonal-naive baseline with histogram gradient boosting
on real UK retail sales, then measures the policies in a cost and service replay.

| 16-week holdout | Raw seasonal naive | Tuned seasonal naive | Tuned ML |
| --- | ---: | ---: | ---: |
| Inventory cost | £425,121 | **£327,015** | £306,230 |
| Inventory fill rate | 71.1% | **85.9%** | 83.1% |
| Staffing cost | £363,914 | **£356,020** | £354,786 |
| Work covered by scheduled shifts | 78.5% | **85.9%** | 78.1% |

**Selected policy: tuned seasonal naive for both decisions.** Calibration alone
cut modeled inventory cost by **23.1%** and increased fill by **14.8 percentage
points** relative to the raw baseline. ML improved point accuracy for both
tasks. Its smaller stock and staffing buffers led to service losses beyond
the validation guardrail. Bold values indicate the selected policy.

[Research results](docs/results.md) · [Evaluation protocol](docs/protocol.md) · [Operations runbook](docs/operations.md)

## Run the dashboard

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). The demo creates deterministic
synthetic sales and completes the batch without a dataset download.

```bash
uv sync --locked
uv run --locked demand-plan demo-data --out .local/sales.csv
uv run --locked demand-plan run --sales .local/sales.csv \
  --source "Synthetic demo" --store .local/demo --activate
uv run --locked demand-plan serve --store .local/demo
```

Open [http://127.0.0.1:3000](http://127.0.0.1:3000) to switch decisions, inspect
weekly costs, reprice a shortage scenario, or filter the next week's stock plan.
The same snapshot is available at `GET /api/v1/snapshot`.

## Reproduce the retail study

```bash
uv run --locked demand-plan prepare-uci --out .local/uci-sales.csv
uv run --locked demand-plan run --sales .local/uci-sales.csv \
  --source "UCI Online Retail II · United Kingdom" \
  --revision "$(git rev-parse HEAD)" --store .local/research --activate
uv run --locked demand-plan serve --store .local/research
```

The input is a daily sales contract. The batch fixes the eligible assortment
using early history, builds point-in-time features, and fits separate models
for weekly SKU demand and daily warehouse workload. Calibration and policy
selection precede the 16-week holdout. The batch then publishes an immutable
snapshot containing the evidence and the next plan.

The UCI source contains recorded sales. True demand during stockouts, measured
warehouse staffing, lead times and actual unit economics are unavailable. The
monetary and service outcomes are simulated under the [protocol](docs/protocol.md).

## Verify

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest --cov=demand_planning --cov-fail-under=80
docker build -t demand-planning .
```

GitHub Actions runs the checks inside the pinned build and smoke-tests the
unprivileged runtime with the synthetic batch on an isolated Docker network.
