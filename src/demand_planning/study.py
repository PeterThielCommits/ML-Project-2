"""Replay the preregistered study and produce the next planning snapshot."""

from __future__ import annotations

import math
from dataclasses import asdict
from datetime import timedelta

import numpy as np
import pandas as pd
import sklearn

from .data import Sales, Windows, make_panel, study_windows
from .forecast import MODELS, make_examples, score
from .policy import (
    MAX_SERVICE_DROP,
    MIN_IMPROVEMENT,
    Decision,
    Economics,
    Policy,
    calibrate,
    choose_model,
    replay,
    select,
    summarize,
)


def accuracy(actual: pd.Series, forecast: pd.Series) -> dict:
    errors = forecast - actual
    total = float(actual.sum())
    return {
        "wape": float(errors.abs().sum()) / total if total else None,
        "bias": float(errors.sum()) / total if total else None,
        "mae": float(errors.abs().mean()),
    }


def cost_delta_interval(baseline: np.ndarray, candidate: np.ndarray) -> list[float] | None:
    """Paired circular 4-week bootstrap of realized weekly cost paths."""
    n = len(baseline)
    block = 4
    rng = np.random.default_rng(23)
    starts = rng.integers(n, size=(2000, math.ceil(n / block)))
    sample = ((starts[:, :, None] + np.arange(block)) % n).reshape(2000, -1)[:, :n]
    baseline_sum = baseline[sample].sum(axis=1)
    candidate_sum = candidate[sample].sum(axis=1)
    valid = baseline_sum > 0
    if not valid.any():
        return None
    gains = 100 * (baseline_sum[valid] - candidate_sum[valid]) / baseline_sum[valid]
    return np.quantile(gains, [0.025, 0.975]).round(3).tolist()


def _week_cost(evidence: pd.DataFrame) -> pd.Series:
    costs = evidence["regular_cost"] + evidence["short_cost"]
    return costs.groupby(evidence["issue"]).sum()


def _slices(
    outcomes: dict[str, pd.DataFrame], decision: Decision, fit: pd.DataFrame
) -> dict[str, dict]:
    slices = {}
    if decision == "inventory":
        fit_volume = fit.groupby("sku")["actual"].sum()
        rank = fit_volume.sort_index().sort_values(ascending=False, kind="stable")
        top = rank.head(math.ceil(len(rank) / 2)).index
        masks = {
            "Higher-volume SKUs": outcomes["naive"]["sku"].isin(top),
            "Lower-volume SKUs": ~outcomes["naive"]["sku"].isin(top),
        }
    else:
        weekend = outcomes["naive"]["weekday"] >= 5
        masks = {"Weekdays": ~weekend, "Weekend": weekend}
    for name, mask in masks.items():
        if mask.any():
            slices[name] = {model: summarize(outcomes[model].loc[mask]) for model in MODELS}
    return slices


def _next_plan(
    rows: pd.DataFrame,
    policy: Policy,
    calibration: pd.DataFrame,
    decision: Decision,
    economics: Economics,
) -> list[dict]:
    model = policy.model
    plan = pd.DataFrame(
        {
            "date": rows["target"].dt.strftime("%Y-%m-%d"),
            "forecast": rows[model].round(2),
            "naive_forecast": rows["naive"].round(2),
            "lower": calibrate(calibration, model, 0.10).target(rows).round(2),
            "upper": calibrate(calibration, model, 0.90).target(rows).round(2),
            "target_units": np.ceil(policy.target(rows)).astype("int64"),
        }
    )
    if decision == "inventory":
        plan["sku"] = rows["sku"]
    else:
        plan["regular_shifts"] = np.ceil(plan["target_units"] / economics.units_per_shift).astype(
            int
        )
        plan["regular_capacity"] = plan["regular_shifts"] * economics.units_per_shift
    return plan.to_dict(orient="records")


