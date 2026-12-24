import type { TFunction } from "i18next";
// Live progress of an update, backup or restore, as a timeline of steps.
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { isActive, useJob, type Job, type JobStep } from "../lib/jobs";
import { api } from "../lib/api";

// Installer steps (the setup's install job) are translated by their English title.
export const installSlug = (title: string) => title.toLowerCase().replace(/\(.*?\)/g, "").replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");

export function stepText(t: TFunction, s: JobStep) {
  if (!s.key) return s.text;
  if (s.key === "install") return t(`install_steps.${installSlug(s.params?.title ?? s.text)}`, { defaultValue: s.text });
  const params = { ...(s.params ?? {}) } as Record<string, unknown>;
  if (params.type) params.type = t(`backups.type_${params.type}`);
  if (params.channel) params.channel = t(`info.${params.channel}`);
  return t(`jobs.steps.${s.key}`, { ...params, defaultValue: s.text });
}

// liveLog: show the log while the job runs (the setup's install), refreshed every few seconds.
export function JobProgress({ id, onDone, liveLog }: { id: string; onDone?: (job: Job) => void; liveLog?: boolean }) {
  const { t, i18n } = useTranslation();
  const q = useJob(id);
  const job = q.data;
  const [log, setLog] = useState<string | null>(null);
  const [follow, setFollow] = useState(!!liveLog);
  const logRef = useRef<HTMLPreElement | null>(null);
  const active = isActive(job) || !job;
  useEffect(() => {
    if (!follow) return;
    let stop = false;
    const load = async () => {
      try {
        const r = await api.get<{ log: string }>(`/system/jobs/${id}/log`);
        if (!stop) setLog(r.log);
      } catch { /* the web interface restarts during an install: try again */ }
    };
    void load();
    const timer = active ? window.setInterval(load, 2500) : undefined;
    return () => { stop = true; if (timer) window.clearInterval(timer); };
  }, [follow, active, id]);
  useEffect(() => {
    const el = logRef.current;
    if (el && follow) el.scrollTop = el.scrollHeight;
  }, [log, follow]);
  const reported = useRef(false);
  useEffect(() => {
    if (job && !isActive(job) && !reported.current) {
      reported.current = true;
      onDone?.(job);
    }
  }, [job, onDone]);
  const steps = job?.steps ?? [];
  const reconnecting = q.isError || (q.failureCount > 0 && isActive(job));
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {isActive(job) || !job ? <div className="progress indeterminate" aria-label={t("jobs.running")}><i /></div> : null}
      {reconnecting && (
        <div className="callout">
          <span>{t("jobs.reconnecting")}</span>
        </div>
      )}
      <ol className="timeline">
        {steps.map((s, i) => {
          const last = i === steps.length - 1;
          const cls = !last || job?.state === "done" ? (s.warnings?.length ? " w" : "") : job?.state === "failed" ? " b" : " n";
          return (
            <li key={i}>
              <span className="t">{new Date(s.at).toLocaleTimeString(i18n.language === "nl" ? "nl-NL" : "en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span>
              <span className={`m${cls}`} />
              <div className="d">
                <b>{stepText(t, s)}</b>
                {s.detail && <div className="muted" style={{ fontSize: 12.5 }}>{s.detail}</div>}
                {s.warnings?.map((w, j) => <div key={j} style={{ fontSize: 12.5, color: "var(--warn-ink, var(--warn))" }}>! {w}</div>)}
              </div>
            </li>
          );
        })}
      </ol>
      {job?.state === "done" && (
        <div className="callout">
          <span>{t(`jobs.done_${job.kind}`)}</span>
        </div>
      )}
      {job?.state === "failed" && (
        <div className="callout warn" role="alert">
          <span>
            <b>{t(`jobs.failed_${job.kind}`)}</b>
            <br />
            <span className="mono" style={{ fontSize: 12 }}>{job.message}</span>
          </span>
        </div>
      )}
      {(liveLog || (job && !isActive(job))) && (
        <div>
          <button
            className="btn small ghost"
            type="button"
            onClick={async () => {
              if (liveLog) { setFollow(!follow); if (follow) setLog(null); return; }
              setLog(log === null ? (await api.get<{ log: string }>(`/system/jobs/${id}/log`)).log : null);
            }}
          >
            {log === null ? t("jobs.show_log") : t("jobs.hide_log")}
          </button>
          {log !== null && <pre ref={logRef} className="log" style={{ marginTop: 8, maxHeight: liveLog ? 360 : 280, overflow: "auto" }}>{log || "—"}</pre>}
        </div>
      )}
    </div>
  );
}
