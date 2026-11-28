// Statistics > System: how the server is doing right now (tiles, refreshed every
// few seconds) and over time (graphs from the per-minute samples).
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertTriangle, CircleCheck, Database, HardDrive, OctagonAlert } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { BarList, Legend, LineChart, Meter, type Series } from "../components/charts";
import { Card, ErrorText, PageHead, Skeleton, SkeletonTiles, formatDate } from "../components/ui";
import { api } from "../lib/api";

type Disk = { mount: string; fstype: string; total: number; used: number; free: number; percent: number; inodes: number | null };
type Live = {
  time: string; hostname: string; version: string; uptime: number; boot: string | null; cpus: number;
  cpu: number | null; iowait: number | null; disk_read_bps: number | null; disk_write_bps: number | null; disk_iops: number | null;
  disk_busy: number | null; net_rx_bps: number | null; net_tx_bps: number | null;
  mem_total: number; mem_used: number; mem_cache: number; swap_total: number; swap_used: number;
  load1: number; load5: number; load15: number; disks: Disk[];
  database: { size: number | null; tables: { name: string; size: number; rows: number }[] };
  queue: Record<string, number> | null; stuck: number; services: { total: number; down: string[] }; last_sample: string | null;
};
type Point = Record<string, number | null | string> & { t: string };
type History = { range: Range; step: number; points: Point[]; mounts: string[]; disk_points: Point[] };
type Range = "1h" | "6h" | "24h" | "7d" | "30d";
const RANGES: Range[] = ["1h", "6h", "24h", "7d", "30d"];

