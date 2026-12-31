"""Calibration, decision replay and promotion rules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd

from .forecast import MODELS

Decision = Literal["inventory", "staffing"]
QUANTILES = (0.50, 0.65, 0.75, 0.85, 0.90, 0.95)
MIN_IMPROVEMENT = 0.02
MAX_SERVICE_DROP = 0.01


@dataclass(frozen=True)
class Economics:
    shortage_per_unit: float = 4.0
    holding_per_unit_week: float = 0.45
    regular_shift: float = 120.0
    flex_per_unit: float = 2.25
    units_per_shift: int = 160


@dataclass(frozen=True)
class Policy:
    model: str
    quantile: float | None
    corrections: dict[str, float]

    def target(self, rows: pd.DataFrame) -> pd.Series:
        point = rows[self.model]
        if self.quantile is None:
            return point.clip(lower=0)
        correction = rows["stratum"].map(self.corrections)
        if correction.isna().any():
            raise ValueError("forecast stratum is missing calibration residuals")
        return (point + correction * rows["scale"]).clip(lower=0)


def calibrate(rows: pd.DataFrame, model: str, quantile: float) -> Policy:
    residuals = (rows["actual"] - rows[model]) / rows["scale"]
    offsets = {
        str(stratum): float(np.quantile(errors, quantile, method="higher"))
        for stratum, errors in residuals.groupby(rows["stratum"])
    }
    return Policy(model, quantile, offsets)


def replay(
    rows: pd.DataFrame, policy: Policy, decision: Decision, economics: Economics
) -> pd.DataFrame:
    limits = policy.target(rows)
    if decision == "staffing":
        shifts = np.ceil(limits / economics.units_per_shift).astype("int64")
        flex = (rows["actual"] - shifts * economics.units_per_shift).clip(lower=0)
        return rows[["issue", "target", "weekday", "actual"]].assign(
            resource=shifts,
            short_units=flex,
            regular_cost=shifts * economics.regular_shift,
            short_cost=flex * economics.flex_per_unit,
        )

    starting_stock = pd.Series(0, index=sorted(rows["sku"].unique()), dtype="int64")
    evidence = []
    for _, week in rows.groupby("issue", sort=True):
        ordered = week.set_index("sku").sort_index()
        base_stock = np.ceil(limits.loc[week.index].to_numpy()).astype("int64")
        by_sku = pd.Series(base_stock, index=week["sku"]).reindex(ordered.index)
        placed_orders = (by_sku - starting_stock).clip(lower=0)
        available = starting_stock + placed_orders
        lost = (ordered["actual"] - available).clip(lower=0)
        starting_stock = (available - ordered["actual"]).clip(lower=0)
        evidence.append(
            ordered[["issue", "target", "actual"]]
            .assign(
                resource=placed_orders,
                ending_units=starting_stock,
                short_units=lost,
                regular_cost=starting_stock * economics.holding_per_unit_week,
                short_cost=lost * economics.shortage_per_unit,
            )
            .reset_index()
        )
    return pd.concat(evidence, ignore_index=True)


def summarize(replay_rows: pd.DataFrame) -> dict[str, float]:
    actual = float(replay_rows["actual"].sum())
    short_units = float(replay_rows["short_units"].sum())
    regular = float(replay_rows["regular_cost"].sum())
    short = float(replay_rows["short_cost"].sum())
    return {
        "cost": regular + short,
        "regular_cost": regular,
        "short_cost": short,
        "service": 1 - short_units / actual if actual else 1.0,
        "actual_units": actual,
        "short_units": short_units,
        "resource": float(replay_rows["resource"].sum()),
    }


def select(
    calibration: pd.DataFrame,
    selection: pd.DataFrame,
    decision: Decision,
    economics: Economics,
) -> tuple[dict[str, Policy], dict[str, dict[str, float]], str]:
    policies: dict[str, Policy] = {}
    metrics: dict[str, dict[str, float]] = {}
    for model in MODELS:
        choices = []
        for quantile in QUANTILES:
            policy = calibrate(calibration, model, quantile)
            result = summarize(replay(selection, policy, decision, economics))
            choices.append((policy, result))
        policies[model], metrics[model] = min(choices, key=lambda item: item[1]["cost"])
    return policies, metrics, choose_model(metrics["naive"], metrics["ml"])


def choose_model(naive: dict[str, float], ml: dict[str, float]) -> str:
    cost_qualified = naive["cost"] > 0 and ml["cost"] <= naive["cost"] * (1 - MIN_IMPROVEMENT)
    service_qualified = ml["service"] >= naive["service"] - MAX_SERVICE_DROP
    return "ml" if cost_qualified and service_qualified else "naive"
