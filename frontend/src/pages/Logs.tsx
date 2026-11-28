// System > Logs: errors and warnings of Mailfilter and the services it runs on
// (systemd journal). Filter by level, service and period, search, live tail, download.
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Download, Pause, Play, RefreshCw, Search } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Card, ErrorText, PageHead, Skeleton, formatDate } from "../components/ui";
import { api } from "../lib/api";

type Line = {
  cursor: string; usec: number; at: string | null; level: string; priority: number;
  unit: string; source: string; ident: string; pid: string; message: string;
};
type Page = { items: Line[]; more: boolean; limited: boolean; cursor: string };
type Meta = { sources: string[]; levels: string[]; periods: string[] };

const LEVELS = ["error", "warning", "notice", "info", "debug"] as const;
const PAGE = 300;
const KEEP = 3000; // lines kept in the browser while live tail runs
const LIVE_MS = 3000;

function useDebounced<T>(value: T, ms = 350): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return v;
}

function query(f: { source: string; level: string; since: string; q: string }, extra: Record<string, string | number> = {}) {
  const p = new URLSearchParams();
  if (f.source) p.append("source", f.source);
  p.set("level", f.level);
  p.set("since", f.since);
  if (f.q) p.set("q", f.q);
  for (const [k, v] of Object.entries(extra)) p.set(k, String(v));
  return `?${p.toString()}`;
}

function tone(priority: number): string {
  return priority <= 3 ? "s-bad" : priority === 4 ? "s-warn" : "s-mute";
}

