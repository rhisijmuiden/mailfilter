"""System statistics: CPU, memory, disks, disk I/O, network, load, uptime and
the database size, read straight from /proc (no extra packages).

A timer (mailfilter-sysstats.timer) runs ``mailfilter-admin system-sample``
every minute. That stores one row in ``system_sample`` (Statistics > System
graphs) and writes a small JSON snapshot for SNMP (backend/bin/mf-snmp-agent),
with the mail counts and queue sizes next to the system values.

Rates (CPU %, bytes per second) need two readings; the raw counters of the
previous run are kept in a state file next to the snapshot.
"""

from __future__ import annotations

import json
import os
import socket
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROC = Path(os.environ.get("MF_PROC", "/proc"))
SYS_BLOCK = Path(os.environ.get("MF_SYS_BLOCK", "/sys/block"))
# Readable by snmpd (user Debian-snmp), so outside the 0750 /var/lib/mailfilter.
STATS_DIR = Path(os.environ.get("MF_STATS_DIR", "/var/lib/mailfilter-stats"))
KEEP_DAYS = 35
REAL_FS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "f2fs", "jfs", "reiserfs", "vfat", "exfat", "ntfs3"}
SKIP_DEV = ("loop", "ram", "zram", "dm-", "md", "sr", "fd", "nbd")
MAX_MOUNTS = 8


# --------------------------------------------------------------------------- raw readings

@dataclass
class Raw:
    """Counters that only mean something as a difference between two readings."""
    t: float
    cpu_total: int = 0
    cpu_idle: int = 0
    cpu_iowait: int = 0
    disk_read: int = 0     # bytes
    disk_write: int = 0
    disk_ops: int = 0      # reads + writes completed
    disk_busy_ms: int = 0  # time spent doing I/O (max over devices)
    net_rx: int = 0
    net_tx: int = 0


def _read(path: Path) -> str:
    try:
        return path.read_text()
    except OSError:
        return ""


def read_raw() -> Raw:
    r = Raw(t=time.time())
    for line in _read(PROC / "stat").splitlines():
        if line.startswith("cpu "):
            v = [int(x) for x in line.split()[1:]]
            v += [0] * (8 - len(v))
            # user nice system idle iowait irq softirq steal (guest is already in user)
            r.cpu_total = sum(v[:8])
            r.cpu_idle = v[3] + v[4]
            r.cpu_iowait = v[4]
            break
    devices = {p.name for p in SYS_BLOCK.iterdir()} if SYS_BLOCK.is_dir() else None
    busy = 0
    for line in _read(PROC / "diskstats").splitlines():
        f = line.split()
        if len(f) < 14:
            continue
        name = f[2]
        if name.startswith(SKIP_DEV) or (devices is not None and name not in devices):
            continue  # partitions, loop devices and device-mapper layers would count twice
        r.disk_ops += int(f[3]) + int(f[7])
        r.disk_read += int(f[5]) * 512
        r.disk_write += int(f[9]) * 512
        busy = max(busy, int(f[12]))
    r.disk_busy_ms = busy
    for line in _read(PROC / "net" / "dev").splitlines()[2:]:
        if ":" not in line:
            continue
        name, data = line.split(":", 1)
        if name.strip() == "lo":
            continue
        f = data.split()
        if len(f) >= 9:
            r.net_rx += int(f[0])
            r.net_tx += int(f[8])
    return r


def rates(prev: Raw | None, cur: Raw) -> dict:
    """CPU percentages and per-second rates between two readings."""
    out = {"cpu": None, "iowait": None, "disk_read_bps": None, "disk_write_bps": None, "disk_iops": None,
           "disk_busy": None, "net_rx_bps": None, "net_tx_bps": None}
    if not prev or cur.t <= prev.t:
        return out
    dt = cur.t - prev.t
    total = cur.cpu_total - prev.cpu_total
    if total > 0:
        out["cpu"] = round(max(0.0, min(100.0, 100.0 * (1 - (cur.cpu_idle - prev.cpu_idle) / total))), 1)
        out["iowait"] = round(max(0.0, min(100.0, 100.0 * (cur.cpu_iowait - prev.cpu_iowait) / total)), 1)

    def per_s(a: int, b: int) -> float | None:
        d = b - a
        return round(d / dt, 1) if d >= 0 else None  # counters reset at a reboot

    out["disk_read_bps"] = per_s(prev.disk_read, cur.disk_read)
    out["disk_write_bps"] = per_s(prev.disk_write, cur.disk_write)
    out["disk_iops"] = per_s(prev.disk_ops, cur.disk_ops)
    busy = cur.disk_busy_ms - prev.disk_busy_ms
    out["disk_busy"] = round(max(0.0, min(100.0, busy / (dt * 10))), 1) if busy >= 0 else None
    out["net_rx_bps"] = per_s(prev.net_rx, cur.net_rx)
    out["net_tx_bps"] = per_s(prev.net_tx, cur.net_tx)
    return out


