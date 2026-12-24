// System > Firewall: which services are open, who may reach them, own rules, a block list
// and automatic bans after failed logins. Ports of mail listeners, the web interface, SSH and
// modules such as SNMP are found on the server, so nothing is entered twice.
// A change is undone by itself after a few minutes unless it is confirmed here.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { LucideIcon } from "lucide-react";
import { Activity, AlertTriangle, Ban, BrickWall, CheckCircle2, Globe, Inbox, KeyRound, Network, Plus, Puzzle, Save, Send, Shield, ShieldBan, Terminal, Timer, Trash2, Undo2 } from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { DataTable, type Column } from "../components/DataTable";
import { JobProgress } from "../components/JobProgress";
import { Card, ErrorText, Field, Modal, PageHead, Skeleton, formatDate } from "../components/ui";
import { ApiError, api } from "../lib/api";
import type { Job } from "../lib/jobs";

type Mode = "open" | "management" | "custom" | "closed";
type SvcMode = Mode | "auto";
type Jail = { enabled: boolean; maxretry: number; findtime: number; bantime: number };
type Rule = { id: string; label: string; ports: string[]; mode: Mode; sources: string[]; enabled: boolean };
type Blocked = { net: string; comment: string; added: string };
type Config = {
  version: number;
  management: string[];
  services: Record<string, { mode: SvcMode; sources: string[] }>;
  custom: Rule[];
  blocked: Blocked[];
  ping: boolean;
  log_drops: boolean;
  autoban: { enabled: boolean; increment: boolean; maxtime: number; ignore: string[]; jails: Record<JailKey, Jail> };
};
type Service = {
  key: string; kind: "mail" | "relay" | "web" | "admin" | "module"; label: string; ports: string[];
  mode: SvcMode; sources: string[]; default: SvcMode; auto: boolean; locked: string | null; note: string | null;
  recommended: SvcMode; effective: { mode: Mode; sources: string[] };
};
type State = {
  config: Config; services: Service[]; web_mode: string; relay_networks: string[]; client_ip: string | null;
  pending: { deadline: string; client_ip?: string } | null; configured: boolean;
  status: { nftables: boolean | null; fail2ban: boolean | null; fail2ban_installed: boolean; crowdsec: boolean | null };
};
type BanRow = { ip: string; source: "fail2ban" | "crowdsec"; reason: string; banned_at: string | null; expires: string | null; duration?: string };
type JailKey = "web" | "smtp_auth" | "ssh";
type Tab = "services" | "rules" | "blocked" | "autoban" | "bans";

const JAILS: JailKey[] = ["web", "smtp_auth", "ssh"];
const MODES: Mode[] = ["open", "management", "custom", "closed"];
const KIND_ICON: Record<Service["kind"], LucideIcon> = { mail: Inbox, relay: Send, web: Globe, admin: Terminal, module: Puzzle };
const lines = (s: string) => s.split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean);
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));

// i18n key of a service: built-ins and SNMP have their own text, the rest share one per kind.
function svcKey(s: Service): string {
  if (["smtp", "submission", "web", "setup_wizard", "ssh", "mailtrap_imap", "snmp"].includes(s.key)) return s.key;
  return s.kind === "relay" ? "relay" : "module";
}

