"""Batch, artifact, monitoring and serving commands."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import pandas as pd

from .artifacts import Store
from .data import demo_sales, prepare_uci, read_sales
from .monitor import check
from .study import run_study


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="demand-plan", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    demo = commands.add_parser("demo-data", help="generate deterministic offline sales")
    demo.add_argument("--out", type=Path, required=True)

    uci = commands.add_parser("prepare-uci", help="prepare the pinned UCI Online Retail II release")
    uci.add_argument("--archive", type=Path, default=Path(".local/online-retail-ii.zip"))
    uci.add_argument("--out", type=Path, required=True)

    batch = commands.add_parser("run", help="fit, backtest, score and publish a snapshot")
    batch.add_argument("--sales", type=Path, required=True)
    batch.add_argument("--source", required=True)
    batch.add_argument(
        "--revision", default=os.environ.get("DEMAND_REVISION", "demand-planning 1.0.0")
    )
    batch.add_argument("--through", type=pd.Timestamp)
    batch.add_argument("--activate", action="store_true")

    activate = commands.add_parser("activate", help="switch the active pointer to a verified run")
    activate.add_argument("run_id")

    monitor = commands.add_parser("monitor", help="evaluate an issued plan when actuals arrive")
    monitor.add_argument("--sales", type=Path, required=True)
    monitor.add_argument("--through", type=pd.Timestamp)
    monitor.add_argument("--run-id")

    serve = commands.add_parser("serve", help="serve the dashboard and read-only API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", default=3000, type=int)

    for command in (batch, activate, monitor, serve):
        command.add_argument(
            "--store", type=Path, default=Path(os.environ.get("DEMAND_STORE", ".local/store"))
        )
    return parser


def main() -> None:
    parser = _parser()
    args = parser.parse_args()
    try:
        if args.command == "demo-data":
            demo_sales(args.out)
            return
        if args.command == "prepare-uci":
            prepare_uci(args.archive, args.out)
            return
        store = Store(args.store)
        if args.command == "run":
            snapshot = run_study(
                read_sales(args.sales),
                source=args.source,
                revision=args.revision,
                through=args.through,
            )
            run_id = store.publish(snapshot)
            if args.activate:
                store.activate(run_id)
            print(
                json.dumps({"run_id": run_id, "issue": snapshot["issue"], "active": args.activate})
            )
        elif args.command == "activate":
            store.activate(args.run_id)
            print(json.dumps({"active_run_id": args.run_id}))
        elif args.command == "monitor":
            run_id, snapshot = (
                (args.run_id, store.read(args.run_id)) if args.run_id else store.active()
            )
            summary = check(snapshot, read_sales(args.sales), args.through)
            print(json.dumps({"run_id": run_id, **summary}, indent=2, allow_nan=False))
        elif args.command == "serve":
            import uvicorn

            from .api import create_app

            uvicorn.run(create_app(args.store), host=args.host, port=args.port)
    except (OSError, ValueError) as exc:
        parser.exit(status=1, message=f"demand-plan: {exc}\n")