export function bytes(n: number | null | undefined, digits = 1): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "–";
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let i = 0;
  let v = Math.abs(n);
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(i === 0 || v >= 100 ? 0 : digits)} ${units[i]}`;
}
const rate = (n: number | null | undefined) => (n === null || n === undefined ? "–" : `${bytes(n)}/s`);
const pctText = (n: number | null | undefined) => (n === null || n === undefined ? "–" : `${n.toFixed(n >= 10 ? 0 : 1)}%`);

function duration(sec: number, t: (k: string, o?: Record<string, unknown>) => string): string {
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  if (d) return t("sysstats.uptime_dh", { d, h });
  if (h) return t("sysstats.uptime_hm", { h, m });
  return t("sysstats.uptime_m", { m });
}

export default function SystemStats() {
  const { t, i18n } = useTranslation();
  const [range, setRange] = useState<Range>("24h");
  const live = useQuery({ queryKey: ["sysstats-live"], queryFn: () => api.get<Live>("/system/stats/live"), refetchInterval: 5_000 });
  const hist = useQuery({
    queryKey: ["sysstats-history", range],
    queryFn: () => api.get<History>(`/system/stats/history?range=${range}`),
    refetchInterval: 60_000,
    placeholderData: keepPreviousData,
  });
  const locale = i18n.language === "nl" ? "nl-NL" : "en-GB";
  const short = range === "1h" || range === "6h" || range === "24h";
  const fmtT = (iso: string, long: boolean) => {
    const dt = new Date(iso);
    const time = dt.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
    if (short && !long) return time;
    const day = dt.toLocaleDateString(locale, { weekday: "short", day: "numeric", month: "short" });
    return long || range === "7d" ? `${day} ${time}` : dt.toLocaleDateString(locale, { day: "numeric", month: "short" });
  };
  const points = hist.data?.points ?? [];
  const every = Math.max(1, Math.ceil(points.length / 6));
  const tick = (_: Point, i: number) => (i % every === 0 ? fmtT(points[i].t, false) : null);
  const tickDisk = (p: Point, i: number) => (i % Math.max(1, Math.ceil((hist.data?.disk_points.length ?? 1) / 6)) === 0 ? fmtT(p.t, false) : null);
  const l = live.data;
  const stale = l && (!l.last_sample || Date.now() - new Date(l.last_sample).getTime() > 5 * 60_000);

  const charts: { key: string; title: string; series: Series[]; format: (n: number) => string; max?: number; area?: boolean; data?: Point[]; xt?: typeof tick }[] = [
    { key: "cpu", title: t("sysstats.g_cpu"), max: 100, area: true, format: (n) => `${Math.round(n)}%`, series: [
      { key: "cpu", label: t("sysstats.s_cpu"), color: "var(--chart-1)" },
      { key: "iowait", label: t("sysstats.s_iowait"), color: "var(--chart-2)" }] },
    { key: "load", title: t("sysstats.g_load"), format: (n) => n.toFixed(n < 10 ? 1 : 0), series: [
      { key: "load1", label: t("sysstats.s_load1"), color: "var(--chart-1)" },
      { key: "load5", label: t("sysstats.s_load5"), color: "var(--chart-3)" },
      { key: "load15", label: t("sysstats.s_load15"), color: "var(--chart-4)" }] },
    { key: "mem", title: t("sysstats.g_memory"), format: (n) => bytes(n, 0), max: Math.max(0, ...points.map((p) => Number(p.mem_total) || 0)) || l?.mem_total || undefined, area: true, series: [
      { key: "mem_used", label: t("sysstats.s_mem_used"), color: "var(--chart-1)" },
      { key: "mem_cache", label: t("sysstats.s_mem_cache"), color: "var(--chart-3)" },
      { key: "swap_used", label: t("sysstats.s_swap"), color: "var(--chart-2)" }] },
    { key: "io", title: t("sysstats.g_disk_io"), format: (n) => rate(n), series: [
      { key: "disk_read_bps", label: t("sysstats.s_read"), color: "var(--chart-1)" },
      { key: "disk_write_bps", label: t("sysstats.s_write"), color: "var(--chart-2)" }] },
    { key: "busy", title: t("sysstats.g_disk_busy"), max: 100, area: true, format: (n) => `${Math.round(n)}%`, series: [
      { key: "disk_busy", label: t("sysstats.s_busy"), color: "var(--chart-4)" }] },
    { key: "net", title: t("sysstats.g_network"), format: (n) => rate(n), series: [
      { key: "net_rx_bps", label: t("sysstats.s_rx"), color: "var(--chart-1)" },
      { key: "net_tx_bps", label: t("sysstats.s_tx"), color: "var(--chart-3)" }] },
    { key: "space", title: t("sysstats.g_disk_space"), max: 100, format: (n) => `${Math.round(n)}%`, data: hist.data?.disk_points, xt: tickDisk,
      series: (hist.data?.mounts ?? []).slice(0, 5).map((m, i) => ({ key: m, label: m, color: `var(--chart-${(i % 5) + 1})` })) },
    { key: "db", title: t("sysstats.g_database"), format: (n) => bytes(n, 0), area: true, series: [
      { key: "db_size", label: t("sysstats.s_db"), color: "var(--chart-5)" }] },
  ];

  return (
    <>
      <PageHead title={t("sysstats.title")} sub={l ? t("sysstats.sub_host", { host: l.hostname, version: l.version }) : t("sysstats.sub")} />
      {live.error && <ErrorText error={live.error} />}
      {stale && (
        <div className="callout warn" role="status">
          <AlertTriangle aria-hidden />
          <span>{t("sysstats.stale")}</span>
        </div>
      )}
      {!l ? <SkeletonTiles /> : (
        <div className="grid kpis">
          <div className="card kpi">
            <span className="label">{t("sysstats.k_cpu")}</span>
            <span className="value">{pctText(l.cpu)}</span>
            <Meter percent={l.cpu} label={t("sysstats.k_cpu")} />
            <span className="delta">{t("sysstats.k_cpu_sub", { cpus: l.cpus, iowait: pctText(l.iowait) })}</span>
          </div>
          <div className="card kpi">
            <span className="label">{t("sysstats.k_load")}</span>
            <span className="value">{l.load1.toFixed(2)}</span>
            <Meter percent={(l.load1 / Math.max(1, l.cpus)) * 100} label={t("sysstats.k_load")} />
            <span className="delta">{t("sysstats.k_load_sub", { load5: l.load5.toFixed(2), load15: l.load15.toFixed(2), cpus: l.cpus })}</span>
          </div>
          <div className="card kpi">
            <span className="label">{t("sysstats.k_memory")}</span>
            <span className="value">{pctText(l.mem_total ? (l.mem_used / l.mem_total) * 100 : null)}</span>
            <Meter percent={l.mem_total ? (l.mem_used / l.mem_total) * 100 : 0} label={t("sysstats.k_memory")} />
            <span className="delta">{t("sysstats.k_memory_sub", { used: bytes(l.mem_used), total: bytes(l.mem_total) })}
              {l.swap_total ? ` · ${t("sysstats.k_swap", { used: bytes(l.swap_used) })}` : ""}</span>
          </div>
          <div className="card kpi">
            <span className="label">{t("sysstats.k_uptime")}</span>
            <span className="value" style={{ fontSize: 22 }}>{duration(l.uptime, t)}</span>
            <span className="delta">{l.boot ? t("sysstats.k_boot", { at: formatDate(l.boot, i18n.language) }) : "–"}</span>
          </div>
        </div>
      )}

      {l && (
        <div className="grid kpis">
          <Link to="/trace?status=deferred" className="card kpi" style={{ color: "inherit", textDecoration: "none" }}>
            <span className="label">{t("sysstats.k_queue")}</span>
            <span className="value">{l.queue ? Object.values(l.queue).reduce((a, b) => a + b, 0).toLocaleString() : "–"}</span>
            <span className="delta">{l.queue ? t("sysstats.k_queue_sub", { active: l.queue.active ?? 0, deferred: l.queue.deferred ?? 0, hold: l.queue.hold ?? 0 }) : t("sysstats.queue_unknown")}</span>
            <span className="delta">{l.stuck ? <b style={{ color: "var(--warn)" }}>{t("sysstats.k_stuck", { count: l.stuck })}</b> : t("sysstats.k_no_stuck")}</span>
          </Link>
          <div className="card kpi">
            <span className="label">{t("sysstats.k_disk_io")}</span>
            <span className="value" style={{ fontSize: 22 }}>{rate((l.disk_read_bps ?? 0) + (l.disk_write_bps ?? 0))}</span>
            <span className="delta">{t("sysstats.k_disk_io_sub", { read: rate(l.disk_read_bps), write: rate(l.disk_write_bps), iops: Math.round(l.disk_iops ?? 0) })}</span>
            <span className="delta">{t("sysstats.k_busy", { busy: pctText(l.disk_busy) })}</span>
          </div>
          <div className="card kpi">
            <span className="label">{t("sysstats.k_database")}</span>
            <span className="value" style={{ fontSize: 22 }}>{bytes(l.database.size)}</span>
            <span className="delta">{t("sysstats.k_database_sub")}</span>
          </div>
          <div className="card kpi">
            <span className="label">{t("sysstats.k_services")}</span>
            <span className="value" style={{ display: "flex", alignItems: "center", gap: 8 }}>
              {l.services.down.length ? <OctagonAlert style={{ color: "var(--bad)" }} aria-hidden /> : <CircleCheck style={{ color: "var(--ok)" }} aria-hidden />}
              {l.services.total - l.services.down.length}/{l.services.total}
            </span>
            <span className="delta">{l.services.down.length ? t("sysstats.k_down", { list: l.services.down.join(", ") }) : t("sysstats.k_all_up")}</span>
          </div>
        </div>
      )}

      {l && (
        <div className="grid two">
          <Card title={<span style={{ display: "inline-flex", gap: 8, alignItems: "center" }}><HardDrive size={16} aria-hidden />{t("sysstats.disks")}</span>}>
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              {l.disks.map((d) => (
                <div key={d.mount} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
                    <b className="mono">{d.mount}</b>
                    <span className="muted num">{t("sysstats.disk_line", { used: bytes(d.used), total: bytes(d.total), free: bytes(d.free), pct: pctText(d.percent) })}</span>
                  </div>
                  <Meter percent={d.percent} label={d.mount} />
                  {d.inodes !== null && d.inodes > 50 && <span className="muted" style={{ fontSize: 12 }}>{t("sysstats.inodes", { pct: pctText(d.inodes) })}</span>}
                </div>
              ))}
              {!l.disks.length && <div className="empty">{t("sysstats.no_disks")}</div>}
            </div>
          </Card>
          <Card title={<span style={{ display: "inline-flex", gap: 8, alignItems: "center" }}><Database size={16} aria-hidden />{t("sysstats.tables")}</span>}>
            <BarList items={l.database.tables.map((x) => ({ name: x.name, count: x.size }))} color="var(--chart-5)" empty={t("sysstats.no_tables")}
              render={(n) => {
                const row = l.database.tables.find((x) => x.name === n)!;
                return <span><span className="mono">{n}</span> <span className="muted">· {t("sysstats.table_rows", { rows: row.rows.toLocaleString() })}</span></span>;
              }} format={(n) => bytes(n)} />
          </Card>
        </div>
      )}

      <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
        <h2 className="display" style={{ margin: 0, fontSize: 18 }}>{t("sysstats.history")}</h2>
        <div className="seg" role="group" aria-label={t("sysstats.period")}>
          {RANGES.map((r) => (
            <button key={r} type="button" aria-pressed={range === r} onClick={() => setRange(r)}>{t(`sysstats.range_${r}`)}</button>
          ))}
        </div>
      </div>
      {hist.error && <ErrorText error={hist.error} />}
      {!hist.data ? (
        <div className="grid two"><Card><Skeleton rows={6} cols={1} /></Card><Card><Skeleton rows={6} cols={1} /></Card></div>
      ) : !points.length ? (
        <Card><div className="empty">{t("sysstats.no_history")}</div></Card>
      ) : (
        <div className={`grid two${hist.isPlaceholderData ? " refetching" : ""}`}>
          {charts.map((c) => (
            <Card key={c.key} title={c.title}>
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {c.series.length > 1 && <Legend series={c.series} />}
                <LineChart data={c.data ?? points} series={c.series} label={c.title} format={c.format} max={c.max} area={c.area}
                  xLabel={(p) => fmtT(p.t, true)} xTick={c.xt ?? tick} />
              </div>
            </Card>
          ))}
        </div>
      )}
      <p className="muted" style={{ margin: 0, fontSize: 12 }}>
        {t("sysstats.note")} <Link to="/system/snmp">{t("nav.snmp")}</Link>
      </p>
    </>
  );
}
