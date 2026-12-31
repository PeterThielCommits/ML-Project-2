import json
from copy import deepcopy
from datetime import timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from demand_planning.api import create_app
from demand_planning.artifacts import Store
from demand_planning.data import Sales
from demand_planning.monitor import check


def test_snapshot_replay_idempotence_and_rollback(tmp_path, experiment):
    store = Store(tmp_path)
    first = store.publish(experiment)
    assert store.publish(experiment) == first
    store.activate(first)
    alternative = deepcopy(experiment)
    alternative["revision"] = "second"
    second = store.publish(alternative)
    assert second != first
    assert store.active()[0] == first
    store.activate(second)
    assert store.active()[0] == second
    store.activate(first)
    assert store.active() == (first, experiment)
    with pytest.raises(ValueError, match="invalid snapshot"):
        store.activate("../outside")
    assert store.active()[0] == first


def test_api_health_and_integrity_failure(tmp_path, experiment):
    client = TestClient(create_app(tmp_path))
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").status_code == 503
    assert client.get("/api/v1/snapshot").status_code == 503
    assert client.get("/").status_code == 200
    assert client.get("/assets/dashboard.js").status_code == 200

    store = Store(tmp_path)
    run_id = store.publish(experiment)
    store.activate(run_id)
    assert client.get("/readyz").json()["run_id"] == run_id
    response = client.get("/api/v1/snapshot")
    assert response.json()["run_id"] == run_id
    assert response.json()["schema_version"] == 1
    assert len(response.json()["staffing"]["plan"]) == 7
    assert len(response.json()["inventory"]["plan"]) == experiment["assortment_size"]
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert (
        client.get(
            "/api/v1/snapshot",
            headers={
                "If-None-Match": "W/" + response.headers["etag"],
            },
        ).status_code
        == 304
    )

    file = tmp_path / "runs" / f"{run_id}.json"
    file.write_text(json.dumps({"misconfigured": True}))
    assert client.get("/readyz").status_code == 503
    assert client.get("/api/v1/snapshot").status_code == 503
    assert client.get("/healthz").status_code == 200


def test_monitor_delayed_labels_and_out_of_range_volume(experiment):
    issue = pd.Timestamp(experiment["issue"])
    sku = experiment["inventory"]["plan"][0]["sku"]
    actuals = pd.DataFrame({"date": [issue], "sku": [sku], "units": [10_000_000]})
    sales = Sales(actuals, "test")
    pending = check(experiment, sales)
    assert pending["status"] == "awaiting_actuals"
    assert pending["expected_through"] == (issue + timedelta(days=6)).date().isoformat()
    result = check(experiment, sales, issue + timedelta(days=6))
    assert result["status"] == "alert"
    assert result["volume_ratio"] > 1.3
    assert result["inventory"]["observed"]["wape"] is not None
    assert result["staffing"]["observed"]["wape"] is not None


def test_study_preserves_operational_tradeoffs(experiment):
    for name in ("inventory", "staffing"):
        decision = experiment[name]
        assert len(decision["weekly_cost"]) == 16
        assert decision["selected_model"] in ("naive", "ml")
        assert decision["sensitivity"][2]["shortage_multiplier"] == 1
        assert decision["sensitivity"][2]["ml"] == decision["holdout"]["ml"]["cost"]
        assert (
            decision["holdout"]["naive"]["actual_units"]
            == decision["holdout"]["ml"]["actual_units"]
        )
        assert all(row["lower"] <= row["upper"] for row in decision["plan"])
