"""Fail if a fresh evaluation does not reproduce the committed headline
numbers (within a small tolerance for library version differences)."""
import json
import sys

committed, fresh = (json.load(open(p)) for p in sys.argv[1:3])
bad = []
for kind in ("server", "pump"):
    for metric in ("event_recall", "alert_precision", "point_f1"):
        a, b = committed["eval"][kind][metric], fresh["eval"][kind][metric]
        status = "ok" if abs(a - b) <= 0.02 else "MISMATCH"
        print(f"{kind:6} {metric:16} committed {a:.3f} fresh {b:.3f} {status}")
        if status != "ok":
            bad.append((kind, metric))
sys.exit(1 if bad else 0)
