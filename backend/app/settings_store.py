"""Detector settings per asset type, as tuned by app.ml.train
(models/evaluation.json). Falls back to sensible defaults if the file is
missing, e.g. in a fresh checkout before training."""
import json
from functools import lru_cache

from .config import settings
from .ml.detector import DetectorParams


@lru_cache(maxsize=1)
def evaluation() -> dict | None:
    path = settings.models_dir / "evaluation.json"
    return json.loads(path.read_text()) if path.exists() else None


def default_params(kind: str) -> DetectorParams:
    ev = evaluation()
    if ev and kind in ev.get("params", {}):
        return DetectorParams(**ev["params"][kind])
    from .ml.train import default_params as fallback
    return fallback(kind)
