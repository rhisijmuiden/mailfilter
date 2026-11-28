// How the web interface is reached: the mode cards and their fields, with the listen
// addresses per IP version and the port. Used by System > Web access and the setup wizard.
import type { LucideIcon } from "lucide-react";
import { AlertTriangle, Globe, Lock, ShieldAlert, Shuffle } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Field } from "./ui";

export type Mode = "public" | "internal" | "proxy" | "http";
export const MODES: Mode[] = ["public", "internal", "proxy", "http"];
export const MODE_ICONS: Record<Mode, LucideIcon> = { public: Globe, internal: Lock, proxy: Shuffle, http: ShieldAlert };

export type WebState = {
  mode: Mode; port: number; url: string; trusted_proxies: string[]; web_from: string[]; hostname: string;
  own_certificate: boolean; letsencrypt: boolean; listen_v4?: string; listen_v6?: string;
};
// listen: "" = every address, "none" = not on that IP version, else the address
export type WebForm = { mode: Mode; port: string; url: string; proxies: string; from: string; v4: string; v6: string };

export const lines = (s: string) => s.split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean);
export const DEFAULT_PORT: Record<Mode, string> = { public: "443", internal: "443", proxy: "8080", http: "80" };

export function formFrom(d: WebState): WebForm {
  return {
    mode: d.mode, port: String(d.port), url: d.mode === "proxy" ? d.url : "", proxies: d.trusted_proxies.join("\n"),
    from: d.web_from.join("\n"), v4: d.listen_v4 ?? "", v6: d.listen_v6 ?? "",
  };
}

export function webUrl(f: WebForm, host: string): string {
  if (f.mode === "proxy") return (f.url.trim() || `https://${host}`).replace(/\/$/, "");
  if (f.mode === "http") return `http://${host}${f.port && f.port !== "80" ? `:${f.port}` : ""}`;
  if (f.mode === "internal") return `https://${host}${f.port && f.port !== "443" ? `:${f.port}` : ""}`;
  return `https://${host}`;
}

// What the API takes (PUT /system/web, and "web" of the setup install)
export function webBody(f: WebForm) {
  return {
    mode: f.mode,
    ...(f.mode === "proxy" || f.mode === "http" || (f.mode === "internal" && f.port !== "443") ? { port: Number(f.port) || undefined } : {}),
    ...(f.mode === "proxy" ? { url: f.url.trim(), trusted_proxies: lines(f.proxies) } : {}),
    ...(f.mode === "internal" || f.mode === "http" ? { web_from: lines(f.from) } : {}),
    listen_v4: f.v4.trim(),
    listen_v6: f.v6.trim(),
  };
}

const V4 = /^(\d{1,3}\.){3}\d{1,3}$/;
const V6 = /^[0-9a-fA-F:]+$/;

export function webInvalid(f: WebForm): string | null {
  if (f.mode === "proxy" && lines(f.proxies).length === 0) return "web.err_proxy";
  if (f.mode !== "public" && !(Number(f.port) >= 1 && Number(f.port) <= 65535)) return "web.err_port";
  if (f.mode === "internal" && f.port === "80") return "web.err_port";
  if (f.v4 && f.v4 !== "none" && !V4.test(f.v4.trim())) return "web.err_v4";
  if (f.v6 && f.v6 !== "none" && !(f.v6.includes(":") && V6.test(f.v6.trim().replace(/^\[|\]$/g, "")))) return "web.err_v6";
  if (f.v4 === "none" && f.v6 === "none") return "web.err_listen";
  return null;
}

function Listen({ label, value, onChange, placeholder, hint }: { label: string; value: string; onChange: (v: string) => void; placeholder: string; hint: string }) {
  const { t } = useTranslation();
  const choice = value === "" ? "all" : value === "none" ? "none" : "one";
  return (
    <Field label={label} hint={hint}>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <select className="input" value={choice} style={{ maxWidth: 220 }}
          onChange={(e) => onChange(e.target.value === "all" ? "" : e.target.value === "none" ? "none" : placeholder)}>
          <option value="all">{t("web.listen_all")}</option>
          <option value="one">{t("web.listen_one")}</option>
          <option value="none">{t("web.listen_none")}</option>
        </select>
        {choice === "one" && (
          <input className="input mono" value={value} onChange={(e) => onChange(e.target.value.trim())} placeholder={placeholder} style={{ flex: "1 1 200px" }} />
        )}
      </div>
    </Field>
  );
}

