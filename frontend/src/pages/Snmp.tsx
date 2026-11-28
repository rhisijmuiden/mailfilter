// System > SNMP: let monitoring tools (Zabbix, LibreNMS, PRTG, Prometheus) read
// the mail queues, mail numbers and system load. SNMPv2c and v3 only.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Download, Eye, KeyRound, Plus, RefreshCw, ShieldCheck, Trash2, Users as UsersIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { JobProgress } from "../components/JobProgress";
import { Card, ErrorText, Field, Modal, PageHead, Skeleton, useToast } from "../components/ui";
import { api } from "../lib/api";
import type { Job } from "../lib/jobs";

type Community = { id?: string; label: string; community?: string | null; sources: string[]; has_community?: boolean };
type SnmpUser = {
  username: string; level: "authPriv" | "authNoPriv"; auth_protocol: string; priv_protocol: string;
  auth_pass?: string | null; priv_pass?: string | null; has_auth_pass?: boolean; has_priv_pass?: boolean;
};
type Settings = {
  enabled: boolean; port: number; listen: string[]; location: string; contact: string; standard_mibs: boolean;
  sources: string[]; communities: Community[]; users: SnmpUser[];
};
type Status = { installed: boolean; configured: boolean; active: boolean; enabled: boolean; listening: string[] } | null;
type Data = {
  settings: Settings; status: Status; base_oid: string; mib: string;
  objects: { oid: string; name: string; group: string; descr: string }[];
  downloads: { key: string; file: string }[]; job?: Job;
};
type Form = Omit<Settings, "listen" | "sources" | "communities" | "users"> & {
  listen: string; sources: string; communities: (Community & { sourcesText: string; key: string })[]; users: (SnmpUser & { key: string; isNew?: boolean })[];
};

const AUTH = ["SHA-256", "SHA-512", "SHA-384", "SHA-224", "SHA"];
const PRIV = ["AES", "AES-192", "AES-256"];
const lines = (s: string) => s.split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean);
const uid = () => Math.random().toString(36).slice(2);

function generate(len = 24): string {
  const chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789";
  const buf = new Uint32Array(len);
  crypto.getRandomValues(buf);
  return Array.from(buf, (n) => chars[n % chars.length]).join("");
}

function toForm(s: Settings): Form {
  return {
    ...s, listen: s.listen.join("\n"), sources: s.sources.join("\n"),
    communities: s.communities.map((c) => ({ ...c, community: null, sourcesText: c.sources.join("\n"), key: c.id ?? uid() })),
    users: s.users.map((u) => ({ ...u, auth_pass: null, priv_pass: null, key: uid() })),
  };
}

export default function Snmp() {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: ["snmp"], queryFn: () => api.get<Data>("/settings/snmp") });
  return (
    <>
      <PageHead title={t("snmp.title")} sub={t("snmp.sub")} />
      {q.isLoading ? <Card><Skeleton rows={5} /></Card> : q.data ? <SnmpForm data={q.data} /> : <ErrorText error={q.error} />}
    </>
  );
}