def _decision_report(
    scored: pd.DataFrame, windows: Windows, decision: Decision, economics: Economics
) -> dict:
    fit = scored.loc[windows.fit.contains(scored["issue"])]
    calibration = scored.loc[windows.calibration.contains(scored["issue"])]
    selection = scored.loc[windows.selection.contains(scored["issue"])]
    holdout = scored.loc[windows.holdout.contains(scored["issue"])]
    future = scored.loc[scored["issue"] == windows.holdout.end]
    policies, validation, selected = select(calibration, selection, decision, economics)
    all_policies = {"raw_naive": Policy("naive", None, {}), **policies}
    outcomes = {
        model: replay(holdout, policy, decision, economics)
        for model, policy in all_policies.items()
    }
    metrics = {model: summarize(values) for model, values in outcomes.items()}
    weekly = pd.DataFrame({model: _week_cost(values) for model, values in outcomes.items()})
    baseline = metrics["naive"]["cost"]
    ml = metrics["ml"]["cost"]
    sensitivity = []
    for factor in (0.5, 0.75, 1, 1.25, 1.5, 2):
        costs = {
            model: result["regular_cost"] + factor * result["short_cost"]
            for model, result in metrics.items()
        }
        sensitivity.append({"shortage_multiplier": factor, **costs})
    weekly.index = weekly.index.strftime("%Y-%m-%d")
    predictive = {}
    for model in MODELS:
        low = calibrate(calibration, model, 0.10).target(holdout)
        high = calibrate(calibration, model, 0.90).target(holdout)
        predictive[model] = {
            **accuracy(holdout["actual"], holdout[model]),
            "interval_coverage": float(holdout["actual"].between(low, high).mean()),
            "interval_width": float((high - low).mean()),
        }
    return {
        "selected_model": selected,
        "policies": {key: asdict(value) for key, value in all_policies.items()},
        "selection": validation,
        "holdout": metrics,
        "accuracy": predictive,
        "ml_savings": baseline - ml,
        "ml_savings_pct": 100 * (baseline - ml) / baseline if baseline else None,
        "ml_savings_pct_interval": cost_delta_interval(
            weekly["naive"].to_numpy(), weekly["ml"].to_numpy()
        ),
        "holdout_passed_selection_gates": choose_model(metrics["naive"], metrics["ml"]) == "ml",
        "weekly_cost": weekly.rename_axis("week").reset_index().to_dict(orient="records"),
        "sensitivity": sensitivity,
        "slices": _slices(outcomes, decision, fit),
        "plan": _next_plan(future, policies[selected], calibration, decision, economics),
    }


def run_study(
    sales: Sales,
    *,
    source: str,
    revision: str,
    through: pd.Timestamp | None = None,
    economics: Economics | None = None,
) -> dict:
    economics = economics or Economics()
    windows = study_windows(sales.daily, through)
    panel = make_panel(sales.daily, windows)
    stock, labor = make_examples(panel)
    recent = panel.sum(axis=1).resample("W-MON", label="left", closed="left").sum()
    issue = windows.holdout.end
    return {
        "schema_version": 1,
        "source": source,
        "revision": revision,
        "engine": {"scikit_learn": sklearn.__version__, "pandas": pd.__version__},
        "data_sha256": sales.sha256,
        "issue": issue.date().isoformat(),
        "history_through": (issue - timedelta(days=1)).date().isoformat(),
        "assortment_size": len(panel.columns),
        "windows": {
            name: getattr(windows, name).describe()
            for name in ("fit", "calibration", "selection", "holdout")
        },
        "economics": asdict(economics),
        "promotion": {
            "min_cost_improvement": MIN_IMPROVEMENT,
            "max_service_drop": MAX_SERVICE_DROP,
        },
        "recent_weekly_units": {
            date.date().isoformat(): int(units) for date, units in (recent.tail(12).items())
        },
        "inventory": _decision_report(score(stock, windows.fit), windows, "inventory", economics),
        "staffing": _decision_report(score(labor, windows.fit), windows, "staffing", economics),
    }
