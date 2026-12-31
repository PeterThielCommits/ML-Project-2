"""Content-addressed snapshots with an atomic active pointer."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, ConfigDict, Field

RUN_ID = re.compile(r"[0-9a-f]{64}")


class PlanRow(BaseModel):
    model_config = ConfigDict(extra="allow", allow_inf_nan=False)

    date: str
    forecast: float = Field(ge=0)
    naive_forecast: float = Field(ge=0)
    lower: float = Field(ge=0)
    upper: float = Field(ge=0)
    target_units: int = Field(ge=0)


class InventoryRow(PlanRow):
    sku: str


class StaffingRow(PlanRow):
    regular_shifts: int = Field(ge=0)
    regular_capacity: int = Field(ge=0)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="allow")

    selected_model: str = Field(pattern=r"^(naive|ml)$")
    holdout: dict
    accuracy: dict
    sensitivity: list[dict]
    weekly_cost: list[dict]


class Inventory(Evidence):
    plan: list[InventoryRow] = Field(min_length=1)


class Staffing(Evidence):
    plan: list[StaffingRow] = Field(min_length=7, max_length=7)


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_version: int = Field(ge=1, le=1)
    source: str = Field(min_length=1)
    revision: str = Field(min_length=1)
    issue: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    history_through: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    data_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    inventory: Inventory
    staffing: Staffing


def _encode(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".pending-", delete=False) as temporary:
            staging = Path(temporary.name)
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())
        staging.chmod(0o644)
        staging.replace(path)
    finally:
        if staging is not None:
            staging.unlink(missing_ok=True)


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root

    def publish(self, snapshot: dict) -> str:
        Snapshot.model_validate(snapshot)
        content = _encode(snapshot)
        run_id = hashlib.sha256(content).hexdigest()
        _atomic_write(self.root / "runs" / f"{run_id}.json", content)
        return run_id

    def read(self, run_id: str) -> dict:
        if not RUN_ID.fullmatch(run_id):
            raise ValueError("invalid snapshot identifier")
        content = (self.root / "runs" / f"{run_id}.json").read_bytes()
        if hashlib.sha256(content).hexdigest() != run_id:
            raise ValueError("snapshot digest verification failed")
        snapshot = json.loads(content)
        Snapshot.model_validate(snapshot)
        return snapshot

    def activate(self, run_id: str) -> None:
        self.read(run_id)
        _atomic_write(self.root / "CURRENT", f"{run_id}\n".encode())

    def active(self) -> tuple[str, dict]:
        run_id = (self.root / "CURRENT").read_text(encoding="ascii").strip()
        return run_id, self.read(run_id)