export default function Firewall() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["firewall"], queryFn: () => api.get<State>("/firewall") });
  const [cfg, setCfg] = useState<Config | null>(null);
  const [tab, setTab] = useState<Tab>("services");
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [lockout, setLockout] = useState<string | null>(null);
  useEffect(() => { if (q.data && !cfg) setCfg(clone(q.data.config)); }, [q.data, cfg]);

  const save = useMutation({
    mutationFn: (accept: boolean) => api.put<Job>("/firewall", { config: cfg, accept_lockout: accept }, { quiet: true }),
    onSuccess: (j) => { setLockout(null); setJob(j.state === "done" || j.state === "failed" ? j : null); setJobId(j.id); },
    onError: (e) => { if (e instanceof ApiError && e.code === "firewall_lockout") setLockout(e.info?.ip ?? "?"); },
  });
  // Start again from what the server has now (after a change, a confirm or an undo).
  const reload = () => qc.invalidateQueries({ queryKey: ["firewall"] }).then(() => setCfg(null));
  const afterJob = (j: Job) => { setJob(j); reload(); };
  const confirm = useMutation({
    mutationFn: () => api.post("/firewall/confirm"),
    onSuccess: () => { setJobId(null); setJob(null); reload(); },
  });
  const rollback = useMutation({
    mutationFn: () => api.post<Job>("/firewall/rollback"),
    onSuccess: (j) => { setJob(j.state === "done" || j.state === "failed" ? j : null); setJobId(j.id); },
  });

  if (q.isLoading || !cfg || !q.data) {
    return (<><PageHead title={t("fw.title")} sub={t("fw.sub")} />{q.error ? <ErrorText error={q.error} /> : <Card><Skeleton rows={6} /></Card>}</>);
  }
  const d = q.data;
  const dirty = JSON.stringify(cfg) !== JSON.stringify(d.config) || !d.configured;
  const set = (patch: Partial<Config>) => setCfg({ ...cfg, ...patch });

  return (
    <>
      <PageHead title={t("fw.title")} sub={t("fw.sub")} />
      <StatusBar d={d} />
      {d.pending && !jobId && (
        <Pending deadline={d.pending.deadline} onKeep={() => confirm.mutate()} onUndo={() => rollback.mutate()} busy={confirm.isPending || rollback.isPending} />
      )}
      <ErrorText error={confirm.error || rollback.error} />

      <Card flush>
        <div className="tabs" role="tablist">
          {(["services", "rules", "blocked", "autoban", "bans"] as Tab[]).map((k) => (
            <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)}>
              {t(`fw.tab.${k}`)}
              {k === "rules" && cfg.custom.length > 0 && <span className="tag" style={{ marginLeft: 6 }}>{cfg.custom.length}</span>}
              {k === "blocked" && cfg.blocked.length > 0 && <span className="tag" style={{ marginLeft: 6 }}>{cfg.blocked.length}</span>}
            </button>
          ))}
        </div>
        <div style={{ padding: 18 }}>
          {tab === "services" && <Services d={d} cfg={cfg} set={set} />}
          {tab === "rules" && <Rules cfg={cfg} set={set} />}
          {tab === "blocked" && <BlockList cfg={cfg} set={set} lang={i18n.language} />}
          {tab === "autoban" && <AutoBan cfg={cfg} set={set} d={d} />}
          {tab === "bans" && <Bans d={d} onBlock={(ip) => { set({ blocked: [...cfg.blocked, { net: ip, comment: t("fw.blocked.from_ban"), added: new Date().toISOString() }] }); setTab("blocked"); }} />}
        </div>
      </Card>

      <Card title={t("fw.rescue_title")}>
        <div style={{ display: "flex", gap: 12, alignItems: "flex-start" }}>
          <Terminal aria-hidden style={{ width: 18, height: 18, flex: "none", marginTop: 2, color: "var(--ink-muted)" }} />
          <div style={{ minWidth: 0 }}>
            <p style={{ marginTop: 0 }}>{t("fw.rescue")}</p>
            <code className="mono" style={{ display: "block", padding: "10px 12px", background: "var(--surface-sunk)", borderRadius: "var(--r-sm)", overflowX: "auto", whiteSpace: "nowrap" }}>
              sudo mailfilterctl firewall reset
            </code>
          </div>
        </div>
      </Card>

      {dirty && tab !== "bans" && (
        <div className="savebar" style={{ position: "sticky", bottom: 12, zIndex: 5, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", padding: "12px 16px", background: "var(--surface-raised)", border: "1px solid var(--line)", borderRadius: "var(--r-md, 12px)", boxShadow: "0 6px 24px rgba(0,0,0,.12)" }}>
          <span style={{ flex: 1, minWidth: 200 }}>{d.configured ? t("fw.unsaved") : t("fw.first_save")}</span>
          <button className="btn" type="button" onClick={() => setCfg(clone(d.config))} disabled={!d.configured}>{t("common.cancel")}</button>
          <button className="btn primary" type="button" disabled={save.isPending} onClick={() => { setJob(null); save.mutate(false); }}><Save /> {t("fw.save")}</button>
        </div>
      )}
      {save.error && !lockout && <ErrorText error={save.error} />}

      {lockout && (
        <Modal title={t("fw.lockout_title")} onClose={() => setLockout(null)} icon={<AlertTriangle />}>
          <p style={{ margin: 0 }}>{t("fw.lockout", { ip: lockout })}</p>
          <div className="callout warn"><AlertTriangle aria-hidden /><div>{t("fw.lockout_hint")}</div></div>
          <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", flexWrap: "wrap" }}>
            <button className="btn" type="button" onClick={() => setLockout(null)}>{t("fw.lockout_back")}</button>
            <button className="btn danger" type="button" disabled={save.isPending} onClick={() => save.mutate(true)}>{t("fw.lockout_anyway")}</button>
          </div>
        </Modal>
      )}

      {jobId && (
        <Modal title={t("fw.applying")} onClose={() => { if (job) { setJobId(null); setJob(null); reload(); } }} icon={<BrickWall />}>
          <JobProgress id={jobId} onDone={afterJob} />
          {job?.state === "done" && job.kind === "firewall" && (
            <>
              <div className="callout"><Timer aria-hidden /><div>{t("fw.check_access")}</div></div>
              {Array.isArray((job.result as { warnings?: string[] } | null)?.warnings) && ((job.result as { warnings: string[] }).warnings).map((w) => (
                <div className="callout warn" key={w}><AlertTriangle aria-hidden /><div>{w}</div></div>
              ))}
              <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", flexWrap: "wrap" }}>
                <button className="btn" type="button" disabled={rollback.isPending} onClick={() => rollback.mutate()}><Undo2 /> {t("fw.undo")}</button>
                <button className="btn primary" type="button" disabled={confirm.isPending} onClick={() => confirm.mutate()}><CheckCircle2 /> {t("fw.keep")}</button>
              </div>
            </>
          )}
          {job?.state === "done" && job.kind === "firewall_rollback" && (
            <div className="callout ok"><Undo2 aria-hidden /><div>{t("fw.rolled_back")}</div></div>
          )}
        </Modal>
      )}
    </>
  );
}

