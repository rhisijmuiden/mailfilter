// First-time setup wizard, on http://<server>:8080/ after a fresh install or the Proxmox
// template (login admin and a one-time password, or admin / Mailfilter in the template). First the admin's own login and two-factor login,
// then the server name and web access, then "Install" sets up the mail services with live
// steps and log. After that the normal pages for modules, domains, relay, e-mail sending
// and backups follow, and "Finish setup" closes port 8080.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, CheckCircle2, ExternalLink, Play, Server, ShieldCheck, UserRound } from "lucide-react";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { JobProgress } from "../components/JobProgress";
import { TwoFactorCard } from "../components/TwoFactor";
import { DEFAULT_PORT, formFrom, webBody, webInvalid, webUrl, WebAccessForm, type WebForm, type WebState } from "../components/WebAccessForm";
import { ErrorText, Field, Loading, PageHead } from "../components/ui";
import { api } from "../lib/api";
import type { Me } from "../lib/auth";
import type { Job } from "../lib/jobs";
import Backups from "./Backups";
import Domains from "./Domains";
import MailSending from "./MailSending";
import Modules from "./Modules";
import RelayAccess from "./RelayAccess";

type SetupState = {
  pending: boolean; phase: "install" | "configure" | "done"; hostname: string; admin_email: string;
  ipv4: string; ipv6: string; web_url: string; web_mode: string; web: WebState; container: string;
  default_password: boolean;
};

const BEFORE = ["account", "twofa", "server", "web", "install"] as const;
const AFTER = ["modules", "domains", "relay", "mail", "backups", "done"] as const;
const STEPS = [...BEFORE, ...AFTER] as const;
type StepId = (typeof STEPS)[number];

const placeholder = (host: string) => !host || host.endsWith(".localdomain");

function Head({ icon, title, intro }: { icon: ReactNode; title: string; intro: string }) {
  return (
    <div style={{ display: "flex", gap: 12, alignItems: "flex-start" }}>
      <span className="mod-ico" aria-hidden>{icon}</span>
      <div>
        <h2 style={{ margin: 0, fontSize: 20 }}>{title}</h2>
        <p className="muted" style={{ margin: "6px 0 0" }}>{intro}</p>
      </div>
    </div>
  );
}

