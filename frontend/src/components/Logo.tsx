import { useId } from "react";
import { DEFAULT_BRANDING, useBranding } from "../lib/branding";

// The Mailfilter mark (huisstijl/mailfilter/): an envelope whose flap runs into
// a funnel. Gradient in the default theme, the accent colour otherwise.
export function MailfilterMark({ size = 32, accent }: { size?: number; accent?: string }) {
  const id = `mfg${useId().replace(/:/g, "")}`;
  const fill = !accent || accent.toUpperCase() === DEFAULT_BRANDING.accent ? `url(#${id})` : accent;
  return (
    <svg viewBox="0 0 64 64" width={size} height={size} aria-hidden="true" className="mf-mark">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#22D3EE" />
          <stop offset=".55" stopColor="#6366F1" />
          <stop offset="1" stopColor="#A855F7" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="16" fill={fill} />
      <g fill="none" stroke="#fff" strokeWidth="3.6" strokeLinecap="round" strokeLinejoin="round">
        <path d="M13 17h38L37 34v11l-10 5V34z" />
        <path d="M13 17l19 13 19-13" />
      </g>
    </svg>
  );
}

// The product logo: the admin's own logo (System > Branding), or the
// Mailfilter mark with the product name.
export function Logo() {
  const b = useBranding();
  if (b.logo)
    return (
      <span className="logo brand-logo">
        <img className={b.logo_dark ? "only-light" : undefined} src={b.logo} alt={b.name} />
        {b.logo_dark && <img className="only-dark" src={b.logo_dark} alt={b.name} />}
      </span>
    );
  return (
    <span className="logo default-logo">
      <MailfilterMark size={34} accent={b.accent} />
      <span className="word">{b.name}</span>
    </span>
  );
}

// The product name under an own logo. The neutral mark already shows the name.
export function ProductLabel() {
  const b = useBranding();
  return b.logo ? <span className="product">{b.name}</span> : null;
}

// The product name: the admin's own name (System > Branding), or "Mailfilter".
export function ProductName() {
  return <>{useBranding().name}</>;
}