export default function Logs() {
  const { t, i18n } = useTranslation();
  const [source, setSource] = useState("");
  const [level, setLevel] = useState<string>("warning");
  const [since, setSince] = useState("24h");
  const [q, setQ] = useState("");
  const dq = useDebounced(q.trim());
  const [live, setLive] = useState(false);
  const filters = { source, level, since, q: dq };

  const meta = useQuery({ queryKey: ["logs-meta"], queryFn: () => api.get<Meta>("/logs/sources") });
  const first = useQuery({
    queryKey: ["logs", filters],
    queryFn: () => api.get<Page>(`/logs${query(filters, { lines: PAGE })}`),
  });

  // Newest first. `extra` = live lines (on top) and older pages (at the bottom).
  const [newer, setNewer] = useState<Line[]>([]);
  const [older, setOlder] = useState<Line[]>([]);
  const [olderMore, setOlderMore] = useState<boolean | null>(null);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const cursor = useRef("");
  useEffect(() => {
    setNewer([]);
    setOlder([]);
    setOlderMore(null);
    cursor.current = first.data?.cursor ?? "";
  }, [first.data]);

  const base = first.data ? [...first.data.items].reverse() : [];
  const lines = [...newer, ...base, ...older];
  const more = olderMore ?? first.data?.more ?? false;

  const tick = useCallback(async () => {
    if (!cursor.current) {
      // Nothing yet in this filter: fetch the newest lines instead of tailing from a cursor.
      const r = await api.get<Page>(`/logs${query(filters, { lines: PAGE })}`);
      if (r.items.length) {
        cursor.current = r.cursor;
        setNewer((n) => [...[...r.items].reverse(), ...n].slice(0, KEEP));
      }
      return;
    }
    const r = await api.get<Page>(`/logs${query(filters, { lines: 1000, after: cursor.current })}`);
    if (r.items.length) {
      cursor.current = r.cursor;
      setNewer((n) => [...[...r.items].reverse(), ...n].slice(0, KEEP));
    }
  }, [source, level, since, dq]);

  useEffect(() => {
    if (!live || !first.data) return;
    let stop = false;
    const id = setInterval(() => { if (!stop && !document.hidden) tick().catch(() => undefined); }, LIVE_MS);
    return () => { stop = true; clearInterval(id); };
  }, [live, tick, first.data]);

  async function loadOlder() {
    const last = lines[lines.length - 1];
    if (!last) return;
    setLoadingOlder(true);
    try {
      const r = await api.get<Page>(`/logs${query(filters, { lines: PAGE, before: last.usec })}`);
      setOlder((o) => [...o, ...[...r.items].reverse()]);
      setOlderMore(r.more);
    } finally {
      setLoadingOlder(false);
    }
  }

  const downloadHref = `/api/logs/download${query(filters)}`;
  const counts = { error: lines.filter((l) => l.priority <= 3).length, warning: lines.filter((l) => l.priority === 4).length };

  return (
    <>
      <PageHead
        title={t("logs.title")}
        sub={t("logs.sub")}
        actions={
          <>
            <button className={`btn${live ? " primary" : ""}`} onClick={() => setLive(!live)} aria-pressed={live}>
              {live ? <Pause /> : <Play />} {live ? t("logs.live_on") : t("logs.live")}
            </button>
            <a className="btn" href={downloadHref} download>
              <Download /> {t("logs.download")}
            </a>
            <button className="btn" onClick={() => first.refetch()} disabled={first.isFetching}>
              <RefreshCw /> {t("common.refresh")}
            </button>
          </>
        }
      />
      {first.data?.limited && (
        <div className="callout warn" role="alert" style={{ marginBottom: 16 }}>
          <AlertTriangle aria-hidden /><span>{t("logs.limited")}</span>
        </div>
      )}
      <Card flush>
        <div className="filters">
          <label className="search">
            <Search aria-hidden />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("logs.search")} aria-label={t("logs.search")} />
          </label>
          <div className="seg" role="group" aria-label={t("logs.level")}>
            {LEVELS.map((l) => (
              <button key={l} aria-pressed={level === l} onClick={() => setLevel(l)} title={t(`logs.level_hint.${l}`)}>
                {t(`logs.levels.${l}`)}
              </button>
            ))}
          </div>
          <select className="select inline" value={source} onChange={(e) => setSource(e.target.value)} aria-label={t("logs.source")}>
            <option value="">{t("logs.all_sources")}</option>
            {(meta.data?.sources ?? []).map((s) => (
              <option key={s} value={s}>{t(`logs.sources.${s}`, { defaultValue: s })}</option>
            ))}
          </select>
          <select className="select inline" value={since} onChange={(e) => setSince(e.target.value)} aria-label={t("logs.period")}>
            {(meta.data?.periods ?? ["1h", "6h", "24h", "7d", "30d"]).map((p) => (
              <option key={p} value={p}>{t(`logs.periods.${p}`)}</option>
            ))}
          </select>
          {lines.length > 0 && (
            <span className="muted" style={{ marginLeft: "auto", fontSize: 12.5 }}>
              {t("logs.count", { count: lines.length, errors: counts.error, warnings: counts.warning })}
              {live && <span className="status s-ok" style={{ marginLeft: 8, paddingLeft: 9 }}>● {t("logs.live_badge")}</span>}
            </span>
          )}
        </div>
        {first.isLoading ? (
          <div className="card-body"><Skeleton rows={8} cols={3} /></div>
        ) : first.error ? (
          <div className="card-body"><ErrorText error={first.error} /></div>
        ) : lines.length === 0 ? (
          <div className="empty">{dq ? t("logs.empty_search") : t("logs.empty")}</div>
        ) : (
          <div className="logview" role="log" aria-live={live ? "polite" : "off"}>
            {lines.map((l) => (
              <div key={l.cursor} className={`logline p${Math.min(l.priority, 6)}`}>
                <span className="num lt">{l.at ? formatDate(l.at, i18n.language) : ""}</span>
                <span className={`status ${tone(l.priority)} lv`}>{t(`logs.level1.${l.priority <= 3 ? "error" : l.level}`, { defaultValue: l.level })}</span>
                <span className="tag ls" title={l.unit}>{t(`logs.sources.${l.source}`, { defaultValue: l.source || l.unit })}</span>
                <span className="mono lm">
                  {l.ident && <span className="muted">{l.ident}{l.pid ? `[${l.pid}]` : ""}: </span>}
                  {l.message}
                </span>
              </div>
            ))}
            {more && (
              <div style={{ padding: 12, textAlign: "center" }}>
                <button className="btn small" onClick={loadOlder} disabled={loadingOlder}>{t("logs.older")}</button>
              </div>
            )}
          </div>
        )}
      </Card>
    </>
  );
}