function StatusBar({ d }: { d: State }) {
  const { t } = useTranslation();
  const item = (on: boolean | null, label: string, Icon: LucideIcon) => (
    <span className="tag" style={{ display: "inline-flex", alignItems: "center", gap: 6, color: on === false ? "var(--bad)" : on ? "var(--ok)" : undefined }}>
      <Icon aria-hidden style={{ width: 13, height: 13 }} /> {label}: {t(on === null ? "fw.status.unknown" : on ? "fw.status.on" : "fw.status.off")}
    </span>
  );
  return (
    <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 14, alignItems: "center" }}>
      {item(d.status.nftables, t("fw.status.firewall"), BrickWall)}
      {item(d.status.fail2ban_installed ? d.status.fail2ban : false, t("fw.status.autoban"), ShieldBan)}
      {d.status.crowdsec !== false && item(d.status.crowdsec, "CrowdSec", Shield)}
      {d.client_ip && <span className="muted" style={{ fontSize: 12.5 }}>{t("fw.your_ip")} <span className="mono">{d.client_ip}</span></span>}
      {!d.status.fail2ban_installed && <div className="callout warn" style={{ flexBasis: "100%" }}><AlertTriangle aria-hidden /><div>{t("fw.no_fail2ban")}</div></div>}
    </div>
  );
}