export default function Setup({ me }: { me: Me }) {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: ["setup"], queryFn: () => api.get<SetupState>("/system/setup") });
  const [active, setActive] = useState<StepId | null>(null);
  const [visited, setVisited] = useState<Set<StepId>>(new Set());
  const [host, setHost] = useState("");
  const [alerts, setAlerts] = useState("");
  const [web, setWeb] = useState<WebForm | null>(null);
  useEffect(() => {
    const d = q.data;
    if (!d || web) return;
    setHost(placeholder(d.hostname) ? "" : d.hostname);
    setAlerts(me.contact_email || (me.email.includes("@") ? me.email : ""));
    // The wizard itself runs on plain HTTP 8080; start the real choice at "behind a firewall"
    const w = d.phase === "install" ? { ...formFrom(d.web), mode: "internal" as const, port: DEFAULT_PORT.internal, from: "" } : formFrom(d.web);
    setWeb(w);
    setActive(d.phase === "install" ? (d.default_password ? "account" : "server") : "modules");
  }, [q.data, web, me]);
  if (q.isLoading || !web || !active) return <section className="card"><div className="card-body"><Loading /></div></section>;
  if (q.error || !q.data) return <section className="card"><div className="card-body"><ErrorText error={q.error} /></div></section>;
  const d = q.data;
  const installed = d.phase !== "install";
  const idx = STEPS.indexOf(active);
  const go = (s: StepId) => { setActive(s); setVisited(new Set([...visited, s])); window.scrollTo({ top: 0 }); };
  const next = () => go(STEPS[Math.min(idx + 1, STEPS.length - 1)]);
  // Before the install only its own steps can be opened; after it, the earlier ones are done.
  const reachable = (s: StepId) => {
    if (!installed) return (BEFORE as readonly string[]).includes(s) && (!d.default_password || s === "account");
    return (AFTER as readonly string[]).includes(s) || s === "twofa";
  };
  const isDone = (s: StepId) =>
    s === "account" ? !d.default_password
      : s === "twofa" ? me.two_factor_enabled || (visited.has("twofa") && active !== "twofa")
      : s === "server" ? installed || (!!host && visited.has("server") && active !== "server")
      : s === "web" ? installed || (visited.has("web") && active !== "web")
      : s === "install" ? installed
      : s !== "done" && visited.has(s) && s !== active && STEPS.indexOf(s) < idx;
  const webProblem = webInvalid(web);
  const target = webUrl(web, host || d.hostname);

  let body: ReactNode;
  switch (active) {
    case "account": body = <AccountStep me={me} defaultPassword={d.default_password} onDone={() => { void q.refetch(); go("twofa"); }} />; break;
    case "twofa":
      body = (
        <>
          <div className={`callout${web.mode === "public" ? " warn" : ""}`} role="note">
            <ShieldCheck aria-hidden />
            <span>{t(web.mode === "public" ? "setup.twofa_public" : "setup.twofa_optional")}</span>
          </div>
          <TwoFactorCard me={me} />
        </>
      );
      break;
    case "server":
      body = (
        <article className="card"><div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <Head icon={<Server />} title={t("setup.s.server.title")} intro={t("setup.s.server.intro")} />
          <div className="callout" role="note">
            <span>
              {t("setup.addresses")} <span className="mono">{[d.ipv4, d.ipv6].filter(Boolean).join(" · ") || "-"}</span>
              {d.container === "lxc" && <> · {t("setup.proxmox_ip")}</>}
            </span>
          </div>
          <div className="grid">
            <Field label={t("setup.hostname")} hint={t("setup.hostname_hint")}>
              <input className="input mono" required value={host} onChange={(e) => setHost(e.target.value.toLowerCase().trim())} placeholder="mailfilter01.example.nl" autoFocus />
            </Field>
            <Field label={t("setup.alerts")} hint={t("setup.alerts_hint")}>
              <input className="input" type="email" required value={alerts} onChange={(e) => setAlerts(e.target.value.trim())} placeholder="it@example.nl" />
            </Field>
          </div>
        </div></article>
      );
      break;
    case "web":
      body = (
        <article className="card"><div className="card-body">
          <WebAccessForm f={web} onChange={setWeb} hostname={host || d.hostname} ipv4={d.ipv4} ipv6={d.ipv6} />
          {webProblem && <div className="muted" role="alert" style={{ marginTop: 12 }}>{t(webProblem)}</div>}
        </div></article>
      );
      break;
    case "install":
      body = <InstallStep d={d} host={host} alerts={alerts} web={web} target={target} problem={!host ? "setup.need_host" : !alerts.includes("@") ? "setup.need_alerts" : webProblem}
        onGo={(s) => go(s)} onDone={() => { void q.refetch(); }} onNext={() => go("modules")} />;
      break;
    case "modules": body = <Modules />; break;
    case "domains": body = <Domains me={me} />; break;
    case "relay": body = <RelayAccess me={me} />; break;
    case "mail": body = <MailSending />; break;
    case "backups": body = <Backups />; break;
    case "done": body = <DoneStep d={d} me={me} />; break;
  }

  const showNext = active !== "done" && active !== "account" && active !== "install";
  return (
    <>
      <PageHead title={t("setup.title")} sub={t("setup.sub")} />
      <section className="wiz" aria-label={t("setup.title")}>
        <ol className="wiz-steps card">
          <li className="wiz-head"><span>{t("setup.steps")}</span></li>
          {STEPS.map((s, i) => {
            const done = isDone(s);
            return (
              <li key={s}>
                <button type="button" className={`wiz-step${s === active ? " on" : ""}`} aria-current={s === active ? "step" : undefined}
                  disabled={!reachable(s) && s !== active} onClick={() => go(s)}>
                  <span className={`wiz-num${done ? " done" : ""}`} aria-hidden>{done ? <Check /> : i + 1}</span>
                  <span>
                    <b>{t(`setup.s.${s}.title`)}</b>
                    <span className="cell-sub" style={{ display: "block" }}>{t(`setup.s.${s}.short`)}</span>
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
        <div className="wiz-body" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {!["account", "server", "install", "done"].includes(active) && (
            <div className="callout" role="note"><span>{t(`setup.s.${active}.intro`)}</span></div>
          )}
          {body}
          {active !== "done" && (
            <div className="wiz-foot">
              <button type="button" className="btn" disabled={idx === 0 || !reachable(STEPS[idx - 1]!)} onClick={() => go(STEPS[idx - 1]!)}>{t("setup.prev")}</button>
              {showNext && (
                <button type="button" className="btn primary" disabled={(active === "server" && (!host || !alerts.includes("@"))) || (active === "web" && !!webProblem)} onClick={next}>
                  {active === "twofa" && !me.two_factor_enabled ? t("setup.skip_twofa") : t("setup.next")}
                </button>
              )}
            </div>
          )}
        </div>
      </section>
    </>
  );
}

function AccountStep({ me, defaultPassword, onDone }: { me: Me; defaultPassword: boolean; onDone: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [username, setUsername] = useState(me.email);
  const [email, setEmail] = useState(me.contact_email || (me.email.includes("@") ? me.email : ""));
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const save = useMutation({
    mutationFn: () => api.put("/system/setup/account", { username: username.trim(), contact_email: email.trim(), new_password: pw }, { quiet: true }),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["me"] }); onDone(); },
  });
  const pwError = pw !== pw2 && pw2 ? t("setup.pw_mismatch") : pw && pw.length < 10 ? t("setup.pw_short") : pw === "Mailfilter" ? t("setup.pw_default") : "";
  const ok = !pwError && pw && pw === pw2 && /^[A-Za-z0-9._+@-]{2,}$/.test(username.trim()) && email.includes("@");
  const submit = (e: FormEvent) => { e.preventDefault(); if (ok) save.mutate(); };
  return (
    <article className="card">
      <form className="card-body" style={{ display: "flex", flexDirection: "column", gap: 16 }} onSubmit={submit}>
        <Head icon={<UserRound />} title={t("setup.s.account.title")} intro={t(defaultPassword ? "setup.s.account.intro" : "setup.s.account.intro_again")} />
        <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))" }}>
          <Field label={t("setup.username")} hint={t("setup.username_hint")}>
            <input className="input mono" required value={username} onChange={(e) => setUsername(e.target.value.toLowerCase())} autoComplete="username" autoFocus />
          </Field>
          <Field label={t("setup.email")} hint={t("setup.email_hint")}>
            <input className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.nl" autoComplete="email" />
          </Field>
          <Field label={t("setup.password")} hint={t("setup.password_hint_required")}>
            <input className="input" type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="new-password" />
          </Field>
          <Field label={t("setup.password2")}>
            <input className="input" type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} autoComplete="new-password" />
          </Field>
        </div>
        {pwError && <div className="muted" role="alert">{pwError}</div>}
        <ErrorText error={save.error} />
        <div><button className="btn primary" type="submit" disabled={save.isPending || !ok}>{t("setup.save_account")}</button></div>
      </form>
    </article>
  );
}

