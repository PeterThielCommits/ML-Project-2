from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from demand_planning.data import make_panel, read_sales, study_windows
from demand_planning.forecast import make_examples, score
from demand_planning.study import accuracy, cost_delta_interval


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ("", "at least one row"),
        ("2024-01-01,A,-1\n", "units must be integers"),
        ("2024-01-01,A,2.5\n", "units must be integers"),
        ("2024-01-01,A,inf\n", "units must be integers"),
        ("2024-01-01,A,2\n2024-01-01,A,3\n", "occur only once"),
        ("2024-01-01,=A1,1\n", "SKU must"),
        ("2024-1-1,A,1\n", "YYYY-MM-DD"),
    ],
)
def test_sales_contract(tmp_path, rows, message):
    path = tmp_path / "sales.csv"
    path.write_text("date,sku,units\n" + rows)
    with pytest.raises(ValueError, match=message):
        read_sales(path)


def test_windows_assortment_and_next_issue(demo_input):
    daily = read_sales(demo_input).daily
    windows = study_windows(daily)
    assert windows.fit.end == windows.calibration.first
    assert windows.calibration.end == windows.selection.first
    assert windows.selection.end == windows.holdout.first
    assert (windows.holdout.end - windows.holdout.first).days == 112
    assert windows.holdout.end.weekday() == 0
    assert study_windows(daily, windows.holdout.end) == windows
    assert study_windows(daily, windows.holdout.end + timedelta(days=6)).holdout.end == (
        windows.holdout.end + timedelta(days=7)
    )

    after_fit = daily.copy()
    after_fit.loc[len(after_fit)] = [windows.holdout.first, "UNSEEN", 10_000_000]
    panel = make_panel(after_fit, windows)
    assert "UNSEEN" not in panel
    assert panel.shape == (728, 24)
    stock, labor = make_examples(panel)
    next_stock = stock.loc[stock["issue"].eq(windows.holdout.end)]
    next_labor = labor.loc[labor["issue"].eq(windows.holdout.end)]
    assert next_stock["actual"].isna().all()
    assert next_labor["actual"].isna().all()
    assert list(next_labor["weekday"]) == list(range(7))


def test_features_and_candidate_scores_are_point_in_time(demo_input):
    daily = read_sales(demo_input).daily
    windows = study_windows(daily)
    panel = make_panel(daily, windows)
    mutated = panel.copy()
    issue = windows.holdout.first
    mutated.loc[issue:] += 100_000
    for original, changed in zip(make_examples(panel), make_examples(mutated), strict=True):
        at_issue = original["issue"].eq(issue)
        assert not original.loc[at_issue, "actual"].equals(changed.loc[at_issue, "actual"])
        pd.testing.assert_frame_equal(
            original.loc[at_issue].drop(columns="actual"),
            changed.loc[at_issue].drop(columns="actual"),
        )
        original_scores = score(original, windows.fit)
        changed_scores = score(changed, windows.fit)
        np.testing.assert_allclose(
            original_scores.loc[at_issue, ["naive", "ml"]],
            changed_scores.loc[at_issue, ["naive", "ml"]],
        )


def test_naive_repeats_last_week(demo_input):
    daily = read_sales(demo_input).daily
    windows = study_windows(daily)
    panel = make_panel(daily, windows)
    stock, labor = make_examples(panel)
    prior = panel.tail(7)
    issue = windows.holdout.end
    next_stock = stock.loc[stock["issue"].eq(issue)].set_index("sku")
    np.testing.assert_array_equal(next_stock["lag_1"], prior.sum())
    next_labor = labor.loc[labor["issue"].eq(issue)]
    np.testing.assert_array_equal(next_labor["lag_1"], prior.sum(axis=1))


def test_accuracy_and_paired_uncertainty():
    assert accuracy(pd.Series([10, 20]), pd.Series([20, 10])) == {
        "wape": 20 / 30,
        "bias": 0.0,
        "mae": 10.0,
    }
    assert accuracy(pd.Series([0]), pd.Series([3]))["wape"] is None
    baseline = np.arange(1, 17)
    assert cost_delta_interval(baseline, baseline * 0.8) == [20.0, 20.0]
    assert cost_delta_interval(np.zeros(16), baseline) is None