def memory() -> dict:
    m: dict[str, int] = {}
    for line in _read(PROC / "meminfo").splitlines():
        k, _, v = line.partition(":")
        parts = v.split()
        if parts and parts[0].isdigit():
            m[k] = int(parts[0]) * 1024
    total = m.get("MemTotal", 0)
    avail = m.get("MemAvailable", m.get("MemFree", 0) + m.get("Cached", 0))
    cache = m.get("Cached", 0) + m.get("Buffers", 0) + m.get("SReclaimable", 0)
    return {
        "mem_total": total, "mem_used": max(0, total - avail), "mem_cache": cache,
        "swap_total": m.get("SwapTotal", 0), "swap_used": max(0, m.get("SwapTotal", 0) - m.get("SwapFree", 0)),
    }


def load() -> dict:
    f = _read(PROC / "loadavg").split()
    try:
        return {"load1": float(f[0]), "load5": float(f[1]), "load15": float(f[2])}
    except (IndexError, ValueError):
        return {"load1": 0.0, "load5": 0.0, "load15": 0.0}


def uptime() -> int:
    try:
        return int(float(_read(PROC / "uptime").split()[0]))
    except (IndexError, ValueError):
        return 0


def cpu_count() -> int:
    return os.cpu_count() or 1


def disks() -> list[dict]:
    """Used and total space per real file system (one entry per device)."""
    seen: set[str] = set()
    out = []
    for line in _read(PROC / "mounts").splitlines():
        f = line.split()
        if len(f) < 3:
            continue
        dev, mount, fstype = f[0], f[1].replace("\\040", " "), f[2]
        if fstype not in REAL_FS and mount != "/":
            continue
        if dev in seen or mount.startswith(("/snap", "/boot/efi", "/run", "/proc", "/sys")):
            continue
        try:
            st = os.statvfs(mount)
        except OSError:
            continue
        seen.add(dev)
        total = st.f_blocks * st.f_frsize
        if total <= 0:
            continue
        free = st.f_bavail * st.f_frsize
        used = total - st.f_bfree * st.f_frsize
        inodes = round(100 * (1 - st.f_ffree / st.f_files), 1) if st.f_files else None
        out.append({"mount": mount, "fstype": fstype, "total": total, "used": used, "free": free,
                    "percent": round(100 * used / max(1, used + free), 1), "inodes": inodes})
    out.sort(key=lambda d: (d["mount"] != "/", d["mount"]))
    return out[:MAX_MOUNTS]


def database(db) -> dict:
    """Size of the Mailfilter database and its largest tables."""
    from sqlalchemy import text

    try:
        size = int(db.execute(text("SELECT pg_database_size(current_database())")).scalar_one())
        rows = db.execute(text(
            "SELECT relname, pg_total_relation_size(relid) AS s, n_live_tup FROM pg_stat_user_tables "
            "ORDER BY s DESC LIMIT 8")).all()
    except Exception:  # noqa: BLE001 (stats must never break the page)
        return {"size": None, "tables": []}
    return {"size": size, "tables": [{"name": n, "size": int(s), "rows": int(r or 0)} for n, s, r in rows]}


# --------------------------------------------------------------------------- mail numbers

WINDOWS = {"5m": timedelta(minutes=5), "1h": timedelta(hours=1), "24h": timedelta(hours=24)}
MAIL_KEYS = ("total", "inbound", "outbound", "delivered", "spam", "virus", "refused", "failed", "delayed")
STUCK_AFTER = timedelta(hours=1)