function Pending({ deadline, onKeep, onUndo, busy }: { deadline: string; onKeep: () => void; onUndo: () => void; busy: boolean }) {
  const { t } = useTranslation();
  const [left, setLeft] = useState(() => Math.max(0, Math.round((Date.parse(deadline) - Date.now()) / 1000)));
  useEffect(() => {
    const i = setInterval(() => setLeft(Math.max(0, Math.round((Date.parse(deadline) - Date.now()) / 1000))), 1000);
    return () => clearInterval(i);
  }, [deadline]);
  const mm = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
  return (
    <div className="callout warn" style={{ marginBottom: 14, alignItems: "center" }}>
      <Timer aria-hidden />
      <div style={{ flex: 1 }}>
        <b>{left > 0 ? t("fw.pending", { time: mm }) : t("fw.pending_now")}</b>
        <div style={{ fontSize: 13 }}>{t("fw.pending_hint")}</div>
      </div>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <button className="btn" type="button" onClick={onUndo} disabled={busy}><Undo2 /> {t("fw.undo")}</button>
        <button className="btn primary" type="button" onClick={onKeep} disabled={busy || left === 0}><CheckCircle2 /> {t("fw.keep")}</button>
      </div>
    </div>
  );
}

function Sources({ value, onChange, placeholder }: { value: string[]; onChange: (v: string[]) => void; placeholder?: string }) {
  const [text, setText] = useState(value.join("\n"));
  useEffect(() => { if (lines(text).join("\n") !== value.join("\n")) setText(value.join("\n")); }, [value]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <textarea className="input mono" rows={Math.min(6, Math.max(2, value.length + 1))} value={text} placeholder={placeholder ?? "192.0.2.10\n2001:db8::/48"}
      onChange={(e) => { setText(e.target.value); onChange(lines(e.target.value)); }} />
  );
}

function ModePicker({ value, onChange, auto, label }: { value: SvcMode; onChange: (m: SvcMode) => void; auto: boolean; label: string }) {
  const { t } = useTranslation();
  const options: SvcMode[] = auto ? ["auto", ...MODES] : MODES;
  return (
    <div className="seg" role="group" aria-label={label} style={{ flexWrap: "wrap" }}>
      {options.map((m) => (
        <button key={m} type="button" aria-pressed={value === m} onClick={() => onChange(m)}>{t(`fw.mode.${m}`)}</button>
      ))}
    </div>
  );
}

