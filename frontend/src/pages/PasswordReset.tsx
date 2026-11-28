// Forgotten password, before login: ask for a link by e-mail (/forgot-password) and
// choose a new password with it (/reset-password?token=...).
import { useMutation } from "@tanstack/react-query";
import { CheckCircle2, KeyRound } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Logo } from "../components/Logo";
import { ErrorText } from "../components/ui";
import { setLanguage, type Lang } from "../i18n";
import { api } from "../lib/api";
import { useBranding } from "../lib/branding";

function Frame({ children }: { children: ReactNode }) {
  const { t, i18n } = useTranslation();
  const brand = useBranding();
  return (
    <div style={{ minHeight: "100%", display: "grid", placeItems: "center", padding: 16 }}>
      <div style={{ width: "min(420px,100%)", display: "flex", flexDirection: "column", gap: 20 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <div className="brand" style={{ padding: 0 }}>
            <Logo />
            <span className="product">{brand.name}</span>
          </div>
          <div className="seg" role="group" aria-label={t("common.language")}>
            {(["en", "nl"] as Lang[]).map((l) => (
              <button key={l} type="button" aria-pressed={i18n.language === l} onClick={() => setLanguage(l)}>{l.toUpperCase()}</button>
            ))}
          </div>
        </div>
        <div className="card"><div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 16 }}>{children}</div></div>
      </div>
    </div>
  );
}

function Done({ title, text }: { title: string; text: string }) {
  const { t } = useTranslation();
  return (
    <>
      <div style={{ display: "flex", gap: 12, alignItems: "flex-start" }}>
        <span className="mod-ico" aria-hidden style={{ color: "var(--ok)" }}><CheckCircle2 /></span>
        <div>
          <h1 className="display" style={{ margin: 0, fontSize: 24 }}>{title}</h1>
          <p className="muted" style={{ margin: "6px 0 0" }}>{text}</p>
        </div>
      </div>
      <a className="btn primary" href="/" style={{ justifyContent: "center" }}>{t("reset.to_login")}</a>
    </>
  );
}

export function ForgotPassword() {
  const { t } = useTranslation();
  const [login, setLogin] = useState("");
  const m = useMutation({ mutationFn: () => api.post("/auth/forgot", { login: login.trim() }) });
  const submit = (e: FormEvent) => { e.preventDefault(); m.mutate(); };
  return (
    <Frame>
      {m.isSuccess ? (
        <Done title={t("reset.sent_title")} text={t("reset.sent_text")} />
      ) : (
        <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div style={{ display: "flex", gap: 12, alignItems: "flex-start" }}>
            <span className="mod-ico" aria-hidden><KeyRound /></span>
            <div>
              <h1 className="display" style={{ margin: 0, fontSize: 24 }}>{t("reset.forgot_title")}</h1>
              <p className="muted" style={{ margin: "6px 0 0" }}>{t("reset.forgot_sub")}</p>
            </div>
          </div>
          <ErrorText error={m.error} />
          <div className="field">
            <label htmlFor="login">{t("login.email")}</label>
            <input id="login" className="input" autoComplete="username" required autoFocus value={login} onChange={(e) => setLogin(e.target.value)} />
          </div>
          <button className="btn primary" type="submit" disabled={m.isPending || !login.trim()} style={{ justifyContent: "center" }}>{t("reset.send")}</button>
          <p className="muted" style={{ margin: 0, fontSize: 12.5 }}>{t("reset.shell_hint")} <span className="mono">mailfilter reset-password</span></p>
          <a className="btn ghost small" href="/" style={{ alignSelf: "flex-start" }}>{t("common.back")}</a>
        </form>
      )}
    </Frame>
  );
}

export function ResetPassword({ token }: { token: string }) {
  const { t } = useTranslation();
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const m = useMutation({ mutationFn: () => api.post("/auth/reset", { token, password: pw }) });
  const problem = pw && pw.length < 10 ? t("setup.pw_short") : pw2 && pw !== pw2 ? t("setup.pw_mismatch") : "";
  const submit = (e: FormEvent) => { e.preventDefault(); if (!problem && pw === pw2) m.mutate(); };
  return (
    <Frame>
      {m.isSuccess ? (
        <Done title={t("reset.done_title")} text={t("reset.done_text")} />
      ) : (
        <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div>
            <h1 className="display" style={{ margin: 0, fontSize: 24 }}>{t("reset.new_title")}</h1>
            <p className="muted" style={{ margin: "6px 0 0" }}>{t("reset.new_sub")}</p>
          </div>
          <ErrorText error={m.error} />
          <div className="field">
            <label htmlFor="pw">{t("setup.password")}</label>
            <input id="pw" className="input" type="password" autoComplete="new-password" required autoFocus value={pw} onChange={(e) => setPw(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="pw2">{t("setup.password2")}</label>
            <input id="pw2" className="input" type="password" autoComplete="new-password" required value={pw2} onChange={(e) => setPw2(e.target.value)} />
          </div>
          {problem && <div className="muted" role="alert">{problem}</div>}
          <button className="btn primary" type="submit" disabled={m.isPending || !!problem || !pw || pw !== pw2} style={{ justifyContent: "center" }}>{t("reset.save")}</button>
          <a className="btn ghost small" href="/forgot-password" style={{ alignSelf: "flex-start" }}>{t("reset.new_link")}</a>
        </form>
      )}
    </Frame>
  );
}