def mail_counts(db, now: datetime | None = None) -> dict[str, dict[str, int]]:
    """Messages per outcome in the last 5 minutes, hour and day (all domains)."""
    from sqlalchemy import func, select

    from .api.dashboard import category
    from .models import TraceMessage

    now = now or datetime.now(timezone.utc)
    virus = TraceMessage.symbols.has_key("CLAM_VIRUS")  # noqa: W601 (JSONB ? operator)
    since = now - WINDOWS["24h"]
    sub = select(TraceMessage.first_seen.label("t"), TraceMessage.direction.label("d"),
                 category().label("c"), virus.label("v")).where(
        TraceMessage.first_seen >= since, TraceMessage.first_seen <= now).subquery()
    out = {w: dict.fromkeys(MAIL_KEYS, 0) for w in WINDOWS}
    bucket = func.max(sub.c.t)
    rows = db.execute(select(
        (sub.c.t >= now - WINDOWS["5m"]).label("in5"), (sub.c.t >= now - WINDOWS["1h"]).label("in1h"),
        sub.c.d, sub.c.c, sub.c.v, func.count(), bucket,
    ).group_by("in5", "in1h", sub.c.d, sub.c.c, sub.c.v)).all()
    for in5, in1h, d, cat, vir, n, _ in rows:
        for w, inside in (("5m", in5), ("1h", in1h), ("24h", True)):
            if not inside:
                continue
            c = out[w]
            c["total"] += n
            if d in ("inbound", "outbound"):
                c[d] += n
            if vir:
                c["virus"] += n
            elif cat in c:
                c[cat] += n
    return out


def stuck(db, now: datetime | None = None) -> int:
    """Messages that have been waiting for delivery for more than an hour."""
    from sqlalchemy import func, select

    from .models import TraceMessage

    now = now or datetime.now(timezone.utc)
    return int(db.execute(select(func.count()).select_from(TraceMessage).where(
        TraceMessage.status.in_(("deferred", "queued")), TraceMessage.first_seen < now - STUCK_AFTER,
        TraceMessage.first_seen >= now - timedelta(days=5))).scalar_one())


def queue() -> dict[str, int] | None:
    from .queuectl import QueueError, summary

    try:
        return summary()
    except (QueueError, ValueError, OSError):
        return None


# --------------------------------------------------------------------------- state and sampling

def _state_path() -> Path:
    return STATS_DIR / "state.json"


def _load_prev() -> Raw | None:
    try:
        return Raw(**json.loads(_state_path().read_text()))
    except (OSError, ValueError, TypeError):
        return None


def _write_json(path: Path, data: dict, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":"), default=str))
    os.chmod(tmp, mode)
    os.replace(tmp, path)


_live_prev: Raw | None = None


def live_rates() -> dict:
    """Rates right now for the live tiles. Keeps the previous reading in memory;
    the very first call measures over a short pause."""
    global _live_prev
    prev = _live_prev
    if prev is None or time.time() - prev.t > 120:
        prev = read_raw()
        time.sleep(0.4)
    cur = read_raw()
    _live_prev = cur
    return rates(prev, cur)


@dataclass
class Snapshot:
    time: str
    hostname: str
    version: str
    uptime: int
    cpus: int
    system: dict
    disks: list
    database: dict
    queue: dict | None
    stuck: int
    mail: dict
    services: dict = field(default_factory=dict)


def version() -> str:
    from .settings import get_settings

    for p in (Path("/etc/mailfilter/version"), get_settings().source_dir / "VERSION",
              Path(__file__).resolve().parents[2] / "VERSION"):
        v = _read(p).strip()
        if v:
            return v
    return "unknown"


def services() -> dict:
    from .api.dashboard import SERVICES, services_down

    down = services_down()
    return {"total": len(SERVICES), "down": down}


