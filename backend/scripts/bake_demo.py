"""Build-time: bake the demo's backfilled history into a SQLite file.

    python -m scripts.bake_demo [--minutes 60]

The Docker image runs this so the live demo starts with an hour of history
without replaying it on the server's (small) CPU.
"""
import argparse
import os
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "demo_seed.db"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=60)
    args = ap.parse_args()
    for p in (SEED, SEED.with_suffix(".json")):
        if p.exists():
            p.unlink()
    os.environ["OPSPULSE_DATABASE_URL"] = f"sqlite:///{SEED}"
    os.environ["OPSPULSE_DEMO_SEED"] = str(SEED)
    sys.path.insert(0, str(ROOT))
    from app import demo
    demo.bake(timedelta(minutes=args.minutes))
    from app.db import engine
    with engine.connect() as c:
        c.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
    engine.dispose()
    print(f"baked {SEED} ({SEED.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