export function WebAccessForm({ f, onChange, current, hostname, ipv4, ipv6 }: {
  f: WebForm; onChange: (f: WebForm) => void; current?: Mode; hostname: string; ipv4?: string; ipv6?: string;
}) {
  const { t } = useTranslation();
  const set = <K extends keyof WebForm>(k: K, v: WebForm[K]) => onChange({ ...f, [k]: v });
  const pick = (m: Mode) => onChange({ ...f, mode: m, port: m === current ? f.port : DEFAULT_PORT[m] });
  const port = (
    <input className="input num" inputMode="numeric" value={f.port} onChange={(e) => set("port", e.target.value.replace(/\D/g, ""))} style={{ maxWidth: 140 }} />
  );
  return (
    <>
      <div className="mode-grid" role="radiogroup" aria-label={t("web.choose")}>
        {MODES.map((m) => {
          const I = MODE_ICONS[m];
          return (
            <label key={m} className={`mode-card${f.mode === m ? " on" : ""}${m === "http" ? " risky" : ""}`}>
              <input type="radio" name="web-mode" checked={f.mode === m} onChange={() => pick(m)} />
              <span className="mode-ico" aria-hidden><I /></span>
              <span className="mode-txt">
                <b>{t(`web.mode.${m}.title`)}{m === "public" && <span className="tag lucht" style={{ marginLeft: 8 }}>{t("web.recommended")}</span>}{current === m && <span className="tag" style={{ marginLeft: 8 }}>{t("web.current")}</span>}</b>
                <span>{t(`web.mode.${m}.desc`)}</span>
              </span>
            </label>
          );
        })}
      </div>

      <div className="grid" style={{ marginTop: 18 }}>
        {f.mode === "proxy" && (
          <>
            <Field label={t("web.proxies")} hint={t("web.proxies_hint")}>
              <textarea className="input mono" rows={3} value={f.proxies} onChange={(e) => set("proxies", e.target.value)} placeholder="10.0.0.5" />
            </Field>
            <Field label={t("web.url")} hint={t("web.url_hint")}>
              <input className="input mono" value={f.url} onChange={(e) => set("url", e.target.value)} placeholder={`https://${hostname}`} />
            </Field>
          </>
        )}
        <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>{t("web.network")}</h3>
        <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit,minmax(240px,1fr))" }}>
          <Listen label={t("web.listen_v4")} hint={t("web.listen_hint")} value={f.v4} onChange={(v) => set("v4", v)} placeholder={ipv4 || "192.168.1.10"} />
          <Listen label={t("web.listen_v6")} hint={t("web.listen_hint")} value={f.v6} onChange={(v) => set("v6", v)} placeholder={ipv6 || "2001:db8::10"} />
        </div>
        <Field label={t("web.port")} hint={t(f.mode === "public" ? "web.port_hint_public" : f.mode === "proxy" ? "web.port_hint_proxy" : f.mode === "internal" ? "web.port_hint_internal" : "web.port_hint_http")}>
          {f.mode === "public" ? <input className="input num" value="443" disabled style={{ maxWidth: 140 }} /> : port}
        </Field>
        {(f.mode === "internal" || f.mode === "http") && (
          <Field label={t("web.from")} hint={t("web.from_hint")}>
            <textarea className="input mono" rows={3} value={f.from} onChange={(e) => set("from", e.target.value)} placeholder="192.168.10.0/24" />
          </Field>
        )}
        {f.mode === "http" && (
          <div className="callout bad"><AlertTriangle aria-hidden /><div><b>{t("web.http_warn_title")}</b><div>{t("web.http_warn")}</div></div></div>
        )}
        {f.mode === "internal" && (
          <div className="callout"><Lock aria-hidden /><div>{t("web.internal_note")}</div></div>
        )}
        {f.mode !== "public" && (
          <div className="callout warn"><AlertTriangle aria-hidden /><div>{t("web.limits")}</div></div>
        )}
      </div>
    </>
  );
}