def sample(db, now: datetime | None = None) -> Snapshot:
    """Take one sample, store it and write the SNMP snapshot."""
    from sqlalchemy import delete

    from .models import SystemSample

    now = now or datetime.now(timezone.utc)
    cur = read_raw()
    r = rates(_load_prev(), cur)
    _write_json(_state_path(), asdict(cur), 0o600)
    mem, ld, dk, dbi, q = memory(), load(), disks(), database(db), queue()
    system = {**r, **mem, **ld}
    row = SystemSample(
        ts=now, cpu=r["cpu"], iowait=r["iowait"], load1=ld["load1"], load5=ld["load5"], load15=ld["load15"],
        mem_used=mem["mem_used"], mem_total=mem["mem_total"], mem_cache=mem["mem_cache"],
        swap_used=mem["swap_used"], swap_total=mem["swap_total"],
        disk_read_bps=r["disk_read_bps"], disk_write_bps=r["disk_write_bps"], disk_iops=r["disk_iops"],
        disk_busy=r["disk_busy"], net_rx_bps=r["net_rx_bps"], net_tx_bps=r["net_tx_bps"],
        db_size=dbi["size"], disks=[{k: d[k] for k in ("mount", "used", "total", "percent")} for d in dk],
        queue=q,
    )
    db.merge(row)
    db.execute(delete(SystemSample).where(SystemSample.ts < now - timedelta(days=KEEP_DAYS)))
    snap = Snapshot(time=now.isoformat(), hostname=socket.getfqdn(), version=version(), uptime=uptime(),
                    cpus=cpu_count(), system=system, disks=dk, database={"size": dbi["size"]}, queue=q,
                    stuck=stuck(db, now), mail=mail_counts(db, now), services=services())
    _write_json(STATS_DIR / "snmp.json", asdict(snap))
    return snap


# --------------------------------------------------------------------------- history for the graphs

RANGES = {  # range -> (span, bucket)
    "1h": (timedelta(hours=1), timedelta(minutes=1)),
    "6h": (timedelta(hours=6), timedelta(minutes=5)),
    "24h": (timedelta(hours=24), timedelta(minutes=10)),
    "7d": (timedelta(days=7), timedelta(hours=1)),
    "30d": (timedelta(days=30), timedelta(hours=4)),
}
AVG_COLS = ("cpu", "iowait", "load1", "load5", "load15", "mem_used", "mem_cache", "mem_total", "swap_used",
            "disk_read_bps", "disk_write_bps", "disk_iops", "disk_busy", "net_rx_bps", "net_tx_bps", "db_size")


def history(db, range_: str, now: datetime | None = None) -> dict:
    from sqlalchemy import func, literal, select

    from .models import SystemSample as S

    span, step = RANGES[range_]
    now = now or datetime.now(timezone.utc)
    since = now - span
    origin = datetime(2000, 1, 1, tzinfo=timezone.utc)
    b = func.date_bin(literal(step), S.ts, literal(origin)).label("b")
    cols = [func.avg(getattr(S, c)).label(c) for c in AVG_COLS]
    rows = db.execute(select(b, *cols, func.max(S.cpu).label("cpu_max"))
                      .where(S.ts >= since).group_by(b).order_by(b)).all()
    points = []
    for row in rows:
        p = {"t": row.b.isoformat()}
        for c in (*AVG_COLS, "cpu_max"):
            v = getattr(row, c)
            p[c] = None if v is None else round(float(v), 2)
        points.append(p)
    # Disk space per mount: the last value in each bucket is enough (it changes slowly).
    last = db.execute(select(S.disks).where(S.ts >= since).order_by(S.ts.desc()).limit(1)).scalar()
    return {"range": range_, "step": int(step.total_seconds()), "since": since.isoformat(),
            "points": points, "mounts": [d["mount"] for d in (last or [])],
            "disk_points": _disk_points(db, since, step, origin)}


def _disk_points(db, since, step, origin) -> list[dict]:
    from sqlalchemy import func, literal, select

    from .models import SystemSample as S

    b = func.date_bin(literal(step), S.ts, literal(origin)).label("b")
    sub = select(b, S.disks, func.row_number().over(partition_by=b, order_by=S.ts.desc()).label("rn")) \
        .where(S.ts >= since).subquery()
    out = []
    for t, dk, _ in db.execute(select(sub.c.b, sub.c.disks, sub.c.rn).where(sub.c.rn == 1).order_by(sub.c.b)):
        out.append({"t": t.isoformat(), **{d["mount"]: d["percent"] for d in (dk or [])}})
    return out
