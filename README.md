# OpsPulse

An anomaly detection and incident response platform for anything that reports metrics: servers, pumps, compressors, payment systems. Metric collectors stream readings in; a per-asset detector scores every reading; anomalies become alerts; related alerts are grouped into incidents that page whoever is on call. Engineers acknowledge, investigate with "likely cause" hints, and resolve. Their verdicts feed back into the detectors, and every detector change can be A/B tested on labelled history before it goes live.

![Overview](docs/screenshots/overview.png)

**Stack:** Python, FastAPI, SQLAlchemy, PostgreSQL / SQLite, scikit-learn, NumPy, pandas, React, TypeScript, Vite, Recharts, Prometheus, Docker, GitHub Actions

## What it does

- **Streaming ingestion.** Collectors `POST /api/ingest` batches of readings with an API key. Each reading is validated, scored, stored and checked for alerts in one pass (median 17 ms, p95 25 ms per batch of 18 readings in the demo, on one CPU core).
- **Per-asset anomaly detection.** Each asset gets its own model, fitted on a baseline of normal operation. The default detector learns how metrics normally move *together*, so it catches problems where every metric is individually in range but their relationship breaks.
- **Likely cause.** Every alert lists the metrics that contributed most to the anomaly, so the on-call engineer knows where to look first.
- **Incidents, not alert storms.** Alerts in the same service within 30 minutes are grouped into one incident. Severity rises automatically with the number of assets involved and how far they are from normal.
- **On-call and escalation.** A shift rota decides who is paged. If nobody acknowledges within 5 minutes, the secondary is paged. Concurrent edits are caught with optimistic locking (a stale update gets a 409, not a silent overwrite).
- **Feedback loop.** Resolving an incident as a false alarm makes the involved assets' detectors 20% less sensitive (capped at 3x the calibrated threshold). Admins can reset or recalibrate a detector from recent data, for example after maintenance.
- **Backtests (A/B tests for detectors).** Compare two detector configurations on labelled history. Each held-out asset is replayed through both, and differences in incidents caught, alert precision and alert volume come with paired bootstrap 95% confidence intervals.
- **Observability of the platform itself.** Prometheus metrics at `/metrics` (ingest latency histogram, readings accepted and rejected, alerts, incidents, per-route API latency) and an in-app Platform health page. `docker compose` includes a Prometheus server that scrapes it.

| Incident | Backtest |
|---|---|
| ![Incident](docs/screenshots/incident.png) | ![Backtest](docs/screenshots/backtest.png) |
| **Asset** | **Model report** |
| ![Asset](docs/screenshots/asset.png) | ![Model report](docs/screenshots/model.png) |

## Data

Two public, labelled datasets from different industries. Neither is stored in the repo; `python -m scripts.download_data` fetches both.

- **SMD, Server Machine Dataset** (Su et al., KDD 2019, MIT licence): 38 metrics per minute from 28 servers at a large internet company, about five weeks each. The first half of each server's data is normal operation, and the second half has labelled anomalies, including which metrics were involved. Metric names were anonymised by the authors (shown as m01 to m38).
- **SKAB, Skoltech Anomaly Benchmark** (Katser and Kozitsin, 2020, GPL-3.0): a water circulation test rig with a pump, valves and 8 sensors (vibration, motor current, pressure, temperatures, voltage, flow) sampled every second. Each run starts normally, then a fault is introduced: valve closures, cavitation, rotor imbalance, leaks. Following the benchmark's protocol, the first 400 seconds of each run are the normal baseline.

**Splits.** Settings are tuned only on a dev split (SMD machine-1-\*, 8 servers; SKAB valve1, 16 runs). Every number below is from the held-out eval split (20 servers and 18 pump runs), scored once.

## The detector

For each reading:

1. Standardise each metric with its baseline mean and standard deviation.
2. Window features: the current value plus the mean and standard deviation over the last 10 readings.
3. PCA, fitted on the baseline, learns the normal correlation structure. The anomaly score is the reconstruction error: how far the reading is from anything seen during normal operation.
4. Smooth the score with an exponential moving average. An alert opens after N consecutive readings above the threshold (10 for servers, 20 for pumps) and closes after a quiet spell.
5. Each metric's share of the reconstruction error becomes the "likely cause" ranking.

The threshold is a quantile of baseline scores times a multiplier. The quantile, multiplier, smoothing, debounce length and method (PCA or per-metric band) are tuned per asset type on the dev split. The same code scores whole series offline and single readings live, and a test checks that both give identical numbers.

## Results on held-out data

The headline metrics are what an on-call engineer feels: **event recall** is the share of real anomalies that raised an alert; **alert precision** is the share of alerts that were real (the rest are false pages). Point-wise F1 is included for comparison with papers, computed *without* "point adjustment", a common practice that inflates scores (see Kim et al., *Towards a Rigorous Evaluation of Time-series Anomaly Detection*, AAAI 2022).

**Servers (SMD, 20 machines, 215 labelled anomalies)**

| Detector | Event recall | Alert precision | Point F1 | Alerts | Median delay |
|---|---|---|---|---|---|
| OpsPulse (PCA) | **65.6%** | 28.8% | 0.160 | 611 | 9 min |
| OpsPulse + false-alarm feedback | 63.3% | **34.8%** | 0.180 | 437 | 10 min |
| Static per-metric band (8 sigma, tuned on dev) | 32.1% | 28.0% | 0.122 | 275 | 7 min |

