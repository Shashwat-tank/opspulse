import os
import tempfile
from pathlib import Path

import numpy as np
import pytest

_tmp = tempfile.mkdtemp()
os.environ.setdefault("OPSPULSE_DATABASE_URL", f"sqlite:///{_tmp}/test.db")
os.environ["OPSPULSE_INGEST_KEY"] = "test-key"
os.environ["OPSPULSE_ESCALATION_SECONDS"] = "300"
os.environ["OPSPULSE_DEMO"] = "0"

from fastapi.testclient import TestClient  # noqa: E402

from app import engine  # noqa: E402
from app.auth import hash_password  # noqa: E402
from app.db import Base, SessionLocal, engine as db_engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
HAS_DATA = (DATA_DIR / "smd" / "train").exists() and (DATA_DIR / "skab").exists()
METRICS = ["latency", "throughput", "cpu", "noise"]


def synthetic(n: int, seed: int = 0, anomaly: slice | None = None) -> np.ndarray:
    """Four correlated metrics in 0..1 range. In the anomaly window,
    throughput drifts away from latency while each stays in range."""
    rng = np.random.default_rng(seed)
    t = np.arange(n)
    s = 0.5 + 0.2 * np.sin(t / 30)
    X = np.column_stack([s, 0.8 * s + 0.05, 1 - s, 0.5 + 0.01 * rng.standard_normal(n)])
    X += 0.01 * rng.standard_normal(X.shape)
    if anomaly is not None:
        X[anomaly, 1] += 0.3
    return X


@pytest.fixture()
def client():
    Base.metadata.drop_all(db_engine)
    Base.metadata.create_all(db_engine)
    engine.reset_state()
    with SessionLocal() as db:
        for username, role in (("admin", "admin"), ("eng", "engineer"), ("eng2", "engineer")):
            db.add(User(username=username, display_name=username.title(), role=role, password_hash=hash_password("pw")))
        db.commit()
    with TestClient(app) as c:
        yield c


def login(client, username="admin"):
    r = client.post("/api/auth/login", json={"username": username, "password": "pw"})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


KEY = {"X-Api-Key": "test-key"}
