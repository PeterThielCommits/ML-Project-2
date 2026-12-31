import pandas as pd
import pytest

from demand_planning.policy import Economics, Policy, calibrate, choose_model, replay, summarize


def test_inventory_carries_stock_and_charges_lost_sales():
    dates = pd.date_range("2025-01-06", periods=3, freq="W-MON")
    observations = pd.DataFrame(
        {"issue": dates, "target": dates, "sku": "A", "actual": [4, 2, 9], "naive": [12, 3, 4]}
    )
    evidence = replay(observations, Policy("naive", None, {}), "inventory", Economics())
    assert evidence["resource"].tolist() == [12, 0, 0]
    assert evidence["ending_units"].tolist() == [8, 6, 0]
    assert evidence["short_units"].tolist() == [0, 0, 3]
    result = summarize(evidence)
    assert result["cost"] == pytest.approx(18.3)
    assert result["service"] == pytest.approx(12 / 15)


def test_staffing_rounds_up_whole_shifts_and_charges_flex():
    dates = pd.date_range("2025-01-06", periods=3, freq="D")
    observations = pd.DataFrame(
        {
            "issue": dates[0],
            "target": dates,
            "weekday": range(3),
            "actual": [159, 330, 6],
            "naive": [160, 160.01, 0],
        }
    )
    evidence = replay(observations, Policy("naive", None, {}), "staffing", Economics())
    assert evidence["resource"].tolist() == [1, 2, 0]
    assert evidence["short_units"].tolist() == [0, 10, 6]
    assert summarize(evidence)["cost"] == 396


def test_residuals_calibrate_by_stratum():
    rows = pd.DataFrame(
        {
            "actual": [17, 21, 0, 0],
            "naive": [9, 12, 2, 3],
            "scale": [2, 3, 1, 1],
            "stratum": ["weekday", "weekday", "weekend", "weekend"],
        }
    )
    policy = calibrate(rows, "naive", 0.75)
    assert policy.corrections == {"weekday": 4.0, "weekend": -2.0}
    assert policy.target(rows).tolist() == [17, 24, 0, 1]
    with pytest.raises(ValueError, match="stratum"):
        policy.target(rows.assign(stratum="unknown"))


@pytest.mark.parametrize(
    ("cost", "service", "model"),
    [
        (95, 0.895, "ml"),
        (99, 0.96, "naive"),
        (80, 0.87, "naive"),
        (98, 0.89, "ml"),
    ],
)
def test_promotion_guardrails(cost, service, model):
    assert choose_model({"cost": 100, "service": 0.9}, {"cost": cost, "service": service}) == model
