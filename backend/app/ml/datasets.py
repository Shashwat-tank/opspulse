"""Public labelled datasets used to train, tune and evaluate detectors.

SMD, Server Machine Dataset (Su et al., KDD 2019, MIT licence): 38 metrics per
minute from 28 servers at a large internet company, about 5 weeks each. The
first half of each server's data is normal operation; the second half has
labelled anomalies, and for each anomaly the metrics that were involved
("interpretation labels"). Metric names were anonymised by the authors.

SKAB, Skoltech Anomaly Benchmark (Katser & Kozitsin, 2020, GPL-3.0): a water
circulation test rig with a pump, valves and 8 sensors sampled each second.
Each run starts with normal operation and then a fault is introduced (valve
closures, pump cavitation, rotor imbalance, fluid leaks...). Following the
benchmark's own protocol, the first 400 seconds of each run are the normal
baseline.

Neither dataset is stored in this repository; scripts/download_data.sh
fetches both.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

SMD_METRICS = [f"m{i:02d}" for i in range(1, 39)]
SKAB_METRICS = ["Accelerometer1RMS", "Accelerometer2RMS", "Current", "Pressure",
                "Temperature", "Thermocouple", "Voltage", "Volume Flow RateRMS"]
SKAB_LABELS = {
    "Accelerometer1RMS": "Vibration, sensor 1 (g)",
    "Accelerometer2RMS": "Vibration, sensor 2 (g)",
    "Current": "Motor current (A)",
    "Pressure": "Outlet pressure (bar)",
    "Temperature": "Motor temperature (°C)",
    "Thermocouple": "Fluid temperature (°C)",
    "Voltage": "Motor voltage (V)",
    "Volume Flow RateRMS": "Flow rate (L/min)",
}
SKAB_BASELINE = 400


@dataclass
class Series:
    name: str
    kind: str                     # "server" or "pump"
    metrics: list[str]
    baseline: np.ndarray          # normal operation, for fitting
    stream: np.ndarray            # data to score
    labels: np.ndarray            # bool per stream row
    causes: list[tuple[int, int, set[int]]] = field(default_factory=list)  # (start, end, metric idx)
    std_floor: float = 0.05
    timestamps: list[str] | None = None


def smd_machines(data_dir: Path) -> list[str]:
    return sorted(p.stem for p in (data_dir / "smd" / "train").glob("machine-*.txt"))


def load_smd(data_dir: Path, machine: str) -> Series:
    root = data_dir / "smd"
    train = np.loadtxt(root / "train" / f"{machine}.txt", delimiter=",")
    test = np.loadtxt(root / "test" / f"{machine}.txt", delimiter=",")
    labels = np.loadtxt(root / "test_label" / f"{machine}.txt").astype(bool)
    causes = []
    interp = root / "interpretation_label" / f"{machine}.txt"
    if interp.exists():
        for line in interp.read_text().split():
            span, dims = line.split(":")
            a, b = (int(x) for x in span.split("-"))
            causes.append((a, b + 1, {int(x) - 1 for x in dims.split(",")}))
    return Series(machine, "server", SMD_METRICS, train, test, labels, causes, std_floor=0.05)


def skab_runs(data_dir: Path, groups: tuple[str, ...] = ("valve1", "valve2", "other")) -> list[str]:
    out = []
    for g in groups:
        files = sorted((data_dir / "skab" / g).glob("*.csv"), key=lambda p: int(p.stem))
        out += [f"{g}/{p.stem}" for p in files]
    return out


def load_skab(data_dir: Path, run: str) -> Series:
    df = pd.read_csv(data_dir / "skab" / f"{run}.csv", sep=";")
    X = df[SKAB_METRICS].to_numpy(float)
    y = df["anomaly"].to_numpy().astype(bool)
    return Series(
        f"skab-{run.replace('/', '-')}", "pump", SKAB_METRICS,
        X[:SKAB_BASELINE], X[SKAB_BASELINE:], y[SKAB_BASELINE:],
        std_floor=1e-6, timestamps=df["datetime"].tolist()[SKAB_BASELINE:],
    )


# Tuning uses only the dev split; the eval split is scored once at the end.
def dev_eval_split(data_dir: Path) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    dev, ev = [], []
    for m in smd_machines(data_dir):
        (dev if m.startswith("machine-1-") else ev).append(("smd", m))
    for r in skab_runs(data_dir):
        (dev if r.startswith("valve1/") else ev).append(("skab", r))
    return dev, ev


def load(data_dir: Path, source: str, name: str) -> Series:
    return load_smd(data_dir, name) if source == "smd" else load_skab(data_dir, name)
