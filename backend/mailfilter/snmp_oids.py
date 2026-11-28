"""The Mailfilter SNMP tree: one list that the agent (backend/bin/mf-snmp-agent),
the MIB file and the monitoring templates are all made from.

Standard library only: snmpd's pass_persist helper loads this file directly,
without the web app's virtualenv.

The tree hangs under netSnmpPlaypen (1.3.6.1.4.1.8072.9999.9999), the branch
Net-SNMP sets aside for local extensions, so it never clashes with a vendor.
"""

from __future__ import annotations

from datetime import datetime, timezone

BASE = "1.3.6.1.4.1.8072.9999.9999.25"
MIB_NAME = "MAILFILTER-MIB"

MAIL_WINDOWS = (("5m", "5Min", "the last 5 minutes"), ("1h", "1Hour", "the last hour"), ("24h", "24Hours", "the last 24 hours"))
MAIL_KEYS = (
    ("total", "Total", "Messages handled"),
    ("inbound", "Inbound", "Incoming messages"),
    ("outbound", "Outbound", "Outgoing (relayed) messages"),
    ("delivered", "Delivered", "Messages delivered"),
    ("spam", "Spam", "Messages held or refused as spam"),
    ("virus", "Virus", "Messages with a virus"),
    ("refused", "Refused", "Messages refused for another reason (such as an unknown recipient)"),
    ("failed", "Failed", "Messages that bounced or failed"),
    ("delayed", "Delayed", "Messages still waiting for delivery"),
)


class Obj:
    """One scalar object. kind: string | gauge | integer. get(snapshot) gives the value."""

    def __init__(self, oid: str, name: str, kind: str, descr: str, get, units: str = "", scale: float = 1,
                 group: str = ""):
        self.oid, self.name, self.kind, self.descr, self.get = oid, name, kind, descr, get
        self.units, self.scale, self.group = units, scale, group


def _sys(key: str, factor: float = 1, div: int = 1):
    def get(s: dict):
        v = (s.get("system") or {}).get(key)
        return None if v is None else int(round(float(v) * factor / div))
    return get


def _queue(key: str):
    def get(s: dict):
        q = s.get("queue")
        if q is None:
            return None
        if key == "total":
            return sum(int(v) for v in q.values())
        return int(q.get(key, 0))
    return get


def _mail(window: str, key: str):
    return lambda s: int(((s.get("mail") or {}).get(window) or {}).get(key, 0))


def age(s: dict) -> int | None:
    try:
        t = datetime.fromisoformat(s["time"])
    except (KeyError, TypeError, ValueError):
        return None
    return max(0, int((datetime.now(timezone.utc) - t).total_seconds()))


def _db_mb(s: dict):
    v = (s.get("database") or {}).get("size")
    return None if v is None else int(v) // 2**20


