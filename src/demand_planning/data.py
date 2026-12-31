"""Source preparation and the point-in-time sales panel."""

from __future__ import annotations

import hashlib
import io
import shutil
from dataclasses import dataclass
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

import numpy as np
import pandas as pd

UCI_URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
UCI_SHA256 = "572e36277c2390fbfde10664750731e0a86f55e33470d91919085f0408e67bfb"
COLUMNS = ["date", "sku", "units"]
SKU_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}"


@dataclass(frozen=True)
class Window:
    first: pd.Timestamp
    end: pd.Timestamp  # Exclusive

    def contains(self, values: pd.Series) -> pd.Series:
        return (values >= self.first) & (values < self.end)

    def describe(self) -> dict[str, str]:
        return {
            "first_monday": self.first.date().isoformat(),
            "last_sunday": (self.end - pd.Timedelta(days=1)).date().isoformat(),
        }


@dataclass(frozen=True)
class Windows:
    fit: Window
    calibration: Window
    selection: Window
    holdout: Window


@dataclass(frozen=True)
class Sales:
    daily: pd.DataFrame
    sha256: str


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare_uci(archive: Path, output: Path) -> None:
    if not archive.exists():
        archive.parent.mkdir(parents=True, exist_ok=True)
        partial = archive.with_suffix(".part")
        try:
            with urlopen(UCI_URL, timeout=120) as response, partial.open("wb") as stream:
                shutil.copyfileobj(response, stream)
            if file_digest(partial) != UCI_SHA256:
                raise ValueError("UCI archive digest differs from the pinned release")
            partial.replace(archive)
        finally:
            partial.unlink(missing_ok=True)
    if file_digest(archive) != UCI_SHA256:
        raise ValueError("UCI archive digest differs from the pinned release")

    with ZipFile(archive) as zipped, zipped.open("online_retail_II.xlsx") as workbook:
        sheets = pd.read_excel(
            io.BytesIO(workbook.read()),
            sheet_name=None,
            usecols=["Invoice", "StockCode", "Quantity", "InvoiceDate", "Country"],
            dtype={"Invoice": "string", "StockCode": "string"},
            engine="calamine",
        )

    pieces = []
    for sheet in sheets.values():
        sku = sheet["StockCode"].str.strip().str.upper()
        merchandise = sku.str.fullmatch(r"[0-9]{5}[A-Z]{0,3}", na=False)
        use = (
            (sheet["Country"] == "United Kingdom")
            & sheet["Invoice"].str.fullmatch(r"[0-9]+", na=False)
            & (sheet["Quantity"] > 0)
            & merchandise
            & sheet["InvoiceDate"].notna()
        )
        pieces.append(
            pd.DataFrame(
                {
                    "date": sheet.loc[use, "InvoiceDate"].dt.normalize(),
                    "sku": sku.loc[use],
                    "units": sheet.loc[use, "Quantity"].astype("int64"),
                }
            )
        )
    daily = (
        pd.concat(pieces, ignore_index=True).groupby(["date", "sku"], as_index=False)["units"].sum()
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    daily.to_csv(output, index=False, date_format="%Y-%m-%d")


def demo_sales(output: Path, seed: int = 23) -> None:
    rng = np.random.default_rng(seed)
    days = np.arange(104 * 7)
    dates = pd.date_range("2023-01-02", periods=len(days), freq="D")
    weekday = np.array([1.25, 1.12, 1.0, 1.08, 0.92, 0.30, 0.45])
    season = 1 + 0.22 * np.cos((days + 36) * 2 * np.pi / 365.25)
    trend = 1 + days / (len(days) * 3)
    rates = rng.uniform(5, 45, size=24)
    units = rng.poisson((weekday[days % 7] * season * trend)[:, None] * rates)
    units[(days % 81 == 47), :6] += rng.integers(15, 55, size=(sum(days % 81 == 47), 6))
    wide = pd.DataFrame(units, index=dates, columns=[f"SKU-{i:02}" for i in range(len(rates))])
    daily = wide.rename_axis(index="date", columns="sku").stack().rename("units").reset_index()
    output.parent.mkdir(parents=True, exist_ok=True)
    daily.to_csv(output, index=False, date_format="%Y-%m-%d")


def read_sales(path: Path) -> Sales:
    content = path.read_bytes()
    daily = pd.read_csv(io.BytesIO(content), dtype={"date": "string", "sku": "string"})
    if daily.columns.tolist() != COLUMNS or daily.empty:
        raise ValueError("sales CSV must have date,sku,units in order and at least one row")
    if not daily["date"].str.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", na=False).all():
        raise ValueError("sale dates must use YYYY-MM-DD")
    daily["date"] = pd.to_datetime(daily["date"], format="%Y-%m-%d")
    if not daily["sku"].str.fullmatch(SKU_PATTERN, na=False).all():
        raise ValueError("SKU must be 1–64 letters, numbers, dots, underscores or hyphens")
    units = pd.to_numeric(daily["units"], errors="coerce")
    if not (units.between(0, 100_000_000) & (units % 1 == 0)).all():
        raise ValueError("units must be integers between 0 and 100 million")
    if daily.duplicated(["date", "sku"]).any():
        raise ValueError("each date, sku combination must occur only once")
    daily["units"] = units.astype("int64")
    return Sales(daily, hashlib.sha256(content).hexdigest())


def study_windows(daily: pd.DataFrame, through: pd.Timestamp | None = None) -> Windows:
    first_observed, last_observed = daily["date"].min(), daily["date"].max()
    if through is None:
        through = last_observed
    if through < last_observed:
        raise ValueError("observed-through date precedes the last sales row")
    first = first_observed + pd.Timedelta(days=(-first_observed.weekday()) % 7)
    end = through + pd.Timedelta(days=1 - (through.weekday() + 1) % 7)
    # For dates before Sunday, the last complete week ended on the previous Sunday.
    if through.weekday() != 6:
        end = through - pd.Timedelta(days=through.weekday())
    holdout = end - pd.Timedelta(weeks=16)
    selection = holdout - pd.Timedelta(weeks=12)
    calibration = selection - pd.Timedelta(weeks=12)
    if calibration - first < pd.Timedelta(weeks=32):
        raise ValueError("at least 72 complete Monday–Sunday weeks are required")
    return Windows(
        Window(first, calibration),
        Window(calibration, selection),
        Window(selection, holdout),
        Window(holdout, end),
    )


def make_panel(daily: pd.DataFrame, windows: Windows, size: int = 80) -> pd.DataFrame:
    assortment_end = windows.fit.first + pd.Timedelta(weeks=26)
    eligible = daily.loc[(daily["date"] >= windows.fit.first) & (daily["date"] < assortment_end)]
    ranking = eligible.groupby("sku", as_index=False)["units"].sum()
    ranking = ranking.loc[ranking["units"] > 0].sort_values(
        ["units", "sku"], ascending=[False, True]
    )
    skus = ranking["sku"].head(size).tolist()
    if not skus:
        raise ValueError("no positive sales in the assortment selection window")
    scoped = daily.loc[
        daily["sku"].isin(skus)
        & (daily["date"] >= windows.fit.first)
        & (daily["date"] < windows.holdout.end)
    ]
    dates = pd.date_range(windows.fit.first, windows.holdout.end, inclusive="left")
    return (
        scoped.pivot(index="date", columns="sku", values="units")
        .reindex(index=dates, columns=sorted(skus))
        .fillna(0)
        .astype("int64")
    )
