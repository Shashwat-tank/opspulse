"""Example collector: stream a CSV of readings into OpsPulse over HTTP.

    python -m scripts.send_readings --asset pump-7 --csv readings.csv \
        --url http://localhost:8000 --key dev-ingest-key --batch 50

The CSV needs one column per metric (matching the asset's metric names) and
optionally a 'ts' column (ISO 8601). Any real collector (a Telegraf output,
a SCADA historian export, a cron job) only needs to POST the same JSON.
"""
import argparse
import csv
import json
import time
import urllib.request


def post(url: str, key: str, readings: list[dict]) -> dict:
    req = urllib.request.Request(f"{url}/api/ingest", data=json.dumps({"readings": readings}).encode(),
                                 headers={"Content-Type": "application/json", "X-Api-Key": key})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", required=True)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--key", default="dev-ingest-key")
    ap.add_argument("--batch", type=int, default=50)
    ap.add_argument("--delay", type=float, default=0.0, help="seconds between batches")
    args = ap.parse_args()
    with open(args.csv, newline="") as f:
        rows = list(csv.DictReader(f))
    sent = rejected = 0
    for i in range(0, len(rows), args.batch):
        chunk = []
        for row in rows[i:i + args.batch]:
            ts = row.pop("ts", None)
            chunk.append({"asset": args.asset, "ts": ts, "values": {k: float(v) for k, v in row.items()}})
        res = post(args.url, args.key, chunk)
        sent += res["accepted"]
        rejected += len(res["rejected"])
        time.sleep(args.delay)
    print(f"accepted {sent}, rejected {rejected}")


if __name__ == "__main__":
    main()