function InstallStep({ d, host, alerts, web, target, problem, onGo, onDone, onNext }: {
  d: SetupState; host: string; alerts: string; web: WebForm; target: string; problem: string | null;
  onGo: (s: StepId) => void; onDone: () => void; onNext: () => void;
}) {
  const { t } = useTranslation();
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const start = useMutation({
    mutationFn: () => api.put<Job>("/system/setup/install", { hostname: host, admin_email: alerts, web: webBody(web) }, { quiet: true }),
    onSuccess: (j) => { setJobId(j.id); setJob(j.state === "done" || j.state === "failed" ? j : null); },
  });
  const installed = d.phase !== "install";
  const listen = (v: string, all: string) => (v === "" ? all : v === "none" ? t("web.listen_none") : v);
  return (
    <article className="card">
      <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <Head icon={installed ? <CheckCircle2 /> : <Play />} title={t("setup.s.install.title")} intro={t(installed ? "setup.installed" : "setup.s.install.intro")} />
        {!jobId && !installed && (
          <>
            <dl className="kv">
              <dt>{t("setup.hostname")}</dt><dd className="mono">{host || "—"} <button type="button" className="btn ghost small" onClick={() => onGo("server")}>{t("common.edit")}</button></dd>
              <dt>{t("setup.alerts")}</dt><dd>{alerts || "—"}</dd>
              <dt>{t("web.title")}</dt><dd>{t(`web.mode.${web.mode}.title`)} <button type="button" className="btn ghost small" onClick={() => onGo("web")}>{t("common.edit")}</button></dd>
              <dt>{t("setup.address")}</dt><dd className="mono">{target}</dd>
              <dt>{t("web.network")}</dt><dd className="mono">IPv4 {listen(web.v4, t("web.listen_all"))} · IPv6 {listen(web.v6, t("web.listen_all"))}</dd>
            </dl>
            <div className="callout" role="note"><span>{t("setup.install_note")}</span></div>
            {problem && <div className="callout warn" role="alert"><span>{t(problem)}</span></div>}
            <ErrorText error={start.error} />
            <div><button className="btn primary" type="button" disabled={!!problem || start.isPending} onClick={() => start.mutate()}><Play /> {t("setup.install")}</button></div>
          </>
        )}
        {jobId && (
          <>
            <JobProgress id={jobId} liveLog onDone={(j) => { setJob(j); onDone(); }} />
            {job?.state === "failed" && (
              <div><button className="btn" type="button" onClick={() => { setJobId(null); setJob(null); start.reset(); }}>{t("setup.try_again")}</button></div>
            )}
          </>
        )}
        {(installed || job?.state === "done") && (
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <button className="btn primary" type="button" onClick={onNext}>{t("setup.next")}</button>
            <span className="muted">{t("setup.still_here", { url: d.web_url || target })}</span>
          </div>
        )}
      </div>
    </article>
  );
}