function Services({ d, cfg, set }: { d: State; cfg: Config; set: (p: Partial<Config>) => void }) {
  const { t } = useTranslation();
  const setSvc = (key: string, patch: Partial<{ mode: SvcMode; sources: string[] }>) => {
    const cur = cfg.services[key] ?? { mode: (d.services.find((s) => s.key === key)?.default ?? "open") as SvcMode, sources: [] };
    set({ services: { ...cfg.services, [key]: { ...cur, ...patch } } });
  };
  const mgmtUsed = d.services.some((s) => (cfg.services[s.key]?.mode ?? s.mode) === "management");
  return (
    <div className="grid" style={{ gap: 18 }}>
      <div>
        <SectionHead icon={Network}>{t("fw.mgmt")}</SectionHead>
        <p className="muted" style={{ margin: "0 0 8px", fontSize: 13 }}>{t("fw.mgmt_hint")}</p>
        <Sources value={cfg.management} onChange={(v) => set({ management: v })} placeholder={"198.51.100.0/24\n2001:db8:100::/48"} />
        {mgmtUsed && cfg.management.length === 0 && <div className="callout warn" style={{ marginTop: 8 }}><AlertTriangle aria-hidden /><div>{t("fw.mgmt_empty")}</div></div>}
      </div>

      <div>
        <SectionHead icon={BrickWall}>{t("fw.services")}</SectionHead>
        <p className="muted" style={{ margin: "0 0 4px", fontSize: 13 }}>{t("fw.services_hint")}</p>
        {d.services.map((s) => {
          const Icon = KIND_ICON[s.kind];
          const k = svcKey(s);
          const own = cfg.services[s.key];
          const mode: SvcMode = s.locked ? "auto" : own?.mode ?? (s.auto ? "auto" : s.default);
          const sources = own?.sources ?? [];
          return (
            <div className="setting" key={s.key} style={{ alignItems: "flex-start", flexWrap: "wrap" }}>
              <span className="mod-ico" aria-hidden><Icon /></span>
              <div className="txt" style={{ minWidth: 220 }}>
                <b>{t(`fw.svc.${k}.title`, { defaultValue: s.label, label: s.label })}</b>
                <span>{t(`fw.svc.${k}.desc`, { label: s.label })}</span>
                <div className="mod-tags" style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6 }}>
                  {s.ports.map((p) => <span key={p} className="tag mono">{p}</span>)}
                  {s.recommended !== "auto" && <span className="tag lucht">{t("fw.recommended", { mode: t(`fw.mode.${s.recommended}`) })}</span>}
                  {s.kind === "relay" && <span className="tag">{t("fw.auto_added")}</span>}
                  {s.kind === "module" && <span className="tag">{t("fw.auto_module")}</span>}
                </div>
                {mode === "auto" && (
                  <div className="muted" style={{ fontSize: 12.5, marginTop: 6 }}>
                    {t(`fw.auto_is.${s.effective.mode}`, { list: s.effective.sources.join(", ") })}
                  </div>
                )}
                {s.locked === "proxy" && <div className="callout" style={{ marginTop: 8 }}><Globe aria-hidden /><div>{t("fw.web_proxy_locked")}</div></div>}
                {s.locked === "wizard" && <div className="callout" style={{ marginTop: 8 }}><Globe aria-hidden /><div>{t("fw.wizard_private_locked")}</div></div>}
                {s.key === "web" && s.note === "public" && mode !== "auto" && mode !== "open" && (
                  <div className="callout warn" style={{ marginTop: 8 }}><AlertTriangle aria-hidden /><div>{t("fw.web_public_warn")}</div></div>
                )}
                {(s.key === "smtp" || s.key === "submission") && mode === "closed" && (
                  <div className="callout warn" style={{ marginTop: 8 }}><AlertTriangle aria-hidden /><div>{t(`fw.closed_warn.${s.key}`)}</div></div>
                )}
                {s.key === "ssh" && (mode === "open" || (mode === "auto" && s.effective.mode === "open")) && (
                  <div className="callout" style={{ marginTop: 8 }}><ShieldBan aria-hidden /><div>{t("fw.ssh_open_note")}</div></div>
                )}
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 8, minWidth: 0, flex: "1 1 320px", maxWidth: 520 }}>
                {!s.locked && <ModePicker value={mode} auto={s.auto} label={t(`fw.svc.${k}.title`, { defaultValue: s.label, label: s.label })} onChange={(m) => setSvc(s.key, { mode: m })} />}
                {mode === "custom" && <Sources value={sources} onChange={(v) => setSvc(s.key, { sources: v })} />}
              </div>
            </div>
          );
        })}
      </div>

      <div>
        <SectionHead icon={Activity}>{t("fw.general")}</SectionHead>
        <Toggle on={cfg.ping} onChange={(v) => set({ ping: v })} title={t("fw.ping")} desc={t("fw.ping_d")} icon={Activity} />
        <Toggle on={cfg.log_drops} onChange={(v) => set({ log_drops: v })} title={t("fw.log_drops")} desc={t("fw.log_drops_d")} icon={BrickWall} />
      </div>
    </div>
  );
}

function SectionHead({ icon: Icon, children }: { icon: LucideIcon; children: ReactNode }) {
  return (
    <h3 style={{ margin: "0 0 4px", display: "flex", alignItems: "center", gap: 8, fontSize: 15, fontWeight: 700 }}>
      <Icon aria-hidden style={{ width: 17, height: 17, flex: "none", color: "var(--accent)" }} />{children}
    </h3>
  );
}

function Toggle({ on, onChange, title, desc, icon: Icon }: { on: boolean; onChange: (v: boolean) => void; title: string; desc: string; icon?: LucideIcon }) {
  return (
    <div className="setting">
      {Icon && <span className="mod-ico" aria-hidden><Icon /></span>}
      <div className="txt"><b>{title}</b><span>{desc}</span></div>
      <label className="switch">
        <input type="checkbox" checked={on} onChange={(e) => onChange(e.target.checked)} aria-label={title} />
        <span />
      </label>
    </div>
  );
}

