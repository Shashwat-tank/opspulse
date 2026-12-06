"""Runtime configuration from environment variables."""
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # repository root


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("OPSPULSE_DATABASE_URL", f"sqlite:///{ROOT / 'backend' / 'opspulse.db'}")
    data_dir: Path = Path(os.getenv("OPSPULSE_DATA_DIR", ROOT / "data"))
    models_dir: Path = Path(os.getenv("OPSPULSE_MODELS_DIR", ROOT / "models"))
    cors_origins: tuple[str, ...] = tuple(os.getenv("OPSPULSE_CORS_ORIGINS", "http://localhost:5173").split(","))
    # Shared secret that metric collectors send in the X-Api-Key header.
    ingest_key: str = os.getenv("OPSPULSE_INGEST_KEY", "dev-ingest-key")
    # Unacknowledged incidents escalate to the secondary on-call after this long.
    escalation_seconds: int = int(os.getenv("OPSPULSE_ESCALATION_SECONDS", "300"))
    # Public demo: seed assets on an empty database and replay data continuously.
    demo_mode: bool = os.getenv("OPSPULSE_DEMO", "0") == "1"
    static_dir: Path = Path(os.getenv("OPSPULSE_STATIC_DIR", ROOT / "frontend" / "dist"))


settings = Settings()
