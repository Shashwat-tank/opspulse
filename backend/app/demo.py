"""Demo mode: a self-running fleet for the public demo and local tries.

Replays held-out (eval split) data from the public datasets through the real
ingest pipeline: 12 servers from SMD in three services, and a pump station
whose 3 pumps cycle through SKAB test-rig runs. Time is compressed: one
minute of server data is sent every 2 seconds.

Two simulated engineers work incidents the way a team would: they
acknowledge after a few minutes and resolve once the alerts clear, as a real
issue or a false alarm according to the dataset's labels, so the feedback
loop and the response-time numbers have something to show. Incidents that
page the admin account are left for whoever is using the demo.

On an empty database the recent past is backfilled first so the dashboard is
not blank. The Docker image bakes that history at build time (bake()); on a
fresh SQLite database restore_seed() copies it in and shifts its timestamps
to the present, so a small shared CPU does no backfill at startup.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import random
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from sqlalchemy import DateTime, select

from . import engine
from .auth import hash_password
from .config import settings
from .db import Base, SessionLocal
from .db import engine as db_engine
from .ml.datasets import SKAB_BASELINE, SKAB_LABELS, SKAB_METRICS, SMD_METRICS, load_skab, load_smd
from .models import Asset, Incident, OnCallShift, Service, User, utcnow
from .settings_store import default_params

log = logging.getLogger("opspulse.demo")

TICK_SECONDS = float(os.getenv("OPSPULSE_DEMO_TICK_SECONDS", "2"))  # one data minute per tick
READY = threading.Event()  # set once the backfill is done
BACKFILL = timedelta(minutes=int(os.getenv("OPSPULSE_DEMO_BACKFILL_MINUTES", "20")))

SEED_DB = Path(os.getenv("OPSPULSE_DEMO_SEED", Path(__file__).resolve().parents[1] / "demo_seed.db"))
SEED_STATE = SEED_DB.with_suffix(".json")
_restored: list | None = None  # feed state from a restored seed

USERS = [("admin", "Admin (you)", "admin", "admin-demo-pass"),
         ("priya", "Priya Natarajan", "engineer", "engineer-demo-pass"),
         ("marcus", "Marcus Bell", "engineer", "engineer-demo-pass")]

SERVICES = {
    "Checkout API": ("Payment and order servers", ["machine-2-1", "machine-2-2", "machine-2-3", "machine-2-5"]),
    "Search cluster": ("Query and indexing nodes", ["machine-2-9", "machine-3-6", "machine-3-10", "machine-3-1"]),
    "Data platform": ("Batch and streaming workers", ["machine-2-6", "machine-3-4", "machine-3-3", "machine-3-7"]),
}
SERVER_NAMES = {"Checkout API": "checkout", "Search cluster": "search", "Data platform": "data"}
PUMP_SERVICE = ("Pump station 3", "Water circulation pumps (test rig data)")
PUMP_RUNS = ["valve2/0", "other/1", "valve2/1", "other/4", "valve2/2", "other/9", "valve2/3", "other/11"]


@dataclass
class Feed:
    asset: str
    kind: str
    rows: np.ndarray
    labels: np.ndarray
    pos: int = 0
    run_idx: int = 0
    history: list = field(default_factory=list)  # (ts, label) for judging incidents


def create_users(db) -> None:
    for username, name, role, pw in USERS:
        if db.scalar(select(User).where(User.username == username)) is None:
            db.add(User(username=username, display_name=name, role=role, password_hash=hash_password(pw)))
    db.commit()


def _rota(db, start: datetime, days: int = 8) -> None:
    """8-hour shifts. Primary rotates priya, marcus, admin; secondary is
    the next person in line."""
    people = [db.scalar(select(User).where(User.username == u)) for u in ("priya", "marcus", "admin")]
    t = start.replace(minute=0, second=0, microsecond=0)
    t -= timedelta(hours=t.hour % 8)
    for i in range(days * 3):
        s, e = t + timedelta(hours=8 * i), t + timedelta(hours=8 * (i + 1))
        db.add(OnCallShift(user_id=people[i % 3].id, role="primary", starts_at=s, ends_at=e))
        db.add(OnCallShift(user_id=people[(i + 1) % 3].id, role="secondary", starts_at=s, ends_at=e))
    db.commit()


def seed(db, lead: int = 600) -> list[Feed]:
    """lead: ticks of backfill; feeds start so that labelled anomalies fall inside it."""
    feeds = []
    for sname, (desc, machines) in SERVICES.items():
        svc = Service(name=sname, description=desc)
        db.add(svc)
        db.flush()
        for i, m in enumerate(machines, 1):
            s = load_smd(settings.data_dir, m)
            a = Asset(name=f"{SERVER_NAMES[sname]}-{i:02d}", kind="server", service_id=svc.id, metrics=SMD_METRICS,
                      metric_labels={}, source=f"SMD {m} (test half)")
            db.add(a)
            db.flush()
            engine.calibrate(db, a, s.baseline, default_params("server"))
            del s.baseline
            # Start a little before the first labelled anomaly so the demo has activity early.
            first = int(np.argmax(s.labels)) if s.labels.any() else 0
            start = max(0, first - int(lead * (0.15 + 0.2 * (i - 1))))
            feeds.append(Feed(a.name, "server", s.stream.astype(np.float32), s.labels, pos=start))
    svc = Service(name=PUMP_SERVICE[0], description=PUMP_SERVICE[1])
    db.add(svc)
    db.flush()
    for i in range(3):
        a = Asset(name=f"P-30{i + 1}", kind="pump", service_id=svc.id, metrics=SKAB_METRICS,
                  metric_labels=SKAB_LABELS, source="SKAB test rig")
        db.add(a)
        db.flush()
        feeds.append(Feed(a.name, "pump", np.zeros((0, 8)), np.zeros(0, bool), run_idx=i * 2))
    db.commit()
    return feeds


def feeds_from_db(db) -> list[Feed]:
    """After a restart, rebuild feeds for existing demo assets (fresh positions)."""
    feeds = []
    for sname, (_, machines) in SERVICES.items():
        for i, m in enumerate(machines, 1):
            s = load_smd(settings.data_dir, m)
            feeds.append(Feed(f"{SERVER_NAMES[sname]}-{i:02d}", "server", s.stream.astype(np.float32), s.labels,
                              pos=random.randrange(0, len(s.stream) // 2)))
    for i in range(3):
        feeds.append(Feed(f"P-30{i + 1}", "pump", np.zeros((0, 8)), np.zeros(0, bool), run_idx=i * 2))
    return feeds


def _next_pump_run(db, feed: Feed) -> None:
    run = PUMP_RUNS[feed.run_idx % len(PUMP_RUNS)]
    feed.run_idx += 1
    s = load_skab(settings.data_dir, run)
    asset = db.scalar(select(Asset).where(Asset.name == feed.asset))
    asset.source = f"SKAB {run}"
    # SKAB protocol: the run's first 400 s are the baseline ("commissioning").
    engine.calibrate(db, asset, s.baseline, default_params("pump"))
    feed.rows, feed.labels, feed.pos = s.stream, s.labels, 0


def tick(db, feeds: list[Feed], now: datetime) -> None:
    batch = []
    for f in feeds:
        steps = 1 if f.kind == "server" else 2  # pumps sample every second
        for k in range(steps):
            if f.pos >= len(f.rows):
                if f.kind == "pump":
                    _next_pump_run(db, f)
                else:
                    f.pos = 0
            ts = now - timedelta(seconds=(steps - 1 - k)) if f.kind == "pump" else now
            batch.append({"asset": f.asset, "ts": ts, "values": dict(zip(SKAB_METRICS if f.kind == "pump" else SMD_METRICS,
                                                                          f.rows[f.pos].tolist()))})
            f.history.append((ts, bool(f.labels[f.pos])))
            f.pos += 1
        if len(f.history) > 6000:
            del f.history[:1000]
    engine.ingest(db, batch)


# -- simulated engineers -----------------------------------------------
def _was_real(feeds_by_asset: dict[str, Feed], inc: Incident, tol: timedelta) -> bool:
    for a in inc.alerts:
        f = feeds_by_asset.get(a.asset.name)
        if not f:
            continue
        end = (a.ended_at or a.started_at) + tol
        if any(lbl and a.started_at - tol <= ts <= end for ts, lbl in f.history):
            return True
    return False


def work_incidents(db, feeds: list[Feed], now: datetime) -> None:
    by_asset = {f.asset: f for f in feeds}
    bots = {u.id: u for u in db.scalars(select(User).where(User.username.in_(["priya", "marcus"])))}
    for inc in db.scalars(select(Incident).where(Incident.status != "resolved")):
        rng = random.Random(inc.id)
        ack_after = timedelta(minutes=rng.uniform(1, 6))
        fix_after = timedelta(minutes=rng.uniform(2, 10))
        if inc.assignee_id not in bots:
            continue  # left for the person using the demo (escalates if ignored)
        user = bots[inc.assignee_id]
        try:
            if inc.status == "open" and now - inc.opened_at >= ack_after:
                engine.acknowledge(db, inc, user, at=inc.opened_at + ack_after)
            if inc.status == "acknowledged" and inc.alerts and not any(a.is_open for a in inc.alerts):
                cleared = max(a.ended_at for a in inc.alerts)
                if now - cleared >= fix_after:
                    tol = timedelta(minutes=5) if inc.alerts[0].asset.kind == "server" else timedelta(seconds=5)
                    real = _was_real(by_asset, inc, tol)
                    top = engine.top_metrics(inc.alerts[0].asset, inc.alerts[0], 1)[0]["label"]
                    note = (f"Confirmed abnormal {top}; handled and verified recovery." if real
                            else "Checked dashboards and logs: no impact found. Marking as noise.")
                    engine.resolve(db, inc, user, "real" if real else "false_alarm", note, at=cleared + fix_after)
        except engine.Conflict:
            db.rollback()


# -- runner ------------------------------------------------------------
def _loop(feeds: list[Feed]) -> None:
    while True:
        started = time.monotonic()
        try:
            with SessionLocal() as db:
                now = utcnow()
                tick(db, feeds, now)
                work_incidents(db, feeds, now)
        except Exception:
            log.exception("demo tick failed")
        time.sleep(max(0.0, TICK_SECONDS - (time.monotonic() - started)))


def _setup_and_run() -> None:
    try:
        _setup_and_run_inner()
    except Exception:
        log.exception("Demo setup failed")


def _backfill(db, now: datetime, span: timedelta) -> list[Feed]:
    create_users(db)
    _rota(db, now - span - timedelta(hours=8))
    n = int(span.total_seconds() / TICK_SECONDS)
    feeds = seed(db, n)
    log.info("Demo: backfilling %d ticks", n)
    t0 = time.monotonic()
    for k in range(n):
        ts = now - span + timedelta(seconds=k * TICK_SECONDS)
        tick(db, feeds, ts)
        if k % 15 == 0:
            work_incidents(db, feeds, ts)
            engine.escalate_overdue(db, ts)
        if k % 300 == 299:
            engine.prune(db)
    log.info("Demo: backfill done in %.0fs", time.monotonic() - t0)
    return feeds


def bake(span: timedelta) -> None:
    """Build time: write the backfilled demo database and the feed state."""
    Base.metadata.create_all(db_engine)
    with SessionLocal() as db:
        now = utcnow()
        feeds = _backfill(db, now, span)
    state = {"baked_at": now.isoformat(), "feeds": [
        {"asset": f.asset, "kind": f.kind, "pos": f.pos, "run_idx": f.run_idx,
         "true_ts": [ts.isoformat() for ts, lbl in f.history if lbl]} for f in feeds]}
    SEED_STATE.write_text(json.dumps(state))


def restore_seed() -> bool:
    """Startup, before the first connection: copy the baked database into an
    empty SQLite location and move its timestamps to the present."""
    global _restored
    url = settings.database_url
    if not url.startswith("sqlite:///") or not SEED_DB.exists() or not SEED_STATE.exists():
        return False
    target = Path(url.removeprefix("sqlite:///"))
    if target.exists() and target.stat().st_size > 0:
        return False
    state = json.loads(SEED_STATE.read_text())
    shift = utcnow() - datetime.fromisoformat(state["baked_at"])
    tmp = target.with_suffix(".restoring")
    shutil.copyfile(SEED_DB, tmp)
    con = sqlite3.connect(tmp)

    def move(v):
        return None if v is None else (datetime.fromisoformat(v) + shift).strftime("%Y-%m-%d %H:%M:%S.%f")
    con.create_function("move_ts", 1, move, deterministic=True)
    for table in Base.metadata.sorted_tables:
        cols = [c.name for c in table.columns if isinstance(c.type, DateTime)]
        if cols:
            con.execute(f"UPDATE {table.name} SET " + ", ".join(f"{c} = move_ts({c})" for c in cols))
    con.commit()
    con.close()
    tmp.replace(target)
    db_engine.dispose()
    for f in state["feeds"]:
        f["true_ts"] = [datetime.fromisoformat(t) + shift for t in f["true_ts"]]
    _restored = state["feeds"]
    log.info("Demo: restored baked history (shifted by %s)", shift)
    return True


def _feeds_from_state(db, saved: list[dict]) -> list[Feed]:
    machines = {f"{SERVER_NAMES[s]}-{i:02d}": m for s, (_, ms) in SERVICES.items() for i, m in enumerate(ms, 1)}
    feeds = []
    for f in saved:
        feed = Feed(f["asset"], f["kind"], np.zeros((0, 8)), np.zeros(0, bool), pos=f["pos"], run_idx=f["run_idx"])
        if f["kind"] == "server":
            s = load_smd(settings.data_dir, machines[f["asset"]])
            feed.rows, feed.labels = s.stream.astype(np.float32), s.labels
        elif f["run_idx"] > 0:
            s = load_skab(settings.data_dir, PUMP_RUNS[(f["run_idx"] - 1) % len(PUMP_RUNS)])
            feed.rows, feed.labels = s.stream, s.labels
        feed.history = [(t, True) for t in f["true_ts"]]
        feeds.append(feed)
    return feeds


def _setup_and_run_inner() -> None:
    with SessionLocal() as db:
        if _restored is not None:
            feeds = _feeds_from_state(db, _restored)
        elif db.scalar(select(Service)) is None:
            feeds = _backfill(db, utcnow(), BACKFILL)
        else:
            create_users(db)
            feeds = feeds_from_db(db)
    READY.set()
    _loop(feeds)


def start() -> None:
    """Runs in a background thread so the web server answers (and passes
    health checks) right away, even on a slow shared CPU."""
    if not (settings.data_dir / "smd").exists() or not (settings.data_dir / "skab").exists():
        log.warning("Demo mode needs the datasets: python -m scripts.download_data")
        return
    threading.Thread(target=_setup_and_run, daemon=True, name="demo").start()
