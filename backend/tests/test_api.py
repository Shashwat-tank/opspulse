from datetime import datetime, timedelta

import pytest

from app import engine
from app.db import SessionLocal
from app.models import Asset, Incident, OnCallShift, utcnow

from .conftest import HAS_DATA, KEY, METRICS, login, synthetic


def make_asset(client, h, name="api-01", service_id=None):
    if service_id is None:
        service_id = client.post("/api/services", json={"name": "Checkout"}, headers=h).json()["id"]
    r = client.post("/api/assets", json={"name": name, "kind": "server", "service_id": service_id, "metrics": METRICS}, headers=h)
    assert r.status_code == 201, r.text
    r = client.post(f"/api/assets/{name}/baseline", json={"rows": synthetic(1200).tolist()}, headers=KEY)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"
    return service_id


def send(client, name, X, start=None):
    start = start or utcnow() - timedelta(seconds=len(X))
    readings = [{"asset": name, "ts": (start + timedelta(seconds=i)).isoformat(),
                 "values": dict(zip(METRICS, row.tolist()))} for i, row in enumerate(X)]
    r = client.post("/api/ingest", json={"readings": readings}, headers=KEY)
    assert r.status_code == 200, r.text
    return r.json()


def add_rota(primary="eng", secondary="eng2"):
    with SessionLocal() as db:
        from sqlalchemy import select
        from app.models import User
        p = db.scalar(select(User).where(User.username == primary))
        s = db.scalar(select(User).where(User.username == secondary))
        now = utcnow()
        db.add(OnCallShift(user_id=p.id, role="primary", starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=1)))
        db.add(OnCallShift(user_id=s.id, role="secondary", starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=1)))
        db.commit()


def test_auth_and_roles(client):
    assert client.get("/api/incidents").status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401
    h = login(client, "eng")
    assert client.get("/api/auth/me", headers=h).json()["role"] == "engineer"
    assert client.post("/api/services", json={"name": "X1"}, headers=h).status_code == 403


def test_ingest_requires_key_and_validates(client):
    h = login(client)
    make_asset(client, h)
    assert client.post("/api/ingest", json={"readings": []}).status_code == 401
    assert client.post("/api/ingest", json={"readings": []}, headers={"X-Api-Key": "wrong"}).status_code == 401
    r = client.post("/api/ingest", headers=KEY, json={"readings": [
        {"asset": "api-01", "values": {"latency": 0.5, "throughput": 0.4, "cpu": 0.5}},
        {"asset": "nope", "values": {}},
        {"asset": "api-01", "values": {"latency": 0.5, "throughput": 0.45, "cpu": 0.5, "noise": 0.5}},
    ]}).json()
    assert r["accepted"] == 1 and len(r["rejected"]) == 2
    assert "missing metrics: noise" in r["rejected"][0]["error"]
    bad = client.post("/api/assets/api-01/baseline", json={"rows": [[1, 2]] * 60}, headers=KEY)
    assert bad.status_code == 422


def test_normal_data_raises_no_alert(client):
    h = login(client)
    make_asset(client, h)
    send(client, "api-01", synthetic(400, seed=4))
    assert client.get("/api/incidents", headers=h).json() == []
    assert client.get("/api/assets", headers=h).json()[0]["status"] == "ok"


def test_anomaly_opens_incident_and_pages_on_call(client):
    add_rota()
    h = login(client)
    make_asset(client, h)
    send(client, "api-01", synthetic(300, seed=6, anomaly=slice(150, 300)))
    incs = client.get("/api/incidents?status=active", headers=h).json()
    assert len(incs) == 1
    inc = client.get(f"/api/incidents/{incs[0]['id']}", headers=h).json()
    assert inc["assignee"]["username"] == "eng"
    assert [e["kind"] for e in inc["events"]][:2] == ["opened", "paged"]
    assert inc["alerts"][0]["top_metrics"][0]["metric"] == "throughput"
    assert inc["alerts"][0]["is_open"]
    series = client.get(f"/api/incidents/{inc['id']}/series", headers=h).json()
    assert series[0]["asset"] == "api-01" and len(series[0]["points"]) > 10
    # Back to normal: the alert clears but the incident waits for a person.
    send(client, "api-01", synthetic(100, seed=7), start=utcnow())
    inc = client.get(f"/api/incidents/{inc['id']}", headers=h).json()
    assert not inc["alerts"][0]["is_open"] and inc["status"] == "open"


def test_alerts_in_one_service_group_into_one_incident(client):
    h = login(client)
    sid = make_asset(client, h, "api-01")
    make_asset(client, h, "api-02", service_id=sid)
    send(client, "api-01", synthetic(250, seed=1, anomaly=slice(150, 250)))
    send(client, "api-02", synthetic(250, seed=2, anomaly=slice(150, 250)))
    incs = client.get("/api/incidents", headers=h).json()
    assert len(incs) == 1
    assert incs[0]["assets"] == ["api-01", "api-02"]
    assert incs[0]["severity"] <= 2  # two assets at once is at least SEV2