- The multivariate detector catches twice as many server incidents as per-metric thresholds at the same alert precision.
- The feedback loop cuts alert volume by 28% for a 2.3-point drop in recall. A backtest confirms that the reduction in alerts per day is significant (95% CI excludes zero) and that the precision gain is not significant across 20 servers.
- **Likely cause:** for anomalies with labelled causal metrics, 80.4% of those metrics (1,139 labelled in total) were in the alert's top-k contributors (k = number of labelled metrics).
- **Weak spot:** server alert precision is low. Several machines drift away from their training baseline in the test period (for example machine-3-9 raised 94 alerts for 4 anomalies). That is the case recalibration and feedback are designed for, but the numbers above are honest about it.

**Pumps (SKAB, 18 runs, 18 labelled faults)**

| Detector | Event recall | Alert precision | Point F1 | Median delay |
|---|---|---|---|---|
| OpsPulse (PCA) | 83.3% | **94.1%** | 0.767 | 28 s |
| Static per-metric band (3 sigma) | **88.9%** | **94.1%** | **0.783** | 16 s |

On an 8-sensor test rig, a simple 3-sigma band does as well as the multivariate model, slightly better on this split. The platform supports both methods, and the dev-split tuning chose PCA by a small margin. Running the same comparison in Backtests is how a team would make that call.

Reproduce: `python -m scripts.download_data && python -m app.ml.train` (about 30 seconds). CI re-runs the evaluation and fails if the numbers drift.

## Engineering notes

- **One code path for live and offline.** `AlertTracker` turns scores into alerts in production, in evaluation and in backtests, so offline metrics measure exactly what runs live.
- **Hot path in memory.** Each asset's scoring window and smoothed score live in memory behind a lock and are rebuilt from the last stored readings after a restart. Old readings are pruned per asset.
- **Incident workflow.** Every state change is versioned (optimistic concurrency) and written to an append-only timeline. Escalation runs in a background task.
- **Backtest statistics.** Paired bootstrap over assets (2,000 resamples): the same asset under A and B, so asset-to-asset variation does not swamp the effect.
- **Security.** Users sign in with PBKDF2-hashed passwords and bearer tokens. Collectors use a separate ingest key compared in constant time. Admin-only routes cover services, assets, calibration and the rota.
- **Tests.** 23 pytest tests cover streaming vs batch equivalence, detection and likely cause on synthetic data, alert debounce, the feedback loop, metrics, ingestion auth and validation, incident grouping and paging, version conflicts, escalation, on-call overlaps, recalibration, pruning, Prometheus output, backtests, and a real pump run. CI runs them on Ubuntu 22.04 and 24.04 with Python 3.10 to 3.13 and against PostgreSQL 14 and 16 (the versions each Ubuntu LTS ships), re-runs the model evaluation, builds the frontend, and builds, installs and purges the Debian package on both releases.

## Demo mode

`OPSPULSE_DEMO=1` seeds 12 servers in three services and a three-pump station, and replays held-out data through the real ingest API (one minute of server data every 2 seconds). Two simulated engineers acknowledge and resolve incidents using the dataset labels to decide real issue or false alarm, so the response-time and false-alarm numbers on the dashboard come from that simulation, not from real people. Incidents that page the admin account are left for whoever is using the demo. Demo logins: `admin` / `admin-demo-pass`, `priya` / `engineer-demo-pass`.

## Running it

```bash
# Backend
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m scripts.download_data          # ~490 MB
OPSPULSE_DEMO=1 uvicorn app.main:app --reload --port 8000

# Frontend (another terminal)
cd frontend && npm install && npm run dev  # http://localhost:5173

# Tests
cd backend && python -m pytest -q

# Everything in containers, with PostgreSQL and Prometheus
docker compose up --build                # app on :8000, Prometheus on :9090
```

### As a Debian package (Ubuntu 22.04 / 24.04)

```bash
cd frontend && npm ci && npm run build && cd ..   # optional: bundle the dashboard
sudo apt-get install build-essential debhelper python3-venv
dpkg-buildpackage -us -uc -b
sudo apt-get install ../opspulse_*_amd64.deb      # starts opspulse.service on 127.0.0.1:8000
```

The package builds a virtualenv in `/usr/lib/opspulse` against the release's own `/usr/bin/python3` (Ubuntu's archive scikit-learn and pandas are too old for OpsPulse, so they are bundled, as dh-virtualenv does) and depends on that exact Python version. Installing it:

- creates the `opspulse` system user and runs the API as that user from a hardened systemd unit (`ProtectSystem=strict`, `NoNewPrivileges`, private `/tmp`), with state in `/var/lib/opspulse` via `StateDirectory=`;
- installs `/etc/opspulse/opspulse.env` as a conffile (bind address, database URL, escalation time) and generates a random ingest key once in `/etc/opspulse/secrets.env` (`root:opspulse`, mode 0640), kept across upgrades;
- byte-compiles the environment in `postinst`, as `py3compile` does, and removes the bytecode in `prerm`.

`apt purge opspulse` removes the configuration and state; the system user is kept, as Debian policy recommends. CI builds the package on both LTS releases, gates on lintian (24.04), then installs it with apt, checks the service, the dashboard, metrics and ingest auth, reinstalls to confirm the key survives, and purges.

Send your own data: create a service and asset (admin API), upload a baseline with `POST /api/assets/{name}/baseline`, then stream readings with `scripts/send_readings.py` or any HTTP client.

## Architecture

```
collectors ──POST /api/ingest──▶ FastAPI ──▶ validate ──▶ per-asset detector (in memory)
                                   │                          │ score, likely cause
                                   │                          ▼
                                   │                AlertTracker ──▶ alerts ──▶ incidents ──▶ on-call page
                                   │                                               │
React dashboard ◀──── REST ────────┤◀──── PostgreSQL (readings, alerts, incidents, rota, backtests)
                                   │                                               │
Prometheus ◀──── /metrics          └── backtests: replay labelled data, A vs B, bootstrap CIs
                                         false-alarm resolutions ──▶ raise asset threshold
```