function Rules({ cfg, set }: { cfg: Config; set: (p: Partial<Config>) => void }) {
  const { t } = useTranslation();
  const update = (i: number, patch: Partial<Rule>) => set({ custom: cfg.custom.map((r, j) => (j === i ? { ...r, ...patch } : r)) });
  const add = () => {
    let n = cfg.custom.length + 1;
    while (cfg.custom.some((r) => r.id === `r${n}`)) n++;
    set({ custom: [...cfg.custom, { id: `r${n}`, label: "", ports: [], mode: "management", sources: [], enabled: true }] });
  };
  return (
    <div className="grid" style={{ gap: 14 }}>
      <p className="muted" style={{ margin: 0, fontSize: 13 }}>{t("fw.rules.hint")}</p>
      {cfg.custom.length === 0 && <div className="callout"><Plus aria-hidden /><div>{t("fw.rules.empty")}</div></div>}
      {cfg.custom.map((r, i) => (
        <div key={r.id} style={{ border: "1px solid var(--line)", borderRadius: "var(--r-sm)", padding: 14, display: "grid", gap: 10 }}>
          <div className="grid" style={{ gridTemplateColumns: "minmax(0,2fr) minmax(0,1.4fr) auto", alignItems: "end", gap: 10 }}>
            <Field label={t("fw.rules.label")}>
              <input className="input" value={r.label} maxLength={80} onChange={(e) => update(i, { label: e.target.value })} placeholder={t("fw.rules.label_ph")} />
            </Field>
            <Field label={t("fw.rules.ports")} hint={t("fw.rules.ports_hint")}>
              <input className="input mono" defaultValue={r.ports.join(", ")} onChange={(e) => update(i, { ports: lines(e.target.value) })} placeholder="9100/tcp, 161/udp" />
            </Field>
            <div style={{ display: "flex", gap: 8, alignItems: "center", paddingBottom: 4 }}>
              <label className="switch" title={t("fw.rules.enabled")}>
                <input type="checkbox" checked={r.enabled} onChange={(e) => update(i, { enabled: e.target.checked })} aria-label={t("fw.rules.enabled")} />
                <span />
              </label>
              <button className="btn ghost" type="button" aria-label={t("common.delete")} title={t("common.delete")} onClick={() => set({ custom: cfg.custom.filter((_, j) => j !== i) })}><Trash2 /></button>
            </div>
          </div>
          <ModePicker value={r.mode} auto={false} label={t("fw.rules.who")} onChange={(m) => update(i, { mode: m as Mode })} />
          {r.mode === "custom" && <Sources value={r.sources} onChange={(v) => update(i, { sources: v })} />}
        </div>
      ))}
      <div><button className="btn" type="button" onClick={add} disabled={cfg.custom.length >= 100}><Plus /> {t("fw.rules.add")}</button></div>
    </div>
  );
}