def test_ack_resolve_flow_with_conflicts_and_feedback(client):
    h = login(client, "eng")
    admin = login(client)
    make_asset(client, admin)
    send(client, "api-01", synthetic(300, seed=6, anomaly=slice(150, 300)))
    inc = client.get("/api/incidents", headers=h).json()[0]
    stale = inc["version"]
    r = client.post(f"/api/incidents/{inc['id']}/acknowledge", json={"version": stale}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "acknowledged"
    # Someone acting on the old version is told to reload instead of overwriting.
    assert client.post(f"/api/incidents/{inc['id']}/assign", json={"user_id": 1, "version": stale}, headers=admin).status_code == 409
    assert client.post(f"/api/incidents/{inc['id']}/acknowledge", json={}, headers=admin).status_code == 409
    before = client.get("/api/assets", headers=h).json()[0]["threshold"]
    r = client.post(f"/api/incidents/{inc['id']}/resolve", headers=h,
                    json={"resolution": "false_alarm", "root_cause": "load test", "version": r.json()["version"]})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "resolved" and body["resolution"] == "false_alarm"
    assert any(e["kind"] == "tuned" for e in body["events"])
    after = client.get("/api/assets", headers=h).json()[0]
    assert after["threshold"] == pytest.approx(before * 1.2)
    assert client.post(f"/api/incidents/{inc['id']}/resolve", json={"resolution": "real"}, headers=h).status_code == 409
    r = client.post("/api/assets/1/reset-threshold", headers=admin)
    assert r.json()["threshold"] == r.json()["base_threshold"]


def test_unacknowledged_incident_escalates_to_secondary(client):
    add_rota()
    h = login(client)
    make_asset(client, h)
    send(client, "api-01", synthetic(300, seed=6, anomaly=slice(150, 300)))
    with SessionLocal() as db:
        assert engine.escalate_overdue(db) == 0
        assert engine.escalate_overdue(db, now=utcnow() + timedelta(minutes=6)) == 1
        inc = db.query(Incident).one()
        assert inc.escalated and inc.assignee.username == "eng2"


def test_oncall_rejects_overlapping_shifts(client):
    h = login(client)
    start = datetime(2030, 1, 1, 8)
    s = {"user_id": 2, "role": "primary", "starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=8)).isoformat()}
    assert client.post("/api/oncall/shifts", json=s, headers=h).status_code == 201
    s2 = {**s, "user_id": 3, "starts_at": (start + timedelta(hours=4)).isoformat(), "ends_at": (start + timedelta(hours=12)).isoformat()}
    assert client.post("/api/oncall/shifts", json=s2, headers=h).status_code == 409
    assert client.post("/api/oncall/shifts", json={**s2, "role": "secondary"}, headers=h).status_code == 201


def test_recalibrate_and_prune(client):
    h = login(client)
    make_asset(client, h)
    send(client, "api-01", synthetic(120, seed=8))
    r = client.post("/api/assets/1/recalibrate", json={"points": 100}, headers=h)
    assert r.status_code == 200 and r.json()["baseline_points"] == 100
    old = engine.KEEP_READINGS
    engine.KEEP_READINGS = 50
    try:
        with SessionLocal() as db:
            assert engine.prune(db) == 70
    finally:
        engine.KEEP_READINGS = old


def test_overview_metrics_and_prometheus(client):
    h = login(client)
    make_asset(client, h)
    send(client, "api-01", synthetic(300, seed=6, anomaly=slice(150, 300)))
    o = client.get("/api/stats/overview", headers=h).json()
    assert o["active_incidents"] == 1 and o["services"][0]["assets"][0]["status"] == "anomalous"
    s = client.get("/api/stats/system", headers=h).json()
    assert s["readings_accepted"] >= 300 and s["ingest_batch_ms_p50"] is not None
    text = client.get("/metrics").text
    assert "opspulse_readings_total" in text and "opspulse_open_incidents 1.0" in text


@pytest.mark.skipif(not HAS_DATA, reason="datasets not downloaded")
def test_backtest_endpoint(client, monkeypatch):
    from app.routers import backtests
    monkeypatch.setattr(backtests, "RUN_INLINE", True)
    monkeypatch.setattr(backtests, "ASSET_LIMIT", 3)
    h = login(client)
    r = client.post("/api/backtests", headers=h, json={"name": "lower threshold", "kind": "pump",
                                                        "config_a": {}, "config_b": {"multiplier": 0.5}})
    assert r.status_code == 202
    bt = client.get(f"/api/backtests/{r.json()['id']}", headers=h).json()
    assert bt["status"] == "done", bt["error"]
    cmp = bt["results"]["comparison"]
    assert bt["results"]["assets_compared"] == 3
    assert cmp["alerts_per_day"]["b"] >= cmp["alerts_per_day"]["a"]  # more sensitive, more alerts
    assert client.post("/api/backtests", headers=h, json={"name": "bad", "kind": "pump", "config_b": {"oops": 1}}).status_code == 422
