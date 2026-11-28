// System > Network & web access: how the web interface is reached, on which addresses and
// port. The installer asks the same (--web-mode); changing it here runs install/web-access.sh.
import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowRightLeft, ExternalLink, Terminal } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { JobProgress } from "../components/JobProgress";
import { Card, ErrorText, Modal, PageHead, Skeleton } from "../components/ui";
import { formFrom, MODE_ICONS, webBody, webInvalid, webUrl, WebAccessForm, type WebForm, type WebState } from "../components/WebAccessForm";
import { api } from "../lib/api";
import type { Job } from "../lib/jobs";

export default function WebAccess() {
  const { t } = useTranslation();
  const q = useQuery({ queryKey: ["web-access"], queryFn: () => api.get<WebState>("/system/web") });
  const [f, setF] = useState<WebForm | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [done, setDone] = useState<Job | null>(null);
  useEffect(() => {
    if (q.data && !f) {
      setF(formFrom(q.data));
    }
  }, [q.data, f]);
  const save = useMutation({
    mutationFn: (body: object) => api.put<Job>("/system/web", body, { quiet: true }),
    onSuccess: (job) => { setJobId(job.id); setDone(job.state === "done" || job.state === "failed" ? job : null); },
  });
  if (q.isLoading || !f) return (<><PageHead title={t("web.title")} sub={t("web.sub")} />{q.error ? <ErrorText error={q.error} /> : <Card><Skeleton rows={4} /></Card>}</>);
  const d = q.data!;
  const target = webUrl(f, d.hostname);
  const body = webBody(f);
  const changed = JSON.stringify(body) !== JSON.stringify(webBody(formFrom(d)));
  const problem = webInvalid(f);
  const invalid = !!problem;

  return (
    <>
      <PageHead title={t("web.title")} sub={t("web.sub")} />
      <div className="callout" style={{ marginBottom: 16 }}>
        {(() => { const I = MODE_ICONS[d.mode]; return <I aria-hidden />; })()}
        <div>
          <b>{t("web.now", { mode: t(`web.mode.${d.mode}.title`) })}</b>
          <div className="muted" style={{ fontSize: 13 }}>
            <span className="mono">{d.url}</span>
            {d.mode === "public" && !d.letsencrypt && <> · {t("web.no_le_yet")}</>}
            {d.mode === "internal" && <> · {t(d.own_certificate ? "web.own_cert" : "web.caddy_cert")}</>}
            {d.mode === "proxy" && <> · {t("web.proxy_on", { port: d.port, proxies: d.trusted_proxies.join(", ") })}</>}
          </div>
        </div>
      </div>

      <Card title={t("web.choose")}>
        <WebAccessForm f={f} onChange={setF} current={d.mode} hostname={d.hostname} />
        <div className="grid" style={{ marginTop: 18 }}>
          {problem && changed && <div className="muted" role="alert">{t(problem)}</div>}
          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <button className="btn primary" type="button" disabled={!changed || invalid} onClick={() => { save.reset(); setDone(null); setJobId(null); setConfirm(true); }}>
              <ArrowRightLeft /> {t("web.apply")}
            </button>
            {changed && !invalid && <span className="muted">{t("web.new_address")} <span className="mono">{target}</span></span>}
          </div>
        </div>
      </Card>

      <Card title={t("web.rescue_title")}>
        <div style={{ display: "flex", gap: 12, alignItems: "flex-start" }}>
          <Terminal aria-hidden style={{ width: 18, height: 18, flex: "none", marginTop: 2, color: "var(--ink-muted)" }} />
          <div>
            <p style={{ marginTop: 0 }}>{t("web.rescue")}</p>
            <code className="mono" style={{ display: "block", padding: "10px 12px", background: "var(--surface-sunk)", borderRadius: "var(--r-sm)", overflowX: "auto", whiteSpace: "nowrap" }}>
              sudo /opt/mailfilter/install/web-access.sh --mode public
            </code>
          </div>
        </div>
      </Card>

      {confirm && (
        <Modal title={t("web.confirm_title")} onClose={() => !save.isPending && setConfirm(false)} icon={<ArrowRightLeft />}>
          {!jobId ? (
            <>
              <p style={{ margin: 0 }}>{t("web.confirm", { mode: t(`web.mode.${f.mode}.title`) })}</p>
              <p style={{ margin: 0 }}>{t("web.confirm_url")} <a className="mono" href={target}>{target}</a></p>
              {f.mode === "http" && <div className="callout bad"><AlertTriangle aria-hidden /><div>{t("web.http_warn")}</div></div>}
              <ErrorText error={save.error} />
              <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", flexWrap: "wrap" }}>
                <button className="btn" type="button" onClick={() => setConfirm(false)}>{t("common.cancel")}</button>
                <button className="btn primary" type="button" disabled={save.isPending} onClick={() => save.mutate(body)}>{t("web.apply")}</button>
              </div>
            </>
          ) : (
            <>
              {!done && <p className="muted" style={{ margin: 0 }}>{t("web.running", { url: target })}</p>}
              <JobProgress id={jobId} onDone={setDone} />
              {done?.state === "done" && (
                <a className="btn primary" href={target} style={{ alignSelf: "flex-start" }}><ExternalLink /> {t("web.open_new")}</a>
              )}
            </>
          )}
        </Modal>
      )}
    </>
  );
}
