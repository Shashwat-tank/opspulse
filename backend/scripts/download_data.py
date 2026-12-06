"""Download the two public datasets into data/ (about 470 MB in total).

  SMD  - Server Machine Dataset, Su et al. KDD 2019 (MIT licence)
         https://github.com/NetManAIOps/OmniAnomaly
  SKAB - Skoltech Anomaly Benchmark, Katser & Kozitsin 2020 (GPL-3.0)
         https://github.com/waico/SKAB

Usage: python -m scripts.download_data [--eval-only]
       (--eval-only skips the 8 dev servers, which only tuning needs)
"""
import argparse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "data"
SMD = "https://raw.githubusercontent.com/NetManAIOps/OmniAnomaly/master/ServerMachineDataset"
SKAB = "https://raw.githubusercontent.com/waico/SKAB/master/data"
SKAB_RUNS = {"valve1": range(0, 16), "valve2": range(0, 4), "other": range(1, 15)}


def fetch(job):
    url, dest = job
    if dest.exists() and dest.stat().st_size > 0:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    urllib.request.urlretrieve(url, tmp)
    tmp.rename(dest)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval-only", action="store_true")
    args = ap.parse_args()
    machines = [] if args.eval_only else [f"machine-1-{i}" for i in range(1, 9)]
    machines += [f"machine-2-{i}" for i in range(1, 10)] + [f"machine-3-{i}" for i in range(1, 12)]
    jobs = [(f"{SMD}/{d}/{m}.txt", ROOT / "smd" / d / f"{m}.txt")
            for m in machines for d in ("train", "test", "test_label", "interpretation_label")]
    jobs.append((f"{SKAB}/anomaly-free/anomaly-free.csv", ROOT / "skab" / "anomaly-free" / "anomaly-free.csv"))
    jobs += [(f"{SKAB}/{g}/{i}.csv", ROOT / "skab" / g / f"{i}.csv") for g, r in SKAB_RUNS.items() for i in r]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(fetch, jobs))
    size = sum(p.stat().st_size for p in ROOT.rglob("*") if p.is_file())
    print(f"{len(jobs)} files in {ROOT} ({size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
