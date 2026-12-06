"""Relational schema."""
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    """Roles: 'engineer' works incidents; 'admin' also manages assets,
    detectors and the on-call rota."""
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="engineer")


class AuthToken(Base):
    __tablename__ = "auth_tokens"
    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    user: Mapped[User] = relationship()


class Service(Base):
    """A group of assets that one team owns, e.g. 'Payments API' or
    'Pump station 3'. Alerts within a service are grouped into incidents."""
    __tablename__ = "services"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    description: Mapped[str] = mapped_column(String(200), default="")
    assets: Mapped[list["Asset"]] = relationship(back_populates="service", order_by="Asset.name")


class Asset(Base):
    """Something that reports metrics: a server, a pump, a compressor.

    status: learning (no baseline yet) | ok | anomalous
    """
    __tablename__ = "assets"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(20))  # server | pump
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"))
    metrics: Mapped[list] = mapped_column(JSON)          # metric keys, in order
    metric_labels: Mapped[dict] = mapped_column(JSON, default=dict)
    detector: Mapped[dict | None] = mapped_column(JSON, nullable=True, deferred=True)  # large; loaded on use
    base_threshold: Mapped[float] = mapped_column(Float, default=0.0)
    threshold: Mapped[float] = mapped_column(Float, default=0.0)  # raised by false-alarm feedback
    status: Mapped[str] = mapped_column(String(20), default="learning")
    last_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    baseline_points: Mapped[int] = mapped_column(Integer, default=0)
    calibrated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source: Mapped[str] = mapped_column(String(120), default="")  # dataset origin, for the demo
    service: Mapped[Service] = relationship(back_populates="assets")


class Reading(Base):
    """One timestamped set of metric values, with the detector's verdict."""
    __tablename__ = "readings"
    __table_args__ = (Index("ix_readings_asset_ts", "asset_id", "ts"), Index("ix_readings_ts", "ts"))
    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"))
    ts: Mapped[datetime] = mapped_column(DateTime)
    values: Mapped[list] = mapped_column(JSON)
    score: Mapped[float] = mapped_column(Float)
    above: Mapped[bool] = mapped_column(Boolean, default=False)


class Alert(Base):
    """A continuous stretch of anomalous readings on one asset."""
    __tablename__ = "alerts"
    __table_args__ = (Index("ix_alerts_asset_open", "asset_id", "is_open"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"))
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id"), nullable=True, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)
    threshold: Mapped[float] = mapped_column(Float)
    peak_score: Mapped[float] = mapped_column(Float)
    # Running sum of per-metric contribution shares; divide by n_points.
    contrib_sum: Mapped[list] = mapped_column(JSON)
    n_points: Mapped[int] = mapped_column(Integer, default=0)
    asset: Mapped[Asset] = relationship()


class Incident(Base):
    """What a person is paged for: one or more related alerts.

    status: open | acknowledged | resolved
    resolution: real | false_alarm | planned_work
    severity: 1 (worst) to 3
    """
    __tablename__ = "incidents"
    __table_args__ = (Index("ix_incidents_status_opened", "status", "opened_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id"))
    status: Mapped[str] = mapped_column(String(20), default="open")
    severity: Mapped[int] = mapped_column(Integer, default=2)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    resolution: Mapped[str | None] = mapped_column(String(20), nullable=True)
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)  # optimistic concurrency

    service: Mapped[Service] = relationship()
    assignee: Mapped[User | None] = relationship()
    alerts: Mapped[list[Alert]] = relationship(order_by="Alert.started_at")
    events: Mapped[list["IncidentEvent"]] = relationship(order_by="IncidentEvent.id")


class IncidentEvent(Base):
    """Append-only incident timeline."""
    __tablename__ = "incident_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    kind: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(Text)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    user: Mapped[User | None] = relationship()


class OnCallShift(Base):
    """Who gets paged. role: primary | secondary."""
    __tablename__ = "oncall_shifts"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(20))
    starts_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime)
    user: Mapped[User] = relationship()


class Backtest(Base):
    """An offline A/B comparison of two detector configurations on
    labelled history. status: running | done | failed"""
    __tablename__ = "backtests"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20))
    config_a: Mapped[dict] = mapped_column(JSON)
    config_b: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="running")
    results: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