function SnmpForm({ data }: { data: Data }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const toast = useToast();
  const [f, setF] = useState<Form>(toForm(data.settings));
  const [jobId, setJobId] = useState<string | null>(null);
  useEffect(() => setF(toForm(data.settings)), [data.settings]);
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setF((x) => ({ ...x, [k]: v }));

  const save = useMutation({
    mutationFn: () => api.put<Data>("/settings/snmp", {
      enabled: f.enabled, port: Number(f.port) || 161, listen: lines(f.listen), location: f.location.trim(), contact: f.contact.trim(),
      standard_mibs: f.standard_mibs, sources: lines(f.sources),
      communities: f.communities.map((c) => ({ id: c.id, label: c.label, community: c.community || null, sources: lines(c.sourcesText) })),
      users: f.users.map((u) => ({ username: u.username.trim(), level: u.level, auth_protocol: u.auth_protocol, priv_protocol: u.priv_protocol,
        auth_pass: u.auth_pass || null, priv_pass: u.priv_pass || null })),
    }, { quiet: true }),
    onSuccess: (d) => {
      qc.setQueryData(["snmp"], d);
      if (d.job) setJobId(d.job.id);
    },
  });

  const st = data.status;
  return (
    <form onSubmit={(e) => { e.preventDefault(); save.mutate(); }} style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <Card
        title={<span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><Activity size={18} aria-hidden />{t("snmp.status")}</span>}
        right={
          <label className="switch" style={{ display: "inline-block" }}>
            <input type="checkbox" checked={f.enabled} aria-label={t("snmp.enable")} onChange={(e) => set("enabled", e.target.checked)} />
            <span />
          </label>
        }
      >
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
          <span className={`tag${st?.active ? " lucht" : ""}`}>{!st ? t("snmp.st_unknown") : !st.installed ? t("snmp.st_missing") : st.active ? t("snmp.st_running") : t("snmp.st_off")}</span>
          {st?.active && st.listening.length > 0 && <span className="muted">{t("snmp.listening", { list: st.listening.join(", ") })}</span>}
        </div>
        {st && !st.installed && <div className="callout warn" style={{ marginTop: 12 }}><span>{t("snmp.missing_help")}</span></div>}
        <p className="muted" style={{ marginBottom: 0, fontSize: 13 }}>{t("snmp.no_v1")} {t("snmp.firewall_note")}</p>
      </Card>

      <div className="grid halves" style={{ alignItems: "start" }}>
        <Card title={t("snmp.general")}>
          <div className="form-grid">
            <Field label={t("snmp.port")} hint={t("snmp.port_d")}>
              <input className="input num" type="number" min={1} max={65535} value={f.port} onChange={(e) => set("port", Number(e.target.value))} />
            </Field>
            <Field label={t("snmp.listen")} hint={t("snmp.listen_d")}>
              <textarea className="input mono" rows={2} placeholder={t("snmp.listen_ph")} value={f.listen} onChange={(e) => set("listen", e.target.value)} />
            </Field>
            <Field label={t("snmp.sources")} hint={t("snmp.sources_d")} full>
              <textarea className="input mono" rows={3} placeholder={"192.0.2.10\n2001:db8:10::/64"} value={f.sources} onChange={(e) => set("sources", e.target.value)} />
            </Field>
            <Field label={t("snmp.location")}>
              <input className="input" maxLength={128} value={f.location} onChange={(e) => set("location", e.target.value)} />
            </Field>
            <Field label={t("snmp.contact")}>
              <input className="input" maxLength={128} value={f.contact} onChange={(e) => set("contact", e.target.value)} />
            </Field>
            <label className="check full">
              <input type="checkbox" checked={f.standard_mibs} onChange={(e) => set("standard_mibs", e.target.checked)} />
              <span>{t("snmp.standard_mibs")}<br /><span className="muted" style={{ fontSize: 12.5 }}>{t("snmp.standard_mibs_d")}</span></span>
            </label>
          </div>
        </Card>

        <Card title={<span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><Download size={18} aria-hidden />{t("snmp.downloads")}</span>}>
          <p className="muted" style={{ marginTop: 0, marginBottom: 14, fontSize: 13 }}>{t("snmp.downloads_d")}</p>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {data.downloads.map((d) => (
              <div key={d.key} style={{ display: "flex", gap: 12, alignItems: "center" }}>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <b>{t(`snmp.dl_${d.key}`)}</b>
                  <div className="muted" style={{ fontSize: 12.5 }}>{t(`snmp.dl_${d.key}_d`)}</div>
                </div>
                <a className="btn small" style={{ flex: "none" }} href={`/api/settings/snmp/download/${d.key}`} download={d.file}><Download /> {d.file.endsWith(".zip") ? "ZIP" : d.file.split(".").pop()?.toUpperCase()}</a>
              </div>
            ))}
          </div>
        </Card>
      </div>

      <Card
        title={<span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><KeyRound size={18} aria-hidden />{t("snmp.communities")}</span>}
        right={<button type="button" className="btn small" onClick={() => set("communities", [...f.communities, { label: "", community: generate(), sources: [], sourcesText: "", key: uid() }])}><Plus /> {t("snmp.add_community")}</button>}
      >
        <p className="muted" style={{ marginTop: 0, marginBottom: 14, fontSize: 13 }}>{t("snmp.communities_d")}</p>
        {!f.communities.length && <div className="empty">{t("snmp.no_communities")}</div>}
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {f.communities.map((c, i) => {
            const upd = (p: Partial<Form["communities"][number]>) => set("communities", f.communities.map((x, j) => (j === i ? { ...x, ...p } : x)));
            return (
              <div key={c.key} className="form-grid" style={{ paddingTop: i ? 16 : 0, borderTop: i ? "1px solid var(--line)" : undefined }}>
                <Field label={t("snmp.c_label")}>
                  <input className="input" maxLength={64} placeholder="Zabbix" value={c.label} onChange={(e) => upd({ label: e.target.value })} />
                </Field>
                <Field label={t("snmp.c_community")} hint={c.has_community && !c.community ? t("snmp.secret_keep") : t("snmp.c_community_d")}>
                  <SecretInput value={c.community ?? ""} placeholder={c.has_community ? "••••••••" : ""} onChange={(v) => upd({ community: v })}
                    reveal={c.has_community && c.id ? { kind: "community", id: c.id } : undefined} />
                </Field>
                <Field label={t("snmp.c_sources")} hint={t("snmp.c_sources_d")} full>
                  <textarea className="input mono" rows={2} value={c.sourcesText} onChange={(e) => upd({ sourcesText: e.target.value })} />
                </Field>
                <div className="full">
                  <button type="button" className="btn small danger" onClick={() => set("communities", f.communities.filter((_, j) => j !== i))}><Trash2 /> {t("snmp.remove")}</button>
                </div>
              </div>
            );
          })}
        </div>
      </Card>

      <Card
        title={<span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><UsersIcon size={18} aria-hidden />{t("snmp.users")}</span>}
        right={<button type="button" className="btn small" onClick={() => set("users", [...f.users, { username: "", level: "authPriv", auth_protocol: "SHA-256", priv_protocol: "AES", auth_pass: generate(), priv_pass: generate(), key: uid(), isNew: true }])}><Plus /> {t("snmp.add_user")}</button>}
      >
        <p className="muted" style={{ marginTop: 0, marginBottom: 14, fontSize: 13 }}>{t("snmp.users_d")}</p>
        {!f.users.length && <div className="empty">{t("snmp.no_users")}</div>}
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {f.users.map((u, i) => {
            const upd = (p: Partial<Form["users"][number]>) => set("users", f.users.map((x, j) => (j === i ? { ...x, ...p } : x)));
            const stored = !u.isNew;
            return (
              <div key={u.key} className="form-grid" style={{ paddingTop: i ? 16 : 0, borderTop: i ? "1px solid var(--line)" : undefined }}>
                <Field label={t("snmp.u_name")}>
                  <input className="input mono" maxLength={32} placeholder="monitor" value={u.username} readOnly={stored}
                    onChange={(e) => upd({ username: e.target.value.replace(/[^A-Za-z0-9._-]/g, "") })} />
                </Field>
                <Field label={t("snmp.u_level")}>
                  <select className="select" value={u.level} onChange={(e) => upd({ level: e.target.value as SnmpUser["level"] })}>
                    <option value="authPriv">{t("snmp.level_authPriv")}</option>
                    <option value="authNoPriv">{t("snmp.level_authNoPriv")}</option>
                  </select>
                </Field>
                <Field label={t("snmp.u_auth")}>
                  <select className="select" value={u.auth_protocol} onChange={(e) => upd({ auth_protocol: e.target.value })}>
                    {AUTH.map((a) => <option key={a} value={a}>{a}</option>)}
                  </select>
                </Field>
                <Field label={t("snmp.u_auth_pass")} hint={u.has_auth_pass && !u.auth_pass ? t("snmp.secret_keep") : t("snmp.pass_d")}>
                  <SecretInput value={u.auth_pass ?? ""} placeholder={u.has_auth_pass ? "••••••••" : ""} onChange={(v) => upd({ auth_pass: v })}
                    reveal={u.has_auth_pass ? { kind: "auth", id: u.username } : undefined} />
                </Field>
                {u.level === "authPriv" && (
                  <>
                    <Field label={t("snmp.u_priv")}>
                      <select className="select" value={u.priv_protocol} onChange={(e) => upd({ priv_protocol: e.target.value })}>
                        {PRIV.map((a) => <option key={a} value={a}>{a === "AES" ? "AES-128" : a}</option>)}
                      </select>
                    </Field>
                    <Field label={t("snmp.u_priv_pass")} hint={u.has_priv_pass && !u.priv_pass ? t("snmp.secret_keep") : t("snmp.pass_d")}>
                      <SecretInput value={u.priv_pass ?? ""} placeholder={u.has_priv_pass ? "••••••••" : ""} onChange={(v) => upd({ priv_pass: v })}
                        reveal={u.has_priv_pass ? { kind: "priv", id: u.username } : undefined} />
                    </Field>
                  </>
                )}
                <div className="full" style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
                  <button type="button" className="btn small danger" onClick={() => set("users", f.users.filter((_, j) => j !== i))}><Trash2 /> {t("snmp.remove")}</button>
                  {u.username && (
                    <code className="mono muted" style={{ fontSize: 12, overflowWrap: "anywhere" }}>
                      snmpwalk -v3 -l {u.level} -u {u.username} -a {u.auth_protocol} -A … {u.level === "authPriv" ? `-x ${u.priv_protocol} -X … ` : ""}{"<host>"}{f.port !== 161 ? `:${f.port}` : ""} {data.base_oid}
                    </code>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </Card>

      <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
        <button className="btn primary" disabled={save.isPending}><ShieldCheck /> {save.isPending ? t("snmp.saving") : t("snmp.save")}</button>
        <ErrorText error={save.error} />
      </div>

      <Card title={t("snmp.objects", { mib: data.mib })} flush>
        <p className="muted" style={{ margin: "0 18px 10px", fontSize: 13 }}>{t("snmp.objects_d", { oid: data.base_oid })}</p>
        <div className="tbl-wrap" style={{ maxHeight: 380, overflowY: "auto" }}>
          <table>
            <thead><tr><th>{t("snmp.o_name")}</th><th>OID</th><th>{t("snmp.o_descr")}</th></tr></thead>
            <tbody>
              {data.objects.map((o) => (
                <tr key={o.oid}><td className="mono nowrap">{o.name}</td><td className="mono nowrap">{o.oid}</td><td>{o.descr}</td></tr>
              ))}
              <tr><td className="mono nowrap">mfDiskTable</td><td className="mono nowrap">{data.base_oid}.5.1</td><td>{t("snmp.o_disks")}</td></tr>
            </tbody>
          </table>
        </div>
      </Card>

      {jobId && (
        <Modal title={t("snmp.applying")} onClose={() => setJobId(null)} icon={<RefreshCw aria-hidden />}>
          <JobProgress id={jobId} onDone={(job) => {
            qc.invalidateQueries({ queryKey: ["snmp"] });
            if (job.state === "done") toast(t("snmp.applied"), "success");
          }} />
        </Modal>
      )}
    </form>
  );
}

function SecretInput({ value, placeholder, onChange, reveal }: {
  value: string; placeholder: string; onChange: (v: string) => void; reveal?: { kind: "community" | "auth" | "priv"; id: string };
}) {
  const { t } = useTranslation();
  const [shown, setShown] = useState(!!value);
  const show = useMutation({
    mutationFn: () => api.post<{ value: string }>("/settings/snmp/reveal", reveal),
    onSuccess: (r) => { onChange(r.value); setShown(true); },
  });
  return (
    <div style={{ display: "flex", gap: 6 }}>
      <input className="input mono" type={shown ? "text" : "password"} autoComplete="new-password" spellCheck={false}
        placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value.trim())} style={{ flex: 1, minWidth: 0 }} />
      {reveal && !value && (
        <button type="button" className="icon-btn" title={t("snmp.reveal")} aria-label={t("snmp.reveal")} onClick={() => show.mutate()}><Eye /></button>
      )}
      <button type="button" className="icon-btn" title={t("snmp.generate")} aria-label={t("snmp.generate")} onClick={() => { onChange(generate()); setShown(true); }}><RefreshCw /></button>
    </div>
  );
}
