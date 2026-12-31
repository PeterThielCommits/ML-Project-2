"""Join delayed actuals to the exact snapshot used for planning."""

from __future__ import annotations

from datetime import timedelta

import pandas as pd

from .data import Sales
from .study import accuracy


def check(snapshot: dict, sales: Sales, through: pd.Timestamp | None = None) -> dict:
    issue = pd.Timestamp(snapshot["issue"])
    end = issue + timedelta(days=7)
    newest = sales.daily["date"].max()
    if through is None:
        through = newest
    if through < newest:
        raise ValueError("observed-through date precedes the last sales row")
    result = {"issue": snapshot["issue"], "observed_through": through.date().isoformat()}
    if through < end - timedelta(days=1):
        return {
            **result,
            "status": "awaiting_actuals",
            "expected_through": (end - timedelta(days=1)).date().isoformat(),
        }

    inventory = pd.DataFrame(snapshot["inventory"]["plan"]).set_index("sku")
    available = sales.daily.loc[
        sales.daily["date"].between(issue, end, inclusive="left")
        & sales.daily["sku"].isin(inventory.index)
    ]
    inventory["actual"] = (
        available.groupby("sku")["units"].sum().reindex(inventory.index, fill_value=0)
    )
    staffing = pd.DataFrame(snapshot["staffing"]["plan"]).set_index("date")
    daily = available.groupby("date")["units"].sum()
    daily.index = daily.index.strftime("%Y-%m-%d")
    staffing["actual"] = daily.reindex(staffing.index, fill_value=0)

    alerts = []
    for name, rows in (("inventory", inventory), ("staffing", staffing)):
        observed = rows["actual"]
        planned = accuracy(observed, rows["forecast"])
        seasonal = accuracy(observed, rows["naive_forecast"])
        reference = snapshot[name]["accuracy"][snapshot[name]["selected_model"]]["wape"]
        if (
            planned["wape"] is not None
            and reference is not None
            and planned["wape"] > reference + 0.20
        ):
            alerts.append(f"{name}: WAPE is over 20 points above holdout")
        coverage = float(observed.between(rows["lower"], rows["upper"]).mean())
        if coverage < 0.60:
            alerts.append(f"{name}: less than 60% within the calibrated 80% band")
        result[name] = {"observed": planned, "seasonal_naive": seasonal, "coverage": coverage}

    recent = list(snapshot["recent_weekly_units"].values())[-8:]
    typical_week = sum(recent) / len(recent) if recent else 0
    ratio = float(staffing["actual"].sum()) / typical_week if typical_week else None
    if ratio is not None and not 0.70 <= ratio <= 1.30:
        alerts.append("total weekly volume is outside 70–130% of its recent mean")
    return {
        **result,
        "status": "alert" if alerts else "ok",
        "volume_ratio": ratio,
        "alerts": alerts,
    }
