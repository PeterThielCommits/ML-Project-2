"""Direct weekly SKU and daily warehouse forecasts from one Monday issue clock."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

from .data import Window

MODELS = ("naive", "ml")


def _calendar(dates: pd.Series) -> dict[str, np.ndarray]:
    angle = dates.dt.dayofyear.to_numpy() * 2 * np.pi / 365.25
    return {"year_sin": np.sin(angle), "year_cos": np.cos(angle)}


def _holiday(dates: pd.Series) -> pd.Series:
    month_day = dates.dt.strftime("%m-%d")
    return month_day.isin(["01-01", "12-25", "12-26"]).astype(int)


def _history(wide: pd.DataFrame) -> dict[str, pd.DataFrame]:
    previous = wide.shift(1)
    return {
        **{f"lag_{period}": wide.shift(period) for period in (1, 2, 4, 13, 52)},
        "mean_4": previous.rolling(4).mean(),
        "mean_13": previous.rolling(13).mean(),
        "std_4": previous.rolling(4).std(),
        "nonzero_13": previous.gt(0).rolling(13).mean(),
    }


def _long(wide: pd.DataFrame, history: dict[str, pd.DataFrame], entity: str) -> pd.DataFrame:
    index = pd.MultiIndex.from_product([wide.index, wide.columns], names=["issue", entity])
    fields = {"actual": wide.to_numpy().ravel()}
    fields.update({name: field.to_numpy().ravel() for name, field in history.items()})
    return pd.DataFrame(fields, index=index).reset_index()


def make_examples(panel: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return both grains, including the next issue with unavailable targets."""
    next_issue = panel.index[-1] + timedelta(days=1)
    weekly = panel.resample("W-MON", label="left", closed="left").sum()
    weekly = weekly.reindex(weekly.index.append(pd.DatetimeIndex([next_issue])))
    stock = _long(weekly, _history(weekly), "sku")
    stock["target"] = stock["issue"]
    stock = stock.assign(**_calendar(stock["target"]))
    stock["holidays"] = sum(_holiday(stock["issue"] + timedelta(days=day)) for day in range(7))
    stock["stratum"] = "all"

    warehouse = pd.DataFrame(
        panel.sum(axis=1).to_numpy().reshape(-1, 7),
        index=weekly.index[:-1],
        columns=range(7),
    ).reindex(weekly.index)
    labor = _long(warehouse, _history(warehouse), "weekday")
    labor["target"] = labor["issue"] + pd.to_timedelta(labor["weekday"], unit="D")
    labor = labor.assign(**_calendar(labor["target"]))
    labor["holiday"] = _holiday(labor["target"])
    labor["prior_week_volume"] = warehouse.sum(axis=1, min_count=7).shift(1).repeat(7).to_numpy()
    labor["stratum"] = np.where(labor["weekday"] >= 5, "weekend", "weekday")
    return stock, labor


def score(examples: pd.DataFrame, fit: Window) -> pd.DataFrame:
    """Fit only on released labels. NaN annual lags are valid early in training."""
    feature_columns = examples.columns.difference(
        ["actual", "issue", "sku", "stratum", "target"]
    ).tolist()
    fit_mask = fit.contains(examples["issue"]) & examples["mean_13"].notna()
    train = examples.loc[fit_mask]
    candidate = HistGradientBoostingRegressor(
        loss="absolute_error",
        learning_rate=0.055,
        max_iter=150,
        max_leaf_nodes=15,
        min_samples_leaf=17,
        l2_regularization=1.0,
        early_stopping=False,
        random_state=23,
    )
    # Limit OpenMP threads in portable batch jobs and small CI runners.
    with threadpool_limits(limits=2):
        candidate.fit(train[feature_columns], np.log1p(train["actual"]))
        point = np.maximum(0, np.expm1(candidate.predict(examples[feature_columns])))
    columns = ["issue", "target", "actual", "stratum"]
    columns += ["sku"] if "sku" in examples else ["weekday"]
    scored = examples[columns].assign(
        naive=examples["lag_1"],
        ml=point,
        scale=np.sqrt(1 + examples["mean_4"]),
    )
    return scored
