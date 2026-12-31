# Operations runbook

The batch is the writer. The dashboard and API are read-only consumers. The
study runner fits models in memory, then publishes the derived forecasts,
policy choices and evidence as JSON. Serving does not import a pickle or fit
a model to handle an HTTP request.

## Input and scheduling

Provide a UTF-8 CSV with `date,sku,units`, one row per calendar day and SKU.
Use ISO civil dates, stable SKU identifiers, and nonnegative integer gross
units. Aggregate sales upstream and handle cancellations consistently. Sparse
dates and SKUs represent zero units within a verified complete window. The first
partial week is discarded and the most recent complete Sunday sets the issue
date. Supply `--through YYYY-MM-DD` when a trusted ingestion watermark confirms
coverage past the last row, such as a Sunday with no sales. A missing feed and a
true zero can look identical to this schema. Validate upstream completeness
before running the batch. The minimum is 72 complete weeks.

Run the batch after the previous Sunday has closed. Carry an immutable copy of
each input, the code revision, the Python lock and the original run ID for
reproducibility. Run one scheduling job per artifact store. Issue generation and
activation are separate commands so a slow or retried historical job cannot
silently replace a current plan during normal operation.

```bash
uv run --locked demand-plan run --sales .local/current-sales.csv \
  --source "Weekly sales" --revision "$(git rev-parse HEAD)" --store .local/store
uv run --locked demand-plan activate RUN_ID --store .local/store
```

Before activation, inspect the generated run under `.local/store/runs/` and
confirm its issue date, completeness and policy metrics. The candidate must
clear the validation cost and service gates to become the selected model.
Review the holdout and compare a new candidate in shadow mode with actual costs
and service outcomes before sending any plan to ordering or scheduling systems.
Inventory users subtract measured on-hand from the stock target. Warehouse
users apply local shift and capacity constraints.

## Container and endpoints

```bash
docker build -t demand-planning .
docker volume create demand-planning-data
docker run --rm -it --mount type=volume,src=demand-planning-data,dst=/var/lib/demand \
  demand-planning demand-plan demo-data --out sales.csv
docker run --rm -it --mount type=volume,src=demand-planning-data,dst=/var/lib/demand \
  demand-planning demand-plan run --sales sales.csv --source "Synthetic demo" --activate
docker run --rm -p 127.0.0.1:3000:3000 \
  --read-only --mount type=volume,src=demand-planning-data,dst=/var/lib/demand,readonly \
  demand-planning
```

| Endpoint | Purpose |
| --- | --- |
| `GET /` | Dashboard |
| `GET /healthz` | HTTP process liveness |
| `GET /readyz` | Active snapshot passes integrity and schema checks |
| `GET /api/v1/snapshot` | Atomic plan plus evidence, versioned by ETag |
| `GET /openapi.json` | Machine-readable routes |

Unready responses use HTTP 503. For a live deployment, terminate TLS and enforce
access at the gateway. Keep the batch write mount separate from the serving read
mount. Use the issue date for freshness alerting and the request logs for rate,
status and timing measurements at the gateway. Neither endpoint accepts writes.

## Verify outcomes and roll back

Run monitoring with the actuals available through the end of the issued week.
Pin the snapshot via `--run-id` so the monitor can join the proper issued plan
even if a new week is already active.

```bash
uv run --locked demand-plan monitor --sales .local/closed-sales.csv \
  --through YYYY-MM-DD --run-id ISSUED_RUN_ID --store .local/store
uv run --locked demand-plan activate PREVIOUS_RUN_ID --store .local/store
```

The monitor emits JSON with label maturity, selected and seasonal-naive errors,
empirical band coverage and a simple volume shift check against the prior eight
weeks. Alerts trigger on WAPE deterioration of more than 20 points, coverage
under 60%, or volume outside 70–130% of the reference. These are operational
triage thresholds. Route alerts from the JSON status to whoever owns the weekly
data feed and planning process.

A rollback verifies the old snapshot before atomically switching the pointer.
Confirm `/readyz` returns the intended run ID. If the previous issue is too old
to use, pause the release and recompute the intended plan from verified sales.
Retain the original issued run and input for audit. Concurrent API requests
each see a complete active snapshot.
