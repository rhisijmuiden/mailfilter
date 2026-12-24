import type { TFunction } from "i18next";
// System > Scheduled tasks: application update, nightly OS package updates (apt upgrade)
// and a full system upgrade (apt dist-upgrade). mailfilterctl runs them as root on the
// schedule set here; every run gets a log and a status mail.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { LucideIcon } from "lucide-react";
import { AlertTriangle, CalendarClock, CheckCircle2, FileText, MailCheck, Package, PackageCheck, Pencil, Play, RefreshCw, RotateCcw, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { JobProgress } from "../components/JobProgress";
import { Card, Drawer, ErrorText, Field, PageHead, Skeleton, SkeletonTiles, formatDate, useToast } from "../components/ui";
import { api } from "../lib/api";
import { isActive, type Job } from "../lib/jobs";

type TaskName = "app_update" | "os_update" | "os_dist_upgrade";
type Frequency = "daily" | "weekly" | "monthly";
type Notify = "always" | "failure" | "never";
type TaskConfig = {
  enabled: boolean; frequency: Frequency; time: string; weekday: number; day: number; notify: Notify;
  backup?: boolean; autoremove?: boolean; reboot?: "never" | "if_required";
};
type Run = {
  task: TaskName; job: string; trigger: "schedule" | "manual"; by: string; started: string; finished: string | null;
  ok: boolean | null; message: string; count?: number | null; reboot_required?: boolean | null; mail?: string | null;
};
type Task = { name: TaskName; config: TaskConfig; next_run: string | null; last_run: Run | null; missed: string | null };
type Overview = {
  tasks: Task[]; runs: Run[]; running: Job | null; timezone: string; mail: { to: string[] };
  os: { reboot_required: boolean; upgradable: number | null; dist_upgradable: number | null };
};

const ICONS: Record<TaskName, LucideIcon> = { app_update: RefreshCw, os_update: PackageCheck, os_dist_upgrade: Package };

function weekdayName(i: number, lang: string) {
  // 2024-01-01 was a Monday; the helper counts 0 = Monday like Python.
  return new Date(2024, 0, 1 + i).toLocaleDateString(lang === "nl" ? "nl-NL" : "en-GB", { weekday: "long" });
}

function scheduleText(t: TFunction, c: TaskConfig, lang: string) {
  if (c.frequency === "weekly") return t("tasks.when_weekly", { day: weekdayName(c.weekday, lang), time: c.time });
  if (c.frequency === "monthly") return t("tasks.when_monthly", { day: c.day, time: c.time });
  return t("tasks.when_daily", { time: c.time });
}

function duration(a: string, b: string | null) {
  if (!b) return "";
  const s = Math.max(0, Math.round((new Date(b).getTime() - new Date(a).getTime()) / 1000));
  return s >= 60 ? `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s` : `${s}s`;
}

function RunStatus({ run }: { run: Run }) {
  const { t } = useTranslation();
  if (run.ok === null) return <span className="status s-info"><RotateCcw />{t("tasks.running")}</span>;
  return run.ok
    ? <span className="status s-ok"><CheckCircle2 />{t("tasks.ok")}</span>
    : <span className="status s-bad"><XCircle />{t("tasks.failed")}</span>;
}

export default function ScheduledTasks() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["tasks"], queryFn: () => api.get<Overview>("/system/tasks"), refetchInterval: 30_000 });
  const [jobId, setJobId] = useState<string | null>(null);
  const [editing, setEditing] = useState<Task | null>(null);
  const [logOf, setLogOf] = useState<Run | null>(null);
  const running = q.data?.running;
  useEffect(() => {
    if (running && isActive(running) && !jobId) setJobId(running.id);
  }, [running, jobId]);

  const runNow = useMutation({
    mutationFn: (name: TaskName) => api.post<Job>(`/system/tasks/${name}/run`),
    onSuccess: (job) => {
      setJobId(job.id);
      qc.invalidateQueries({ queryKey: ["tasks"] });
    },
  });
  const toggle = useMutation({
    mutationFn: (task: Task) => api.put(`/system/tasks/${task.name}`, { ...task.config, enabled: !task.config.enabled }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tasks"] }),
  });
  const onDone = () => {
    qc.invalidateQueries({ queryKey: ["tasks"] });
    qc.invalidateQueries({ queryKey: ["jobs"] });
  };

  const d = q.data;
  const busy = (!!running && isActive(running)) || runNow.isPending;
  const lang = i18n.language;
  const next = d?.tasks.filter((x) => x.next_run).sort((a, b) => (a.next_run! < b.next_run! ? -1 : 1))[0];
  const last = d?.runs[0];
  return (
    <>
      <PageHead title={t("tasks.title")} sub={t("tasks.sub")} />
      <ErrorText error={q.error || runNow.error || toggle.error} />
      {!d ? (
        q.isLoading && <SkeletonTiles count={4} />
      ) : (
        <div className="grid kpis" style={{ marginBottom: 16 }}>
          <div className="card kpi">
            <span className="label">{t("tasks.kpi_pending")}</span>
            <span className="value">{d.os.upgradable ?? "–"}</span>
            <span className="delta">
              {d.os.dist_upgradable != null && d.os.upgradable != null && d.os.dist_upgradable > d.os.upgradable
                ? t("tasks.kpi_pending_dist", { count: d.os.dist_upgradable - d.os.upgradable })
                : t("tasks.kpi_pending_d")}
            </span>
          </div>
          <div className="card kpi">
            <span className="label">{t("tasks.kpi_reboot")}</span>
            <span className="value" style={{ fontSize: 20 }}>{d.os.reboot_required ? t("tasks.reboot_yes") : t("tasks.reboot_no")}</span>
            <span className="delta">{d.os.reboot_required ? t("tasks.reboot_yes_d") : t("tasks.reboot_no_d")}</span>
          </div>
          <div className="card kpi">
            <span className="label">{t("tasks.kpi_next")}</span>
            <span className="value" style={{ fontSize: 20 }}>{next ? formatDate(next.next_run, lang) : t("tasks.none_planned")}</span>
            <span className="delta">{next ? t(`tasks.name.${next.name}`) : ""}</span>
          </div>
          <div className="card kpi">
            <span className="label">{t("tasks.kpi_last")}</span>
            <span className="value" style={{ fontSize: 20 }}>{last ? formatDate(last.started, lang) : t("common.never")}</span>
            <span className="delta">{last ? <RunStatus run={last} /> : ""}</span>
          </div>
        </div>
      )}

      {jobId && (
        <div style={{ marginBottom: 16 }}>
          <Card title={t("tasks.current")} right={!busy && <button className="btn small ghost" onClick={() => setJobId(null)}>{t("common.close")}</button>}>
            <JobProgress id={jobId} onDone={onDone} />
          </Card>
        </div>
      )}

      <div className="grid" style={{ marginBottom: 16, alignItems: "stretch", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 290px), 1fr))" }}>
        {d
          ? d.tasks.map((task) => {
              const Icon = ICONS[task.name];
              return (
                <div key={task.name} className="card" style={{ display: "flex", flexDirection: "column", gap: 12, padding: 18 }}>
                  <div style={{ display: "flex", alignItems: "flex-start", gap: 12 }}>
                    <span className="icon-tile" aria-hidden style={{ display: "grid", placeItems: "center", width: 38, height: 38, borderRadius: 10, background: "var(--accent-soft)", color: "var(--accent-text)", flex: "none" }}>
                      <Icon size={20} />
                    </span>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <b style={{ display: "block" }}>{t(`tasks.name.${task.name}`)}</b>
                      <span className="muted" style={{ fontSize: 13 }}>{t(`tasks.desc.${task.name}`)}</span>
                    </div>
                    <label className="switch">
                      <input type="checkbox" checked={task.config.enabled} disabled={toggle.isPending} onChange={() => toggle.mutate(task)} aria-label={t("tasks.enabled")} />
                      <span />
                    </label>
                  </div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 13 }}>
                    <span style={{ display: "flex", alignItems: "center", gap: 6 }}><CalendarClock size={14} style={{ flex: "none" }} />{scheduleText(t, task.config, lang)}</span>
                    <span className="muted" style={{ paddingLeft: 20 }}>
                      {task.config.enabled && task.next_run ? t("tasks.next", { when: formatDate(task.next_run, lang) }) : t("tasks.off")}
                    </span>
                    <span className="muted" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <MailCheck size={14} style={{ flex: "none" }} />{t(`tasks.notify_${task.config.notify}`)}
                    </span>
                  </div>
                  {task.last_run && (
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 13 }}>
                      <RunStatus run={task.last_run} />
                      <span className="muted">{formatDate(task.last_run.started, lang)}</span>
                    </div>
                  )}
                  {task.name === "os_dist_upgrade" && (
                    <div className="callout" style={{ fontSize: 12.5 }}>
                      <span>{t("tasks.dist_note")}</span>
                    </div>
                  )}
                  <div style={{ display: "flex", gap: 8, marginTop: "auto" }}>
                    <button className="btn small primary" disabled={busy} onClick={() => window.confirm(t("tasks.run_confirm", { name: t(`tasks.name.${task.name}`) })) && runNow.mutate(task.name)}>
                      <Play /> {t("tasks.run_now")}
                    </button>
                    <button className="btn small" onClick={() => setEditing(task)}>
                      <Pencil /> {t("common.edit")}
                    </button>
                  </div>
                </div>
              );
            })
          : [0, 1, 2].map((i) => <Card key={i}><Skeleton rows={3} cols={1} /></Card>)}
      </div>

      <div className="grid two" style={{ alignItems: "start" }}>
        <Card title={t("tasks.history")} flush>
          {!d ? (
            <Skeleton rows={5} cols={4} />
          ) : !d.runs.length ? (
            <div className="empty">{t("tasks.history_empty")}</div>
          ) : (
            <div className="tbl-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t("tasks.col_when")}</th>
                    <th>{t("tasks.col_task")}</th>
                    <th>{t("tasks.col_result")}</th>
                    <th>{t("tasks.col_mail")}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {d.runs.map((r) => (
                    <tr key={r.job}>
                      <td>
                        <div className="cell-main nowrap">{formatDate(r.started, lang)}</div>
                        <div className="cell-sub">
                          {r.trigger === "schedule" ? t("tasks.by_schedule") : r.by ? t("tasks.by_user", { user: r.by }) : t("tasks.by_hand")}
                          {r.finished && ` · ${duration(r.started, r.finished)}`}
                        </div>
                      </td>
                      <td>{t(`tasks.name.${r.task}`)}</td>
                      <td>
                        <RunStatus run={r} />
                        <div className="cell-sub">{r.message}</div>
                        {r.reboot_required && <div className="cell-sub" style={{ display: "flex", alignItems: "center", gap: 4 }}><AlertTriangle size={12} style={{ flex: "none" }} />{t("tasks.reboot_yes_d")}</div>}
                      </td>
                      <td className="nowrap">
                        <MailState state={r.mail} />
                      </td>
                      <td className="nowrap" style={{ textAlign: "right" }}>
                        <button className="btn small ghost" onClick={() => setLogOf(r)} title={t("tasks.log")}>
                          <FileText /> {t("tasks.log")}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
        <div className="grid" style={{ alignContent: "start" }}>
          {d && <MailCard to={d.mail.to} />}
          <Card title={t("tasks.about")}>
            <ul style={{ margin: 0, paddingLeft: 18, display: "flex", flexDirection: "column", gap: 6, fontSize: 13 }}>
              <li>{t("tasks.about_queue")}</li>
              <li>{t("tasks.about_catchup")}</li>
              <li>{t("tasks.about_security")}</li>
              {d && <li>{t("tasks.about_tz", { tz: d.timezone })}</li>}
            </ul>
          </Card>
        </div>
      </div>

      {editing && <EditDrawer task={editing} onClose={() => setEditing(null)} />}
      {logOf && <LogDrawer run={logOf} onClose={() => setLogOf(null)} />}
    </>
  );
}

function MailState({ state }: { state?: string | null }) {
  const { t } = useTranslation();
  if (!state) return <span className="muted">–</span>;
  if (state === "ok") return <span className="status s-ok"><MailCheck />{t("tasks.mail_sent")}</span>;
  if (state === "skipped") return <span className="muted">{t("tasks.mail_skipped")}</span>;
  return <span className="status s-bad" title={state}><XCircle />{t("tasks.mail_failed")}</span>;
}

function EditDrawer({ task, onClose }: { task: Task; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const toast = useToast();
  const [f, setF] = useState<TaskConfig>(task.config);
  const set = <K extends keyof TaskConfig>(k: K, v: TaskConfig[K]) => setF((x) => ({ ...x, [k]: v }));
  const save = useMutation({
    mutationFn: () => api.put(`/system/tasks/${task.name}`, f, { quiet: true }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["tasks"] });
      toast(t("common.saved"), "success");
      onClose();
    },
  });
  return (
    <Drawer
      title={t(`tasks.name.${task.name}`)}
      sub={t(`tasks.desc.${task.name}`)}
      onClose={onClose}
      footer={
        <>
          <button className="btn primary" disabled={save.isPending} onClick={() => save.mutate()}>{t("common.save")}</button>
          <button className="btn ghost" onClick={onClose}>{t("common.cancel")}</button>
        </>
      }
    >
      <ErrorText error={save.error} />
      <div className="setting" style={{ paddingTop: 0 }}>
        <div className="txt">
          <b>{t("tasks.enabled")}</b>
          <span>{t("tasks.enabled_d")}</span>
        </div>
        <label className="switch">
          <input type="checkbox" checked={f.enabled} onChange={(e) => set("enabled", e.target.checked)} aria-label={t("tasks.enabled")} />
          <span />
        </label>
      </div>
      <div className="form-grid">
        <Field label={t("tasks.frequency")}>
          <select className="select" value={f.frequency} onChange={(e) => set("frequency", e.target.value as Frequency)}>
            {(["daily", "weekly", "monthly"] as Frequency[]).map((x) => <option key={x} value={x}>{t(`tasks.freq_${x}`)}</option>)}
          </select>
        </Field>
        <Field label={t("tasks.time")}>
          <input className="input" type="time" required value={f.time} onChange={(e) => set("time", e.target.value)} />
        </Field>
        {f.frequency === "weekly" && (
          <Field label={t("tasks.weekday")} full>
            <select className="select" value={f.weekday} onChange={(e) => set("weekday", +e.target.value)}>
              {[0, 1, 2, 3, 4, 5, 6].map((i) => <option key={i} value={i}>{weekdayName(i, i18n.language)}</option>)}
            </select>
          </Field>
        )}
        {f.frequency === "monthly" && (
          <Field label={t("tasks.day")} hint={t("tasks.day_hint")} full>
            <input className="input" type="number" min={1} max={28} value={f.day} onChange={(e) => set("day", +e.target.value)} />
          </Field>
        )}
        <Field label={t("tasks.notify")} hint={t("tasks.notify_hint")} full>
          <select className="select" value={f.notify} onChange={(e) => set("notify", e.target.value as Notify)}>
            {(["always", "failure", "never"] as Notify[]).map((x) => <option key={x} value={x}>{t(`tasks.notify_${x}`)}</option>)}
          </select>
        </Field>
        {f.reboot !== undefined && (
          <Field label={t("tasks.reboot")} hint={t("tasks.reboot_hint")} full>
            <select className="select" value={f.reboot} onChange={(e) => set("reboot", e.target.value as TaskConfig["reboot"])}>
              <option value="never">{t("tasks.reboot_never")}</option>
              <option value="if_required">{t("tasks.reboot_if_required")}</option>
            </select>
          </Field>
        )}
      </div>
      {f.backup !== undefined && (
        <label className="check">
          <input type="checkbox" checked={f.backup} onChange={(e) => set("backup", e.target.checked)} />
          <span><b>{t("tasks.backup")}</b> <span className="muted">{t("tasks.backup_d")}</span></span>
        </label>
      )}
      {f.autoremove !== undefined && (
        <label className="check">
          <input type="checkbox" checked={f.autoremove} onChange={(e) => set("autoremove", e.target.checked)} />
          <span><b>{t("tasks.autoremove")}</b> <span className="muted">{t("tasks.autoremove_d")}</span></span>
        </label>
      )}
      {task.name === "app_update" && <div className="callout"><span>{t("tasks.app_note")}</span></div>}
    </Drawer>
  );
}

function LogDrawer({ run, onClose }: { run: Run; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const q = useQuery({ queryKey: ["job-log", run.job], queryFn: () => api.get<{ log: string }>(`/system/jobs/${run.job}/log`), retry: false });
  return (
    <Drawer title={t(`tasks.name.${run.task}`)} sub={`${formatDate(run.started, i18n.language)} · ${run.job}`} onClose={onClose}>
      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <RunStatus run={run} />
        <span className="muted" style={{ fontSize: 13 }}>{run.message}</span>
      </div>
      {q.isLoading ? <Skeleton rows={6} cols={1} /> : q.error ? <div className="empty">{t("tasks.log_gone")}</div> : (
        <pre className="log" style={{ maxHeight: "65vh", overflow: "auto", whiteSpace: "pre-wrap" }}>{q.data?.log || t("tasks.log_gone")}</pre>
      )}
    </Drawer>
  );
}

function MailCard({ to }: { to: string[] }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const toast = useToast();
  const [text, setText] = useState(to.join("\n"));
  useEffect(() => setText(to.join("\n")), [to]);
  const save = useMutation({
    mutationFn: () => api.put("/system/tasks/mail", { to: text.split(/[\s,;]+/).filter(Boolean) }, { quiet: true }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["tasks"] });
      toast(t("common.saved"), "success");
    },
  });
  return (
    <Card title={t("tasks.mail_title")}>
      <form
        style={{ display: "flex", flexDirection: "column", gap: 10 }}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <ErrorText error={save.error} />
        <Field label={t("tasks.mail_to")} hint={t("tasks.mail_to_hint")}>
          <textarea className="input" rows={3} value={text} onChange={(e) => setText(e.target.value)} placeholder="beheer@example.nl" />
        </Field>
        <div>
          <button className="btn primary" disabled={save.isPending}>{t("common.save")}</button>
        </div>
      </form>
    </Card>
  );
}
