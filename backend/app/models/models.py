import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.db import Base


def _now():
    return datetime.now(timezone.utc)


def _uuid():
    return uuid.uuid4().hex[:12]


class TestRun(Base):
    __tablename__ = "test_runs"
    __test__ = False  # not a pytest class

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    app_name: Mapped[str] = mapped_column(String(120))
    app_type: Mapped[str] = mapped_column(String(30))
    target_url: Mapped[str] = mapped_column(String(2048))
    profile: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    planned_duration_s: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    config: Mapped[dict] = mapped_column(JSON, default=dict)  # secrets redacted
    script_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    log_tail: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Denormalised headline metrics (for dashboard/history queries)
    total_requests: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    p95_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    p99_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    rps: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    thresholds_passed: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1/0
    analysis: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # full parsed results
    ai_insights: Mapped[dict | None] = mapped_column(JSON, nullable=True)
