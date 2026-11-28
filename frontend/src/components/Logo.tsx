import { MailCheck } from "lucide-react";
import { useBranding } from "../lib/branding";

// The product logo: the admin's own logo (System > Branding), or a neutral
// mark (accent-coloured icon with the product name).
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
      <span className="mark" aria-hidden><MailCheck /></span>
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