function DoneStep({ d, me }: { d: SetupState; me: Me }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [closed, setClosed] = useState(false);
  const finish = useMutation({
    mutationFn: () => api.post("/system/setup/finish"),
    onSuccess: async () => { setClosed(true); await qc.invalidateQueries({ queryKey: ["system-info"] }); },
  });
  const url = d.web_url || `https://${d.hostname}`;
  return (
    <article className="card">
      <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <Head icon={<CheckCircle2 style={{ color: "var(--ok)" }} />} title={t("setup.s.done.title")} intro={t("setup.s.done.intro", { host: d.hostname })} />
        <ol className="wiz-list">
          <li>{t("setup.after.dns")}</li>
          {!me.two_factor_enabled && <li>{t(d.web_mode === "public" ? "setup.after.twofa_public" : "setup.after.twofa")}</li>}
          <li>{t("setup.after.golive")}</li>
        </ol>
        {closed ? (
          <div className="callout" role="status">
            <span>{t("setup.closed", { url })} <a className="btn primary small" href={url}><ExternalLink /> {t("setup.open")}</a></span>
          </div>
        ) : (
          <>
            <p className="muted" style={{ margin: 0 }}>{t("setup.finish_note", { url })}</p>
            <ErrorText error={finish.error} />
            <div><button className="btn primary" type="button" disabled={finish.isPending} onClick={() => finish.mutate()}>{t("setup.finish")}</button></div>
          </>
        )}
      </div>
    </article>
  );
}