function BlockList({ cfg, set, lang }: { cfg: Config; set: (p: Partial<Config>) => void; lang: string }) {
  const { t } = useTranslation();
  const [net, setNet] = useState("");
  const [comment, setComment] = useState("");
  const add = () => {
    const n = net.trim();
    if (!n || cfg.blocked.some((b) => b.net === n)) return;
    set({ blocked: [...cfg.blocked, { net: n, comment: comment.trim(), added: new Date().toISOString() }] });
    setNet(""); setComment("");
  };
  const cols: Column<Blocked>[] = [
    { key: "net", label: t("fw.blocked.net"), render: (b) => <span className="mono">{b.net}</span>, sort: (b) => b.net, mobile: "title", always: true },
    { key: "comment", label: t("fw.blocked.comment"), render: (b) => b.comment || <span className="muted">-</span>, sort: (b) => b.comment },
    { key: "added", label: t("fw.blocked.added"), render: (b) => formatDate(b.added, lang), sort: (b) => b.added, nowrap: true },
    { key: "x", label: "", align: "right", render: (b) => <button className="btn ghost small" type="button" onClick={() => set({ blocked: cfg.blocked.filter((x) => x.net !== b.net) })}><Trash2 /> {t("fw.blocked.remove")}</button>, mobile: "aside" },
  ];
  return (
    <div className="grid" style={{ gap: 14 }}>
      <p className="muted" style={{ margin: 0, fontSize: 13 }}>{t("fw.blocked.hint")}</p>
      <div className="grid" style={{ gridTemplateColumns: "minmax(0,1.2fr) minmax(0,2fr) auto", gap: 10, alignItems: "end" }}>
        <Field label={t("fw.blocked.net")}><input className="input mono" value={net} onChange={(e) => setNet(e.target.value)} placeholder="203.0.113.0/24" onKeyDown={(e) => e.key === "Enter" && add()} /></Field>
        <Field label={t("fw.blocked.comment")}><input className="input" value={comment} maxLength={80} onChange={(e) => setComment(e.target.value)} onKeyDown={(e) => e.key === "Enter" && add()} /></Field>
        <button className="btn" type="button" onClick={add} disabled={!net.trim()} style={{ marginBottom: 4 }}><Ban /> {t("fw.blocked.add")}</button>
      </div>
      <DataTable id="fw-blocked" rows={cfg.blocked} rowKey={(b) => b.net} columns={cols} empty={t("fw.blocked.empty")} />
    </div>
  );
}

function AutoBan({ cfg, set, d }: { cfg: Config; set: (p: Partial<Config>) => void; d: State }) {
  const { t } = useTranslation();
  const ab = cfg.autoban;
  const setAb = (patch: Partial<Config["autoban"]>) => set({ autoban: { ...ab, ...patch } });
  const setJail = (k: JailKey, patch: Partial<Jail>) => setAb({ jails: { ...ab.jails, [k]: { ...ab.jails[k], ...patch } } });
  const num = (v: string, f = 1) => Math.max(0, Math.round(Number(v.replace(/[^\d]/g, "")) * f));
  const noSsh = !d.services.some((s) => s.key === "ssh");
  return (
    <div className="grid" style={{ gap: 16 }}>
      <Toggle on={ab.enabled} onChange={(v) => setAb({ enabled: v })} title={t("fw.ab.enabled")} desc={t("fw.ab.enabled_d")} icon={ShieldBan} />
      {ab.enabled && (
        <>
          {JAILS.map((k) => {
            const j = ab.jails[k];
            const disabled = k === "ssh" && noSsh;
            return (
              <div key={k} style={{ border: "1px solid var(--line)", borderRadius: "var(--r-sm)", padding: 14, display: "grid", gap: 10, opacity: disabled ? 0.6 : 1 }}>
                <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
                  <span className="mod-ico" aria-hidden>{k === "web" ? <Globe /> : k === "ssh" ? <Terminal /> : <KeyRound />}</span>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <b>{t(`fw.ab.jail.${k}.title`)}</b>
                    <div className="muted" style={{ fontSize: 12.5 }}>{t(disabled ? "fw.ab.no_ssh" : `fw.ab.jail.${k}.desc`)}</div>
                  </div>
                  <label className="switch">
                    <input type="checkbox" checked={j.enabled} disabled={disabled} onChange={(e) => setJail(k, { enabled: e.target.checked })} aria-label={t(`fw.ab.jail.${k}.title`)} />
                    <span />
                  </label>
                </div>
                {j.enabled && !disabled && (
                  <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 10 }}>
                    <Field label={t("fw.ab.maxretry")}><input className="input num" inputMode="numeric" value={j.maxretry} onChange={(e) => setJail(k, { maxretry: num(e.target.value) })} /></Field>
                    <Field label={t("fw.ab.findtime")}><input className="input num" inputMode="numeric" value={Math.round(j.findtime / 60)} onChange={(e) => setJail(k, { findtime: num(e.target.value, 60) })} /></Field>
                    <Field label={t("fw.ab.bantime")}><input className="input num" inputMode="numeric" value={Math.round(j.bantime / 60)} onChange={(e) => setJail(k, { bantime: num(e.target.value, 60) })} /></Field>
                  </div>
                )}
                {j.enabled && !disabled && <div className="muted" style={{ fontSize: 12.5 }}>{t("fw.ab.summary", { n: j.maxretry, m: Math.round(j.findtime / 60), b: Math.round(j.bantime / 60) })}</div>}
              </div>
            );
          })}
          <Toggle on={ab.increment} onChange={(v) => setAb({ increment: v })} title={t("fw.ab.increment")} desc={t("fw.ab.increment_d")} icon={Timer} />
          {ab.increment && (
            <Field label={t("fw.ab.maxtime")}>
              <input className="input num" inputMode="numeric" style={{ maxWidth: 140 }} value={Math.round(ab.maxtime / 86400)} onChange={(e) => setAb({ maxtime: Math.max(3600, num(e.target.value, 86400)) })} />
            </Field>
          )}
          <Field label={t("fw.ab.ignore")} hint={t("fw.ab.ignore_hint", { n: cfg.management.length + d.relay_networks.length })}>
            <Sources value={ab.ignore} onChange={(v) => setAb({ ignore: v })} />
          </Field>
        </>
      )}
    </div>
  );
}

