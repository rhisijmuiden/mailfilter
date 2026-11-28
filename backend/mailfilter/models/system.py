"""Statistics > System: one sample of the server's resources per minute (see mailfilter.sysstats)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class SystemSample(Base):
    __tablename__ = "system_sample"
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    cpu: Mapped[float | None] = mapped_column(Float)          # percent busy
    iowait: Mapped[float | None] = mapped_column(Float)       # percent waiting for disks
    load1: Mapped[float | None] = mapped_column(Float)
    load5: Mapped[float | None] = mapped_column(Float)
    load15: Mapped[float | None] = mapped_column(Float)
    mem_used: Mapped[int | None] = mapped_column(BigInteger)  # bytes, without cache
    mem_cache: Mapped[int | None] = mapped_column(BigInteger)
    mem_total: Mapped[int | None] = mapped_column(BigInteger)
    swap_used: Mapped[int | None] = mapped_column(BigInteger)
    swap_total: Mapped[int | None] = mapped_column(BigInteger)
    disk_read_bps: Mapped[float | None] = mapped_column(Float)
    disk_write_bps: Mapped[float | None] = mapped_column(Float)
    disk_iops: Mapped[float | None] = mapped_column(Float)
    disk_busy: Mapped[float | None] = mapped_column(Float)    # percent of time the busiest disk was busy
    net_rx_bps: Mapped[float | None] = mapped_column(Float)
    net_tx_bps: Mapped[float | None] = mapped_column(Float)
    db_size: Mapped[int | None] = mapped_column(BigInteger)
    disks: Mapped[list | None] = mapped_column(JSONB)         # [{mount, used, total, percent}]
    queue: Mapped[dict | None] = mapped_column(JSONB)         # Postfix queue sizes