SCALARS: list[Obj] = [
    Obj("1.1", "mfVersion", "string", "Mailfilter version.", lambda s: s.get("version", ""), group="info"),
    Obj("1.2", "mfHostname", "string", "Host name of this Mailfilter.", lambda s: s.get("hostname", ""), group="info"),
    Obj("1.3", "mfStatsAge", "gauge", "Seconds since these values were measured. More than a few minutes "
        "means the statistics timer (mailfilter-sysstats.timer) is not running.", age, "s", group="info"),
    Obj("1.4", "mfUptime", "gauge", "Seconds since the server started.", lambda s: s.get("uptime"), "s", group="info"),
    Obj("1.5", "mfServicesTotal", "gauge", "Number of Mailfilter services that are watched.",
        lambda s: (s.get("services") or {}).get("total"), group="info"),
    Obj("1.6", "mfServicesDown", "gauge", "Number of watched services that are not running.",
        lambda s: len((s.get("services") or {}).get("down") or []), group="info"),
    Obj("1.7", "mfServicesDownList", "string", "Names of the services that are not running, comma separated.",
        lambda s: ", ".join((s.get("services") or {}).get("down") or []), group="info"),

    Obj("2.1", "mfQueueActive", "gauge", "Messages in the Postfix active queue (being delivered now).", _queue("active"), group="queue"),
    Obj("2.2", "mfQueueDeferred", "gauge", "Messages in the Postfix deferred queue (waiting for a new attempt).", _queue("deferred"), group="queue"),
    Obj("2.3", "mfQueueHold", "gauge", "Messages on hold (quarantine).", _queue("hold"), group="queue"),
    Obj("2.4", "mfQueueIncoming", "gauge", "Messages in the Postfix incoming queue.", _queue("incoming"), group="queue"),
    Obj("2.5", "mfQueueTotal", "gauge", "All messages in the Postfix queues.", _queue("total"), group="queue"),
    Obj("2.6", "mfQueueStuck", "gauge", "Messages that have been waiting for delivery for more than an hour.",
        lambda s: s.get("stuck"), group="queue"),

    Obj("4.1", "mfCpuUsage", "gauge", "CPU busy, in hundredths of a percent (1234 = 12.34%).", _sys("cpu", 100), "%", 0.01, "system"),
    Obj("4.2", "mfCpuIoWait", "gauge", "CPU time waiting for disks, in hundredths of a percent.", _sys("iowait", 100), "%", 0.01, "system"),
    Obj("4.3", "mfLoad1", "gauge", "Load average over 1 minute, times 100.", _sys("load1", 100), "", 0.01, "system"),
    Obj("4.4", "mfLoad5", "gauge", "Load average over 5 minutes, times 100.", _sys("load5", 100), "", 0.01, "system"),
    Obj("4.5", "mfLoad15", "gauge", "Load average over 15 minutes, times 100.", _sys("load15", 100), "", 0.01, "system"),
    Obj("4.6", "mfCpuCount", "gauge", "Number of CPU cores.", lambda s: s.get("cpus"), group="system"),
    Obj("4.7", "mfMemTotal", "gauge", "Memory in total, in KiB.", _sys("mem_total", div=1024), "B", 1024, "system"),
    Obj("4.8", "mfMemUsed", "gauge", "Memory in use by programs (without cache), in KiB.", _sys("mem_used", div=1024), "B", 1024, "system"),
    Obj("4.9", "mfMemCache", "gauge", "Memory used as disk cache, in KiB.", _sys("mem_cache", div=1024), "B", 1024, "system"),
    Obj("4.10", "mfSwapTotal", "gauge", "Swap space in total, in KiB.", _sys("swap_total", div=1024), "B", 1024, "system"),
    Obj("4.11", "mfSwapUsed", "gauge", "Swap space in use, in KiB.", _sys("swap_used", div=1024), "B", 1024, "system"),
    Obj("4.12", "mfDiskReadRate", "gauge", "Bytes read from disk per second.", _sys("disk_read_bps"), "Bps", 1, "system"),
    Obj("4.13", "mfDiskWriteRate", "gauge", "Bytes written to disk per second.", _sys("disk_write_bps"), "Bps", 1, "system"),
    Obj("4.14", "mfDiskIops", "gauge", "Disk reads and writes per second.", _sys("disk_iops"), "", 1, "system"),
    Obj("4.15", "mfDiskBusy", "gauge", "Time the busiest disk was busy, in hundredths of a percent.", _sys("disk_busy", 100), "%", 0.01, "system"),
    Obj("4.16", "mfNetRxRate", "gauge", "Network bytes received per second (all interfaces).", _sys("net_rx_bps"), "Bps", 1, "system"),
    Obj("4.17", "mfNetTxRate", "gauge", "Network bytes sent per second (all interfaces).", _sys("net_tx_bps"), "Bps", 1, "system"),
    Obj("4.18", "mfDatabaseSize", "gauge", "Size of the Mailfilter database, in MiB.", _db_mb, "B", 2**20, "system"),
]
for wi, (w, wname, wdescr) in enumerate(MAIL_WINDOWS, 1):
    for ki, (k, kname, kdescr) in enumerate(MAIL_KEYS, 1):
        SCALARS.append(Obj(f"3.{wi}.{ki}", f"mfMail{wname}{kname}", "gauge", f"{kdescr} in {wdescr}.",
                           _mail(w, k), group=f"mail{wname}"))

# Disk table: mfDiskTable (5.1), entries 5.1.1.<column>.<index>
DISK_COLUMNS = (
    (1, "mfDiskIndex", "integer", "Row number.", lambda i, d: i, ""),
    (2, "mfDiskMount", "string", "Mount point.", lambda i, d: d.get("mount", ""), ""),
    (3, "mfDiskTotal", "gauge", "Size in MiB.", lambda i, d: int(d.get("total", 0)) // 2**20, "MiB"),
    (4, "mfDiskUsed", "gauge", "Used space in MiB.", lambda i, d: int(d.get("used", 0)) // 2**20, "MiB"),
    (5, "mfDiskPercent", "gauge", "Used space, in hundredths of a percent.", lambda i, d: int(round(float(d.get("percent", 0)) * 100)), "%"),
)
DISK_TABLE = "5.1"
GAUGE_MAX = 2**32 - 1


def oid_key(oid: str) -> tuple[int, ...]:
    return tuple(int(x) for x in oid.strip(".").split(".") if x)


def values(snapshot: dict) -> list[tuple[tuple[int, ...], str, object]]:
    """Every (oid, type, value) the agent answers, sorted for GETNEXT."""
    out = []
    base = oid_key(BASE)
    for o in SCALARS:
        try:
            v = o.get(snapshot)
        except (TypeError, ValueError, KeyError):
            v = None
        if v is None:
            if o.kind == "string":
                v = ""
            else:
                continue
        if o.kind != "string":
            v = max(0, min(GAUGE_MAX, int(v)))
        out.append((base + oid_key(o.oid) + (0,), o.kind, v))
    for i, d in enumerate(snapshot.get("disks") or [], 1):
        for col, _, kind, _, get, _ in DISK_COLUMNS:
            v = get(i, d)
            if kind != "string":
                v = max(0, min(GAUGE_MAX, int(v)))
            out.append((base + oid_key(DISK_TABLE) + (1, col, i), kind, v))
    out.sort(key=lambda x: x[0])
    return out