function Bans({ d, onBlock }: { d: State; onBlock: (ip: string) => void }) {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["firewall-bans"], queryFn: () => api.get<{ bans: BanRow[] }>("/firewall/bans"), refetchInterval: 30000 });
  const unban = useMutation({
    mutationFn: (ip: string) => api.del(`/firewall/bans/${encodeURIComponent(ip)}`, { quiet: true }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["firewall-bans"] }),
  });
  const rows = useMemo(() => q.data?.bans ?? [], [q.data]);
  const reason = (b: BanRow) => (b.source === "fail2ban" ? t(`fw.ab.jail.${b.reason}.title`, { defaultValue: b.reason }) : b.reason);
  const cols: Column<BanRow>[] = [
    { key: "ip", label: t("fw.bans.ip"), render: (b) => <span className="mono">{b.ip}</span>, sort: (b) => b.ip, mobile: "title", always: true },
    { key: "reason", label: t("fw.bans.reason"), render: (b) => <>{reason(b)} {b.source === "crowdsec" && <span className="tag">CrowdSec</span>}</>, sort: reason, text: reason },
    { key: "since", label: t("fw.bans.since"), render: (b) => (b.banned_at ? formatDate(b.banned_at, i18n.language) : "-"), sort: (b) => b.banned_at, nowrap: true },
    { key: "until", label: t("fw.bans.until"), render: (b) => (b.expires ? formatDate(b.expires, i18n.language) : b.duration ? t("fw.bans.for", { d: b.duration }) : t("fw.bans.forever")), sort: (b) => b.expires, nowrap: true },
    {
      key: "x", label: "", align: "right", mobile: "aside", render: (b) => (
        <div style={{ display: "inline-flex", gap: 6 }}>
          <button className="btn small" type="button" disabled={unban.isPending} onClick={() => unban.mutate(b.ip)}><Undo2 /> {t("fw.bans.unban")}</button>
          <button className="btn ghost small" type="button" title={t("fw.bans.block_hint")} onClick={() => onBlock(b.ip)}><Ban /> {t("fw.bans.block")}</button>
        </div>
      ),
    },
  ];
  return (
    <div className="grid" style={{ gap: 12 }}>
      <p className="muted" style={{ margin: 0, fontSize: 13 }}>{t("fw.bans.hint")}</p>
      {!d.status.fail2ban_installed && <div className="callout warn"><AlertTriangle aria-hidden /><div>{t("fw.no_fail2ban")}</div></div>}
      <ErrorText error={q.error || unban.error} />
      <DataTable id="fw-bans" rows={rows} loading={q.isLoading} rowKey={(b) => `${b.source}:${b.reason}:${b.ip}`} columns={cols} empty={t("fw.bans.empty")} defaultSort={{ key: "since", dir: -1 }} />
    </div>
  );
}
