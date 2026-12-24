#!/usr/bin/env bash
# Variables like MGMT_V4_ELEMENTS are read by render() through {{NAME}} placeholders.
# shellcheck disable=SC2034
# RHIS Mailfilter installer for a bare Debian 13 (trixie) server.
#
#   git clone https://github.com/rhisijmuiden/mailfilter.git /opt/mailfilter
#   sudo /opt/mailfilter/install/install.sh
#
# Without options it installs the software and starts the setup in the web interface:
# open http://<this server>:8080/ and log in as admin with the one-time password it prints
# (the Proxmox template uses admin / Mailfilter). The wizard there
# chooses the server name, web access, modules and domains, and finishes the install
# with live progress. With options (--hostname ...) it installs everything at once.
# Run with --help for all options. Safe to run again: it re-applies the
# configuration and keeps existing keys, passwords and lists.
set -Eeuo pipefail

MF_SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
TPL=$MF_SRC/install/templates
# shellcheck source=lib/common.sh
source "$MF_SRC/install/lib/common.sh"
# shellcheck source=lib/webapp.sh
source "$MF_SRC/install/lib/webapp.sh"
# shellcheck source=lib/web.sh
source "$MF_SRC/install/lib/web.sh"

trap 'die "Installer stopped at line $LINENO (see $MF_LOG)"' ERR

usage() {
  cat <<'EOF'
Usage: install.sh [options]

  Without options: install the software and continue in the web interface on port 8080
  (login admin and a one-time password that the installer prints). On a server that is
  already set up it re-applies the settings.

  --setup                 Only that first part: software, database and web interface for the
                          setup wizard; mail services stay off until the wizard installs them

  --hostname NAME         Full host name of this server, e.g. mailfilter01.rhis.nl
  --admin-email ADDRESS   Where alerts and Let's Encrypt notices go
  --domain DOMAIN         First domain to filter, e.g. rhis.nl (optional)
  --destination HOST      Mail server that receives clean mail for --domain, e.g. mail.rhis.nl
  --relay-net CIDR        Server or network allowed to relay out (IPv4 or IPv6). Repeatable
  --relay-port PORT       Extra relay port next to 587 and 465, e.g. 2525. Repeatable
  --ssh-from CIDR         Only allow SSH from this address or network. Repeatable.
                          Without it SSH stays open to the internet (CrowdSec still guards it)
  --web-mode MODE         How the web interface is reached (asked when not given):
                            public    directly on the internet, HTTPS with Let's Encrypt (default)
                            internal  behind a firewall or in a DMZ, HTTPS with a self-made
                                      certificate, no Let's Encrypt request
                            proxy     behind a reverse proxy that does HTTPS (plain HTTP to it)
                            http      plain HTTP, only for a closed management network
  --trusted-proxy CIDR    Reverse proxy address (--web-mode proxy). Repeatable
  --web-url URL           Address users open, on the reverse proxy (--web-mode proxy)
  --web-port PORT         Port of the web interface: HTTPS port for --web-mode internal (default 443),
                          HTTP port for proxy (default 8080) or http (default 80)
  --app-port PORT         Internal port of the web app on 127.0.0.1 (default 18000)
  --web-listen-v4 ADDR    IPv4 address the web interface listens on ("all" or "none"; default all)
  --web-listen-v6 ADDR    IPv6 address the web interface listens on ("all" or "none"; default all)
  --web-from CIDR         Only allow the web interface from here (internal and http). Repeatable
  --web-cert FILE         Own certificate (PEM, full chain) for --web-mode internal
  --web-key FILE          Its private key
  --admin-login NAME      User name of the first web admin (default: admin)
  --admin-password-stdin  Read the first admin's password from stdin (default: a random
                          one-time password; the setup wizard asks for a new one)
  --image                 Prepare a generic image (the Proxmox LXC template): --setup without an
                          admin account; the first boot makes it (appliance/firstboot.sh)
  --skip-certificate      Do not request a Let's Encrypt certificate (DNS not ready yet)
  --non-interactive       Never ask questions; fail when a required value is missing
  --reconfigure           Re-apply everything with the settings saved by the previous
                          install, without questions. Used by updates from the web interface
  -h, --help              Show this help
EOF
}

RELAY_NETS=(); RELAY_PORTS=(); SSH_FROM=(); SKIP_CERT=0; NONINTERACTIVE=0; RECONFIGURE=0
WEB_MODE=""; WEB_PORT=""; APP_PORT=""; WEB_URL=""; TRUSTED_PROXIES=(); WEB_FROM=(); WEB_CERT_IN=""; WEB_KEY_IN=""
HOSTNAME_FQDN=""; ADMIN_EMAIL=""; ADMIN_LOGIN=""; FIRST_DOMAIN=""; FIRST_DEST=""; IMAGE=0; SETUP=0
WEB_LISTEN_V4=""; WEB_LISTEN_V6=""; ADMIN_PASSWORD=""; ADMIN_PASSWORD_STDIN=0; NO_ARGS=0
[[ $# -eq 0 ]] && NO_ARGS=1
while [[ $# -gt 0 ]]; do
  case $1 in
    --hostname) HOSTNAME_FQDN=$2; shift 2 ;;
    --admin-email) ADMIN_EMAIL=$2; shift 2 ;;
    --admin-login) ADMIN_LOGIN=$2; shift 2 ;;
    --image) IMAGE=1; SETUP=1; NONINTERACTIVE=1; SKIP_CERT=1; shift ;;
    --setup) SETUP=1; NONINTERACTIVE=1; shift ;;
    --admin-password-stdin) ADMIN_PASSWORD_STDIN=1; shift ;;
    --web-listen-v4) WEB_LISTEN_V4=$2; shift 2 ;;
    --web-listen-v6) WEB_LISTEN_V6=$2; shift 2 ;;
    --domain) FIRST_DOMAIN=$2; shift 2 ;;
    --destination) FIRST_DEST=$2; shift 2 ;;
    --relay-net) RELAY_NETS+=("$2"); shift 2 ;;
    --relay-port) RELAY_PORTS+=("$2"); shift 2 ;;
    --ssh-from) SSH_FROM+=("$2"); shift 2 ;;
    --web-mode) WEB_MODE=$2; shift 2 ;;
    --trusted-proxy) [[ $2 == - ]] || TRUSTED_PROXIES+=("$2"); shift 2 ;;
    --web-url) WEB_URL=$2; shift 2 ;;
    --web-port) WEB_PORT=$2; shift 2 ;;
    --app-port) APP_PORT=$2; shift 2 ;;
    --web-from) WEB_FROM_ASKED=1; [[ $2 == - ]] || WEB_FROM+=("$2"); shift 2 ;;
    --web-cert) WEB_CERT_IN=$2; shift 2 ;;
    --web-key) WEB_KEY_IN=$2; shift 2 ;;
    --skip-certificate) SKIP_CERT=1; shift ;;
    --non-interactive) NONINTERACTIVE=1; shift ;;
    --reconfigure) RECONFIGURE=1; NONINTERACTIVE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage; die "Unknown option: $1" ;;
  esac
done

# Without options: a new server starts the web setup, a set-up server re-applies its settings.
if [[ $NO_ARGS == 1 ]]; then
  if [[ -f $MF_ETC/mailfilter.env && ! -f $MF_ETC/setup-install-pending ]]; then
    RECONFIGURE=1; NONINTERACTIVE=1
  else
    SETUP=1; NONINTERACTIVE=1
  fi
fi
if [[ $ADMIN_PASSWORD_STDIN == 1 ]]; then
  IFS= read -r ADMIN_PASSWORD || true
  [[ -n $ADMIN_PASSWORD ]] || die "--admin-password-stdin: no password on stdin"
fi

if [[ $SETUP == 1 ]]; then
  # Placeholders until the setup wizard in the web interface sets the real values.
  # The wizard itself is plain HTTP on port 8080; it chooses the real web access.
  HOSTNAME_FQDN=$(sed -n 's/^MF_HOSTNAME=//p' "$MF_ETC/mailfilter.env" 2>/dev/null | tail -1 || true)
  [[ -n $HOSTNAME_FQDN && -f $MF_ETC/setup-install-pending ]] || HOSTNAME_FQDN=mailfilter.localdomain
  ADMIN_EMAIL=admin@$HOSTNAME_FQDN
  WEB_MODE=http; WEB_PORT=8080; WEB_FROM=(); TRUSTED_PROXIES=(); WEB_LISTEN_V4=""; WEB_LISTEN_V6=""
  WEB_FROM_ASKED=1; SKIP_CERT=1
  [[ -n $ADMIN_LOGIN ]] || ADMIN_LOGIN="admin"
  # A random one-time password: a bare server is often directly on the internet, and the
  # wizard on port 8080 is open until the setup is finished. The Proxmox template's first
  # boot passes its own (admin / Mailfilter) with --admin-password-stdin.
  if [[ -z $ADMIN_PASSWORD ]]; then
    ADMIN_PASSWORD=$(head -c 96 /dev/urandom | base64 | tr -dc 'A-HJ-NP-Za-km-z2-9' | cut -c1-16)
    ADMIN_PASSWORD=${ADMIN_PASSWORD:0:4}-${ADMIN_PASSWORD:4:4}-${ADMIN_PASSWORD:8:4}-${ADMIN_PASSWORD:12:4}
  fi
  WEB_MODE_WARNED=1
  if [[ $IMAGE == 0 && -f $MF_ETC/mailfilter.env && ! -f $MF_ETC/setup-install-pending ]]; then
    die "This server is already set up. Run the installer without --setup to re-apply its settings."
  fi
fi

if [[ $RECONFIGURE == 1 ]]; then
  [[ -f $MF_ETC/mailfilter.env ]] || die "--reconfigure needs a previous install ($MF_ETC/mailfilter.env is missing)"
  # Read only the keys we need; never execute the file.
  saved() { sed -n "s/^$1=//p" "$MF_ETC/mailfilter.env" | tail -1; }
  [[ -n $HOSTNAME_FQDN ]] || HOSTNAME_FQDN=$(saved MF_HOSTNAME)
  [[ -n $ADMIN_EMAIL ]] || ADMIN_EMAIL=$(saved MF_ADMIN_EMAIL)
  # Relay networks, ports and domains live in gateway.json (mailfilter-config), so they are kept as they are
  [[ ${#SSH_FROM[@]} -gt 0 ]] || read -r -a SSH_FROM <<<"$(saved MF_SSH_FROM)"
  load_saved_web
fi

printf '\n%sRHIS Mailfilter%s installer\n' "$C_BOLD" "$C_RESET"
printf '%sInstalls an inbound and outbound mail filter gateway on this server.%s\n' "$C_DIM" "$C_RESET"

# ---------------------------------------------------------------------------
step "Checking this server"
[[ $EUID -eq 0 ]] || die "Run this installer as root (sudo)."
install -d -m 0751 "$MF_ETC"; : >>"$MF_LOG"; chmod 0600 "$MF_LOG"
# shellcheck disable=SC1091
source /etc/os-release
[[ ${ID:-} == debian && ${VERSION_ID:-} == 13 ]] || die "This installer needs Debian 13 (trixie). Found: ${PRETTY_NAME:-unknown}."
ok "Debian 13 ($VERSION_CODENAME)"
VIRT=$(container_type)
if [[ $VIRT == lxc ]]; then
  ok "Running in an LXC container (Proxmox)"
  # An unprivileged container may not set the immutable flag that locks the mail archive.
  ATTR_TEST=$(mktemp -d /var/tmp/mf-attr.XXXXXX)
  if chattr +i "$ATTR_TEST" 2>/dev/null; then
    chattr -i "$ATTR_TEST"
  elif [[ $IMAGE == 0 ]]; then
    warn "This container cannot lock archived mail (chattr +i). This only matters for the Archive module; see docs/proxmox.md."
  fi
  rmdir "$ATTR_TEST"
elif [[ $VIRT != none ]]; then
  ok "Running in a $VIRT container"
fi
for p in 25 465 587 80 443; do
  if ss -Hltn "sport = :$p" | grep . >/dev/null && ! systemctl is-active -q postfix caddy 2>/dev/null; then
    USER_OF_PORT=$(ss -Hltnp "sport = :$p" | awk 'NR==1 {print $NF}')
    if [[ $USER_OF_PORT == *exim* || $USER_OF_PORT == *sendmail* ]]; then
      info "Port $p is used by the default mail server ($USER_OF_PORT); Postfix replaces it."
    else
      warn "Port $p is already in use by another program: $USER_OF_PORT"
    fi
  fi
done
PUBLIC_V4=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<NF;i++) if($i=="src") print $(i+1)}' | head -1 || true)
PUBLIC_V6=$(ip -6 route get 2606:4700:4700::1111 2>/dev/null | awk '{for(i=1;i<NF;i++) if($i=="src") print $(i+1)}' | head -1 || true)
ok "IPv4: ${PUBLIC_V4:-none}   IPv6: ${PUBLIC_V6:-none}"
[[ -n $PUBLIC_V6 ]] || warn "No IPv6 address found. Mailfilter works without it, but IPv6 is recommended."

# ---------------------------------------------------------------------------
step "Basic settings"
ask HOSTNAME_FQDN "Host name of this server" "mailfilter01.$(hostname -d 2>/dev/null || echo example.nl)"
[[ $HOSTNAME_FQDN =~ ^[a-z0-9-]+(\.[a-z0-9-]+)+$ ]] || die "Host name must be a full name like mailfilter01.rhis.nl"
ask ADMIN_EMAIL "Admin email address (alerts, certificate notices)" ""
[[ $ADMIN_EMAIL == *@*.* ]] || die "Admin email address is not valid: $ADMIN_EMAIL"
if [[ -z $FIRST_DOMAIN && $NONINTERACTIVE == 0 ]]; then
  ask FIRST_DOMAIN "First domain to filter (empty to add later in the web interface)" "-"
  [[ $FIRST_DOMAIN == "-" ]] && FIRST_DOMAIN=""
fi
if [[ -n $FIRST_DOMAIN ]]; then ask FIRST_DEST "Mail server that receives clean mail for $FIRST_DOMAIN" "mail.$FIRST_DOMAIN"; fi
for n in "${RELAY_NETS[@]}"; do is_ipv4 "$n" || is_ipv6 "$n" || die "Not a valid IP address or network: $n"; done
for p in "${RELAY_PORTS[@]}"; do
  [[ $p =~ ^[0-9]+$ && $p -ge 1 && $p -le 65535 ]] || die "Not a valid port: $p"
  # Postfix listens on every address: a port a local service holds would stop it from starting
  case " 22 25 53 80 143 443 465 587 993 3310 5432 6060 6379 8080 8180 11332 11333 11334 11335 ${WEB_PORT:-} ${APP_PORT:-18000} " in
    *" $p "*) die "Port $p is already used by Mailfilter itself; choose another relay port (for example 2525)" ;;
  esac
done
for n in "${SSH_FROM[@]}"; do is_ipv4 "$n" || is_ipv6 "$n" || die "Not a valid SSH source: $n"; done
ok "Host name: $HOSTNAME_FQDN"
ok "Admin: $ADMIN_EMAIL"
[[ -n $FIRST_DOMAIN ]] && ok "First domain: $FIRST_DOMAIN -> $FIRST_DEST"
ask_web_mode
if [[ -n $WEB_CERT_IN || -n $WEB_KEY_IN ]]; then
  [[ $WEB_MODE == internal ]] || die "--web-cert and --web-key only work with --web-mode internal"
  [[ -s $WEB_CERT_IN && -s $WEB_KEY_IN ]] || die "Certificate or key file not found: $WEB_CERT_IN $WEB_KEY_IN"
fi
ok "Web interface: $WEB_URL ($WEB_MODE)"

cat >"$MF_ETC/mailfilter.env" <<EOF
# Written by the installer on $(date -I). Read by the Mailfilter services.
MF_HOSTNAME=$HOSTNAME_FQDN
MF_ADMIN_EMAIL=$ADMIN_EMAIL
MF_PUBLIC_V4=$PUBLIC_V4
MF_PUBLIC_V6=$PUBLIC_V6
MF_SOURCE=$MF_SRC
MF_SSH_FROM=${SSH_FROM[*]}
$(web_env_lines)
EOF
chmod 0640 "$MF_ETC/mailfilter.env"

# ---------------------------------------------------------------------------
step "Setting the host name"
if [[ $SETUP == 1 ]]; then
  info "Follows in the setup wizard."
else
if ! hostnamectl set-hostname "$HOSTNAME_FQDN" >>"$MF_LOG" 2>&1; then
  # Containers often have no systemd-hostnamed
  echo "$HOSTNAME_FQDN" >/etc/hostname
  hostname "$HOSTNAME_FQDN" 2>/dev/null || true
fi
# Proxmox writes /etc/hostname at every start of a container; keep the real name once it is set.
[[ $VIRT == lxc && $HOSTNAME_FQDN != *.localdomain ]] && touch /etc/.pve-ignore.hostname
SHORT=${HOSTNAME_FQDN%%.*}
backup_file /etc/hosts
# Rewritten in place (not sed -i): in containers /etc/hosts can be a bind mount.
HOSTS_TMP=$(mktemp)
grep -v "[[:space:]]$HOSTNAME_FQDN\([[:space:]]\|$\)" /etc/hosts >"$HOSTS_TMP" || true
{ [[ -n $PUBLIC_V4 ]] && echo "$PUBLIC_V4 $HOSTNAME_FQDN $SHORT"; [[ -n $PUBLIC_V6 ]] && echo "$PUBLIC_V6 $HOSTNAME_FQDN $SHORT"; } >>"$HOSTS_TMP"
cat "$HOSTS_TMP" >/etc/hosts; rm -f "$HOSTS_TMP"
echo "$HOSTNAME_FQDN" >/etc/mailname
ok "$HOSTNAME_FQDN"
fi

# ---------------------------------------------------------------------------
step "Installing packages (this takes a few minutes)"
export DEBIAN_FRONTEND=noninteractive
# PostgreSQL takes the encoding of its first cluster from the locale; minimal containers have none.
[[ $(locale charmap 2>/dev/null) == UTF-8 ]] || export LANG=C.UTF-8 LC_ALL=C.UTF-8
echo "postfix postfix/main_mailer_type select No configuration" | debconf-set-selections
echo "postfix postfix/mailname string $HOSTNAME_FQDN" | debconf-set-selections
PKGS=(postfix postfix-lmdb postfix-ldap rspamd redis-server clamav-daemon clamav-freshclam dovecot-core dovecot-imapd
      unbound dns-root-data caddy certbot nftables unattended-upgrades postgresql ssl-cert
      python3 python3-venv python3-psycopg python3-dnspython python3-httpx python3-cryptography
      nodejs npm sudo git zstd gnupg openssh-client curl dnsutils ca-certificates jq e2fsprogs crowdsec
      fail2ban python3-systemd snmpd)
# Only what is missing: the Proxmox template has everything, so its setup works without the
# Debian mirrors (security updates come from unattended-upgrades).
MISSING=()
for p in "${PKGS[@]}"; do
  [[ $(dpkg-query -W -f='${Status}' "$p" 2>/dev/null) == *'install ok installed'* ]] || MISSING+=("$p")
done
if [[ ${#MISSING[@]} -gt 0 ]]; then
  info "Installing: ${MISSING[*]}"
  run apt-get update
  run apt-get install -y --no-install-recommends "${MISSING[@]}"
else
  ok "All ${#PKGS[@]} packages are already installed"
fi
# Postfix replaces Debian's default Exim; clean up what is left of it
if dpkg -l 'exim4*' 2>/dev/null | grep '^[ri]i' >/dev/null; then run apt-get purge -y 'exim4*'; fi
if [[ $(dpkg-query -W -f='${Status}' crowdsec-firewall-bouncer 2>/dev/null) == *'install ok installed'* ]]; then
  :
elif apt-cache show crowdsec-firewall-bouncer >/dev/null 2>&1; then
  run apt-get install -y --no-install-recommends crowdsec-firewall-bouncer
else
  warn "crowdsec-firewall-bouncer not in the Debian archive; CrowdSec detects attacks but cannot block them yet."
fi
ok "Packages installed"
# CrowdSec's local API listens on 127.0.0.1:8080 by default: the port of the setup wizard
# (and of the web interface in http mode). It moves to 127.0.0.1:8180, together with the
# address its own tools (cscli, the firewall bouncer) use to reach it.
crowdsec_api_port() {
  local f
  [[ -f /etc/crowdsec/config.yaml ]] || return 0
  sed -i -E 's#^([[:space:]]*listen_uri:[[:space:]]*)127\.0\.0\.1:8080[[:space:]]*$#\1127.0.0.1:8180#' /etc/crowdsec/config.yaml
  for f in /etc/crowdsec/local_api_credentials.yaml /etc/crowdsec/bouncers/crowdsec-firewall-bouncer.yaml; do
    [[ -f $f ]] && sed -i -E 's#(https?://)(127\.0\.0\.1|localhost):8080/?#\1127.0.0.1:8180/#' "$f"
  done
  return 0
}
crowdsec_api_port
if [[ $SETUP == 1 ]]; then
  # The mail services stay off until the setup wizard has chosen how this server works.
  for u in postfix rspamd dovecot clamav-daemon clamav-freshclam crowdsec crowdsec-firewall-bouncer unbound; do
    systemctl disable --now "$u" >>"$MF_LOG" 2>&1 || true
  done
  ok "Mail services stay off until the setup in the web interface installs them"
fi

# ---------------------------------------------------------------------------
if [[ $SETUP == 0 ]]; then
step "Local DNS resolver (needed for blocklists)"
render "$TPL/unbound/mailfilter.conf" /etc/unbound/unbound.conf.d/mailfilter.conf
# DNSSEC trust anchor; unbound-anchor exits 1 when it (re)wrote the file, which is fine
install -d -o unbound -g unbound /var/lib/unbound
[[ -s /var/lib/unbound/root.key ]] || cp /usr/share/dns/root.key /var/lib/unbound/root.key
# Debian 13 ships unbound-anchor as a separate package; the copy from dns-root-data is enough without it
if command -v unbound-anchor >/dev/null; then
  unbound-anchor -a /var/lib/unbound/root.key >>"$MF_LOG" 2>&1 || true
fi
chown unbound:unbound /var/lib/unbound/root.key 2>/dev/null || true
run unbound-checkconf
run systemctl enable --now unbound
run systemctl restart unbound
if systemctl is-active -q systemd-resolved; then
  install -d /etc/systemd/resolved.conf.d
  printf '[Resolve]\nDNS=127.0.0.1 ::1\nDNSStubListener=no\n' >/etc/systemd/resolved.conf.d/mailfilter.conf
  run systemctl restart systemd-resolved
  ln -sf /run/systemd/resolve/resolv.conf /etc/resolv.conf
else
  backup_file /etc/resolv.conf
  printf '# Managed by Mailfilter\nnameserver 127.0.0.1\nnameserver ::1\noptions edns0 trust-ad\n' >/etc/resolv.conf
fi
# Proxmox writes resolv.conf at every start of a container; blocklists need the own resolver.
[[ $VIRT == lxc ]] && touch /etc/.pve-ignore.resolv.conf
dig +short +time=3 rhis.nl @127.0.0.1 >/dev/null || die "The local resolver does not answer. Check outbound DNS (port 53) from this server."
ok "unbound answers on 127.0.0.1 and ::1"
fi  # not in --setup

# ---------------------------------------------------------------------------
step "Mailfilter lists and maps"
install -d -m 0755 "$MF_ETC/postfix" "$MF_ETC/rspamd"
install -d -m 0750 -o root -g _rspamd /var/lib/rspamd/dkim
install -d -m 0755 "$MF_ETC/nftables"
# Domains, relay networks, extra relay ports and throttling are written by
# mailfilter-config (step "Domains, relay access and throttling" below, and the
# web interface). Here we only make sure every file exists so Postfix can start.
touch "$MF_ETC/relay_networks.list" "$MF_ETC/nftables/relay_ports.nft"
for f in relay_domains transport sender_block tls_policy recipient_verify relay_recipients archive_bcc; do touch "$MF_ETC/postfix/$f"; done
for f in relay_networks.cidr client_block.cidr postscreen_access.cidr mailtrap.cidr mailtrap_sasl cloud_relay.cidr; do touch "$MF_ETC/postfix/$f"; done
# Mailtrap: caught mail of test environments (filled by the web interface)
[[ -f $MF_ETC/dovecot-mailtrap.conf ]] || echo "# Managed by Mailfilter (Mailtrap). No mailbox allows IMAP." >"$MF_ETC/dovecot-mailtrap.conf"
for f in allow_from allow_domain allow_ip allow_from_re block_from block_domain block_ip block_from_re antivirus_skip dkim_selectors local_addrs arc_trusted; do touch "$MF_ETC/rspamd/$f.map"; done
cp "$TPL/postfix/dnsbl_reply" "$MF_ETC/postfix/dnsbl_reply"
cp "$TPL/postfix/bounce.cf" "$MF_ETC/postfix/bounce.cf"
ok "Lists and maps in $MF_ETC"

# ---------------------------------------------------------------------------
step "Firewall (nftables, IPv4 and IPv6)"
configure_firewall
ok "Open: SSH, 25, 465, 587 and the web interface; manage it under Security > Firewall"

# ---------------------------------------------------------------------------
step "HTTPS certificate (Let's Encrypt)"
web_certificate

# ---------------------------------------------------------------------------
# Passwords of this server (database, Rspamd, sessions); made once, kept on every re-run
SECRETS=$MF_ETC/secrets.env
touch "$SECRETS"; chmod 0600 "$SECRETS"
# shellcheck disable=SC1090
source "$SECRETS"

if [[ $SETUP == 0 ]]; then
step "Mail server (Postfix)"
backup_file /etc/postfix/main.cf; backup_file /etc/postfix/master.cf
HOSTNAME=$HOSTNAME_FQDN
render "$TPL/postfix/main.cf" /etc/postfix/main.cf
render "$TPL/postfix/master.cf" /etc/postfix/master.cf
if [[ $HAVE_CERT == 0 ]]; then
  # No certificate yet: use the snakeoil certificate so Postfix can still start.
  run apt-get install -y ssl-cert
  postconf -e "smtpd_tls_chain_files = /etc/ssl/private/ssl-cert-snakeoil.key, /etc/ssl/certs/ssl-cert-snakeoil.pem"
  warn "Postfix uses a temporary self-signed certificate until Let's Encrypt succeeds."
fi
for f in relay_domains transport sender_block tls_policy recipient_verify relay_recipients mailtrap_sasl archive_bcc; do run postmap "hash:$MF_ETC/postfix/$f"; done
# A bare install with "No configuration" has no /etc/aliases; route system mail to the admin.
[[ -f /etc/aliases ]] || printf 'postmaster: root\nabuse: root\nroot: %s\n' "$ADMIN_EMAIL" >/etc/aliases
run newaliases
run postfix check
run systemctl enable postfix
run systemctl restart postfix
ok "Listening on 25 (inbound), 587 and 465 (relay)"
fi  # not in --setup

# ---------------------------------------------------------------------------
if [[ $SETUP == 0 ]]; then
step "SMTP accounts for relay (Dovecot)"
touch "$MF_ETC/smtp-users"; chown root:dovecot "$MF_ETC/smtp-users"; chmod 0640 "$MF_ETC/smtp-users"
touch "$MF_ETC/mailtrap-users"; chown root:dovecot "$MF_ETC/mailtrap-users"; chmod 0640 "$MF_ETC/mailtrap-users"
backup_file /etc/dovecot/dovecot.conf
render "$TPL/dovecot/dovecot.conf" /etc/dovecot/dovecot.conf
run doveconf -n
run systemctl enable dovecot
run systemctl restart dovecot
ok "Password check for SMTP accounts is ready"
fi  # not in --setup

# ---------------------------------------------------------------------------
if [[ $SETUP == 0 ]]; then
step "Virus scanner (ClamAV)"
run systemctl enable --now clamav-freshclam
# Debian 13 also ships a one-shot freshclam timer; next to the freshclam daemon it only
# fails on the daemon's log lock (a "failed" unit every day) and adds nothing.
if systemctl list-unit-files clamav-freshclam-once.timer >/dev/null 2>&1; then
  systemctl disable --now clamav-freshclam-once.timer >/dev/null 2>&1 || true
  systemctl reset-failed clamav-freshclam-once.service >/dev/null 2>&1 || true
fi
if [[ $IMAGE == 1 ]]; then
  info "Virus definitions are downloaded at the first boot."
elif [[ ! -s /var/lib/clamav/main.cvd && ! -s /var/lib/clamav/main.cld ]]; then
  info "Downloading virus definitions"
  systemctl stop clamav-freshclam
  # A busy ClamAV mirror must not stop the whole install: freshclam keeps trying by itself.
  freshclam --quiet >>"$MF_LOG" 2>&1 || warn "Could not download the virus definitions yet; freshclam keeps trying, ClamAV starts once they are there."
  systemctl start clamav-freshclam
fi
run systemctl enable clamav-daemon
if [[ $IMAGE == 1 || ! ( -s /var/lib/clamav/main.cvd || -s /var/lib/clamav/main.cld ) ]]; then
  systemctl restart clamav-daemon >>"$MF_LOG" 2>&1 || true
  ok "ClamAV installed"
else
  run systemctl restart clamav-daemon
  ok "ClamAV running"
fi
fi  # not in --setup

# ---------------------------------------------------------------------------
if [[ $SETUP == 0 ]]; then
step "Spam filter (Rspamd)"
run systemctl enable --now redis-server
if [[ -z ${RSPAMD_PASSWORD:-} ]]; then RSPAMD_PASSWORD=$(gen_secret 32); echo "RSPAMD_PASSWORD=$RSPAMD_PASSWORD" >>"$SECRETS"; fi
RSPAMD_PASSWORD_HASH=$(rspamadm pw -q -p "$RSPAMD_PASSWORD")
for f in "$TPL"/rspamd/local.d/*; do
  name=$(basename "$f")
  render "$f" "/etc/rspamd/local.d/$name" 0640
  chgrp _rspamd "/etc/rspamd/local.d/$name"
done
install -d -m 0755 /etc/rspamd/lua.local.d
render "$TPL/rspamd/lua.local.d/mailfilter_reports.lua" /etc/rspamd/lua.local.d/mailfilter_reports.lua 0640
chgrp _rspamd /etc/rspamd/lua.local.d/mailfilter_reports.lua
touch "$MF_ETC/rspamd/ratelimit_overrides.conf"
if [[ -n $FIRST_DOMAIN ]]; then
  SEL=mf$(date +%Y)
  if [[ ! -f /var/lib/rspamd/dkim/$FIRST_DOMAIN.$SEL.key ]]; then
    rspamadm dkim_keygen -b 2048 -s "$SEL" -d "$FIRST_DOMAIN" -k "/var/lib/rspamd/dkim/$FIRST_DOMAIN.$SEL.key" >"$MF_ETC/dkim-$FIRST_DOMAIN.$SEL.txt"
    chown _rspamd:_rspamd "/var/lib/rspamd/dkim/$FIRST_DOMAIN.$SEL.key"; chmod 0640 "/var/lib/rspamd/dkim/$FIRST_DOMAIN.$SEL.key"
  fi
  grep -q "^$FIRST_DOMAIN " "$MF_ETC/rspamd/dkim_selectors.map" || echo "$FIRST_DOMAIN $SEL" >>"$MF_ETC/rspamd/dkim_selectors.map"
fi
run rspamadm configtest
run systemctl enable rspamd
run systemctl restart rspamd
ok "Rspamd running as milter on 127.0.0.1:11332"
fi  # not in --setup

# ---------------------------------------------------------------------------
step "Database (PostgreSQL)"
run systemctl enable --now postgresql
if [[ -z ${DB_PASSWORD:-} ]]; then DB_PASSWORD=$(gen_secret 32); echo "DB_PASSWORD=$DB_PASSWORD" >>"$SECRETS"; fi
if ! runuser -u postgres -- psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='mailfilter'" | grep 1 >/dev/null; then
  runuser -u postgres -- psql -q -c "CREATE ROLE mailfilter LOGIN PASSWORD '$DB_PASSWORD'"
else
  # Keeps the role in step with secrets.env, also after restoring a backup onto a new server
  runuser -u postgres -- psql -q -c "ALTER ROLE mailfilter LOGIN PASSWORD '$DB_PASSWORD'"
fi
# Always UTF-8, also when the server has no UTF-8 locale (minimal containers, LXC): PostgreSQL
# would otherwise create the database as SQL_ASCII.
DB_ENCODING=$(runuser -u postgres -- psql -tAc "SELECT pg_encoding_to_char(encoding) FROM pg_database WHERE datname='mailfilter'")
if [[ -n $DB_ENCODING && $DB_ENCODING != UTF8 ]]; then
  DB_TABLES=$(runuser -u postgres -- psql -d mailfilter -tAc "SELECT count(*) FROM pg_tables WHERE schemaname='public'")
  if [[ ${DB_TABLES:-1} == 0 ]]; then
    info "Database 'mailfilter' is empty and uses $DB_ENCODING; creating it again as UTF-8"
    runuser -u postgres -- dropdb mailfilter
    DB_ENCODING=""
  else
    warn "Database 'mailfilter' uses $DB_ENCODING instead of UTF-8. It keeps working; convert it with a backup and restore when convenient."
  fi
fi
if [[ -z $DB_ENCODING ]]; then
  runuser -u postgres -- createdb -O mailfilter -E UTF8 -T template0 --locale=C.UTF-8 mailfilter
fi
ok "Database 'mailfilter' ready"

# ---------------------------------------------------------------------------
step "Web app"
WEB_ADMIN_PASSWORD=""
install_webapp
# Link protection: Rspamd signs the click links in incoming mail, the web app checks them.
LINK_KEY=$MF_ETC/link-protection.key
if [[ ! -s $LINK_KEY ]]; then
  install -m 0440 -o _rspamd -g mailfilter /dev/null "$LINK_KEY"
  gen_secret 64 >"$LINK_KEY"
fi
chown _rspamd:mailfilter "$LINK_KEY"; chmod 0440 "$LINK_KEY"

# ---------------------------------------------------------------------------
if [[ $SETUP == 0 ]]; then
step "Mail trace log collector"
install -m 0600 /dev/null "$MF_ETC/tracer.env"
printf 'MAILFILTER_DB=host=127.0.0.1 dbname=mailfilter user=mailfilter password=%s\n' "$DB_PASSWORD" >"$MF_ETC/tracer.env"
render "$TPL/systemd/mailfilter-tracer.service" /etc/systemd/system/mailfilter-tracer.service
run systemctl daemon-reload
run systemctl enable mailfilter-tracer
run systemctl restart mailfilter-tracer
ok "Postfix and Rspamd logs flow into the mail trace"
fi  # not in --setup

# ---------------------------------------------------------------------------
if [[ $SETUP == 0 ]]; then
step "Domains, relay access and throttling"
# Starts /etc/mailfilter/gateway.json on the first run (taking over lists from older
# installs), adds what was given on the command line, and applies it. On a re-run it
# puts back what the templates above overwrote (extra listeners, per-domain queues).
SEED_ARGS=()
for n in "${RELAY_NETS[@]}"; do SEED_ARGS+=(--relay-net "$n"); done
for p in "${RELAY_PORTS[@]}"; do SEED_ARGS+=(--relay-port "$p"); done
[[ -n $FIRST_DOMAIN ]] && SEED_ARGS+=(--domain "$FIRST_DOMAIN" --destination "$FIRST_DEST")
run "$MF_SRC/backend/bin/mailfilter-config" seed "${SEED_ARGS[@]}"
ok "$(jq '.relay_networks | length' "$MF_ETC/gateway.json" 2>/dev/null || echo 0) relay network(s), $(jq '.domains | length' "$MF_ETC/gateway.json" 2>/dev/null || echo 0) domain(s), extra relay ports: $(jq -r '[.relay_ports[].port] | join(", ")' "$MF_ETC/gateway.json" 2>/dev/null || true)"
# The web app (user mailfilter) applies changes through this one command as root, nothing else.
# It goes through systemd-run so it runs outside the web app's sandbox (read-only /etc).
# sudo only stays safe if the web app cannot change the code it runs, so keep it root-owned.
chown -R root:root "$MF_SRC/backend/bin" "$MF_SRC/backend/mailfilter_config"
chmod -R go-w "$MF_SRC/backend/bin" "$MF_SRC/backend/mailfilter_config"
SUDOERS_TMP=$(mktemp)
# Second line: a cluster node exports and imports DKIM keys, so all nodes sign with the same key.
MFC_BIN=$(readlink -f "$MF_SRC/backend/bin/mailfilter-config")
printf '# Managed by Mailfilter\nmailfilter ALL=(root) NOPASSWD: /usr/bin/systemd-run --quiet --pipe --wait --collect --service-type=exec %s apply --stdin --json\nmailfilter ALL=(root) NOPASSWD: /usr/bin/systemd-run --quiet --pipe --wait --collect --service-type=exec %s dkim --stdin --json\n' \
  "$MFC_BIN" "$MFC_BIN" >"$SUDOERS_TMP"
run visudo -cf "$SUDOERS_TMP"
install -m 0440 -o root -g root "$SUDOERS_TMP" /etc/sudoers.d/mailfilter-config
rm -f "$SUDOERS_TMP"
# Write the gateway again from the web app's database, so rules that came with an
# update (e.g. the sender lock for customer relay IPs) take effect right away.
if runuser -u mailfilter -- "$MF_VENV/bin/mailfilter-admin" gateway-apply >>"$MF_LOG" 2>&1; then
  ok "Gateway configuration written from the web app"
else
  warn "Could not write the gateway configuration from the web app; see $MF_LOG"
fi
fi  # not in --setup

# ---------------------------------------------------------------------------
step "Import from Proxmox Mail Gateway"
# The web app (sandboxed, /etc read-only) queues uploads here; a root oneshot
# applies them. The web app may start exactly that one unit through sudo.
install -d -o mailfilter -g mailfilter -m 0750 /var/lib/mailfilter/pmg-import
render "$TPL/systemd/mailfilter-pmg-import.service" /etc/systemd/system/mailfilter-pmg-import.service
run systemctl daemon-reload
install -m 0440 "$TPL/sudoers-pmg-import" /etc/sudoers.d/mailfilter-pmg-import
visudo -cqf /etc/sudoers.d/mailfilter-pmg-import || { rm -f /etc/sudoers.d/mailfilter-pmg-import; die "sudoers rule for the PMG import is invalid"; }
ok "PMG backups can be imported in the web interface (or: $MF_SRC/backend/bin/mailfilter-pmg-import)"

# ---------------------------------------------------------------------------
if [[ $SETUP == 0 ]]; then
step "Intrusion protection (CrowdSec)"
install -D -m 0644 "$TPL/crowdsec/acquis-mailfilter.yaml" /etc/crowdsec/acquis.d/mailfilter.yaml
# A fresh hub index first: an old one makes downloads fail with "invalid download hash"
cscli hub update >>"$MF_LOG" 2>&1 || warn "Could not update the CrowdSec hub index"
# The shared blocklist of the CrowdSec network (a server from the Proxmox template registers here)
cscli capi status >>"$MF_LOG" 2>&1 || cscli capi register >>"$MF_LOG" 2>&1 || warn "Could not register with the CrowdSec network"
for c in crowdsecurity/linux crowdsecurity/sshd crowdsecurity/postfix crowdsecurity/dovecot; do
  cscli collections install "$c" >>"$MF_LOG" 2>&1 || warn "Could not install CrowdSec collection $c"
done
run systemctl enable crowdsec
run systemctl restart crowdsec
if systemctl list-unit-files crowdsec-firewall-bouncer.service >/dev/null 2>&1; then
  systemctl enable --now crowdsec-firewall-bouncer >>"$MF_LOG" 2>&1 || warn "CrowdSec bouncer did not start"
fi
ok "CrowdSec watching SSH, Postfix and Dovecot"
fi  # not in --setup

# ---------------------------------------------------------------------------
step "Automatic security updates"
install -m 0644 "$TPL/apt/20auto-upgrades" /etc/apt/apt.conf.d/20auto-upgrades
install -m 0644 "$TPL/apt/52mailfilter-unattended" /etc/apt/apt.conf.d/52mailfilter-unattended
ok "Debian security updates install every night"

# ---------------------------------------------------------------------------
step "Web interface (Caddy)"
# While the setup wizard is open, its own address (port 8080) stays available as well.
if [[ $WEB_MODE != public || $HAVE_CERT == 1 || -f $MF_ETC/setup-wizard-pending ]]; then
  configure_web
else
  warn "No certificate yet, so the web interface is not published. Re-run the installer after DNS is in place."
fi

# ---------------------------------------------------------------------------
step "Updates and backups"
render "$TPL/mailfilterctl.wrapper" /usr/local/sbin/mailfilterctl 0755
# The admin command on the shell: mailfilter reset-password, mailfilter status, ...
render "$TPL/mailfilter.cmd" /usr/local/sbin/mailfilter 0755
install -d -m 0700 /var/lib/mailfilterctl /var/backups/mailfilter
# Executables here get every system event (failed backups, updates) as JSON; see ops/mailfilterctl/events.py
install -d -m 0755 -o root -g root "$MF_ETC/hooks.d"
install -m 0644 "$TPL/systemd/mailfilter-backup.service" /etc/systemd/system/mailfilter-backup.service
install -m 0644 "$TPL/systemd/mailfilter-backup.timer" /etc/systemd/system/mailfilter-backup.timer
install -m 0644 "$TPL/systemd/mailfilter-tasks.service" /etc/systemd/system/mailfilter-tasks.service
install -m 0644 "$TPL/systemd/mailfilter-tasks.timer" /etc/systemd/system/mailfilter-tasks.timer
install -m 0440 "$TPL/sudoers-mailfilterctl" /etc/sudoers.d/mailfilterctl
visudo -cqf /etc/sudoers.d/mailfilterctl || { rm -f /etc/sudoers.d/mailfilterctl; die "sudoers rule for mailfilterctl is invalid"; }
run systemctl daemon-reload
# Writes the timer schedule from $MF_ETC/backup.json (created with defaults on first run)
run /usr/local/sbin/mailfilterctl backup schedule
# Scheduled tasks (System > Scheduled tasks): app update, apt upgrade, apt dist-upgrade
run systemctl enable --now mailfilter-tasks.timer
head -1 "$MF_SRC/VERSION" >"$MF_ETC/version" 2>/dev/null || echo "0.0.0" >"$MF_ETC/version"
git -c safe.directory="$MF_SRC" -C "$MF_SRC" rev-parse --abbrev-ref HEAD 2>/dev/null >"$MF_ETC/branch" || echo "test" >"$MF_ETC/branch"
ok "Version $(cat "$MF_ETC/version") ($(cat "$MF_ETC/branch")), daily backup at $(jq -r .time "$MF_ETC/backup.json") to /var/backups/mailfilter"

# ---------------------------------------------------------------------------
step "SNMP monitoring"
# Off until it is set up under System > SNMP; after an update the saved settings are written again.
chmod 0755 "$MF_SRC/backend/bin/mf-snmp-agent"
if /usr/local/sbin/mailfilterctl snmp reapply >>"$MF_LOG" 2>&1; then
  ok "SNMP: $(jq -r 'if .enabled then "on, port \(.port)" else "off (System > SNMP)" end' "$MF_ETC/snmp.json" 2>/dev/null || echo off)"
else
  warn "Could not apply the SNMP settings; see $MF_LOG"
fi

# ---------------------------------------------------------------------------
if [[ $SETUP == 0 ]]; then
step "Blocklist monitoring"
install -d -m 0755 /var/lib/mailfilter
for u in mailfilter-blacklist.service mailfilter-blacklist.timer; do
  render "$TPL/systemd/$u" "/etc/systemd/system/$u" 0644
done
run systemctl daemon-reload
run systemctl enable --now mailfilter-blacklist.timer
# First check right away, so the dashboard has a status from the start
systemctl start --no-block mailfilter-blacklist.service >>"$MF_LOG" 2>&1 || true
ok "Own IPv4 and IPv6 addresses are checked against the blocklists every 15 minutes"
fi  # not in --setup

# ---------------------------------------------------------------------------
if [[ $SETUP == 1 ]]; then
  # The setup wizard (web interface) installs the rest with the settings chosen there.
  touch "$MF_ETC/setup-install-pending" "$MF_ETC/setup-wizard-pending"
  if [[ $IMAGE == 1 ]]; then
    # The image is generalised by appliance/generalize.sh; the first boot makes the admin account.
    printf '\n%s%sImage prepared.%s Run appliance/generalize.sh next.\n' "$C_BOLD" "$C_OK" "$C_RESET"
    exit 0
  fi
  printf '\n%s%sReady for the setup.%s Open the web interface and follow the wizard:\n\n' "$C_BOLD" "$C_OK" "$C_RESET"
  [[ -n $PUBLIC_V4 ]] && echo "  http://$PUBLIC_V4:8080/"
  [[ -n $PUBLIC_V6 ]] && echo "  http://[$PUBLIC_V6]:8080/"
  if [[ -s $MF_ETC/initial-admin-password ]]; then
    echo
    echo "  Username:  $(cat "$MF_ETC/initial-admin-login" 2>/dev/null || echo admin)"
    echo "  Password:  $(cat "$MF_ETC/initial-admin-password")"
  fi
  echo
  echo "The wizard asks for a new password first. The first password is also in $MF_ETC/initial-admin-password"
  echo "until the setup is finished. Forgot it later? Run: mailfilter reset-password"
  if [[ -f $MF_ETC/appliance ]]; then bash "$MF_SRC/appliance/issue.sh" || true; fi
  exit 0
fi
# The setup wizard started this full install: from here on the mail services run.
rm -f "$MF_ETC/setup-install-pending"

step "Self-test"
FAILED=0
for s in unbound postfix rspamd clamav-daemon redis-server dovecot postgresql nftables fail2ban crowdsec caddy mailfilter-tracer mailfilter-web \
         mailfilter-backup.timer mailfilter-tasks.timer mailfilter-abuse.timer mailfilter-notify.timer mailfilter-cluster.timer mailfilter-archive.timer mailfilter-sysstats.timer \
         mailfilter-blacklist.timer mailfilter-dkim-rotate.timer mailfilter-quarantine-report.timer mailfilter-monthly-report.timer; do
  [[ $s == caddy && $WEB_MODE == public && $HAVE_CERT == 0 ]] && continue
  if systemctl is-active -q "$s"; then ok "$s"; else warn "$s is not running"; FAILED=1; fi
done
for p in 25 465 587 "${RELAY_PORTS[@]}"; do
  if ss -Hltn "sport = :$p" | grep . >/dev/null; then ok "Port $p listening"; else warn "Nothing listens on port $p"; FAILED=1; fi
done

# ---------------------------------------------------------------------------
step "DNS check"
# The same checks as the DNS toolbox: A and AAAA of the host name, and PTR of each address.
# Addresses are compared as IPs, so 2001:db8::1 and 2001:0db8:0::1 count as equal.
DNS_TODO=0
check_address() {  # check_address TYPE ADDRESS
  local type=$1 addr=$2 found ptr a match=0
  if is_private_ip "$addr"; then
    info "$addr is a private address (behind NAT or in a lab): check the public address in the DNS toolbox."
    return 0
  fi
  found=$(dig +short +time=3 "$type" "$HOSTNAME_FQDN" @127.0.0.1 2>/dev/null | grep -v '\.$' || true)
  for a in $found; do same_ip "$a" "$addr" && match=1; done
  if [[ $match == 1 ]]; then ok "$type $HOSTNAME_FQDN -> $addr"
  else warn "$type record of $HOSTNAME_FQDN does not point to $addr (found: ${found:-nothing})"; DNS_TODO=1; fi
  ptr=$(dig +short +time=3 -x "$addr" @127.0.0.1 2>/dev/null | head -1 || true)
  if [[ ${ptr%.} == "$HOSTNAME_FQDN" ]]; then ok "PTR $addr -> $HOSTNAME_FQDN"
  else warn "PTR of $addr is '${ptr%.}', not $HOSTNAME_FQDN: ask your hosting provider to set it"; DNS_TODO=1; fi
}
if [[ $HOSTNAME_FQDN == *.localdomain ]]; then
  info "Skipped: the host name is not set yet (web interface: setup wizard)."
else
  [[ -n $PUBLIC_V4 ]] && check_address A "$PUBLIC_V4"
  [[ -n $PUBLIC_V6 ]] && check_address AAAA "$PUBLIC_V6"
fi

# ---------------------------------------------------------------------------
printf '\n%s%sDone.%s ' "$C_BOLD" "$C_OK" "$C_RESET"
[[ $FAILED == 0 ]] && echo "Mailfilter is running." || echo "Mailfilter is installed, but check the warnings above."
if [[ $DNS_TODO == 1 || -n $FIRST_DOMAIN ]]; then
  printf '\n%sDNS records to add%s (see also the DNS toolbox in the web interface)\n' "$C_BOLD" "$C_RESET"
  echo "  A     $HOSTNAME_FQDN     ${PUBLIC_V4:-<IPv4>}"
  [[ -n $PUBLIC_V6 ]] && echo "  AAAA  $HOSTNAME_FQDN     $PUBLIC_V6"
  echo "  PTR   ask your hosting provider: ${PUBLIC_V4:-<IPv4>}${PUBLIC_V6:+ and $PUBLIC_V6} -> $HOSTNAME_FQDN"
fi
if [[ -n $FIRST_DOMAIN ]]; then
  echo "  SPF   add to $FIRST_DOMAIN:   ip4:${PUBLIC_V4:-<IPv4>}${PUBLIC_V6:+ ip6:$PUBLIC_V6}"
  echo "  DKIM  $(tr -s ' \n\t' ' ' <"$MF_ETC/dkim-$FIRST_DOMAIN.$SEL.txt" | sed 's/  */ /g')"
  echo "  MX    $FIRST_DOMAIN -> $HOSTNAME_FQDN  (only at go-live)"
fi
# Also show it on later runs until it is removed: an earlier run may have stopped before this point.
[[ -z $WEB_ADMIN_PASSWORD && -s $MF_ETC/initial-admin-password ]] && WEB_ADMIN_PASSWORD=$(<"$MF_ETC/initial-admin-password")
if [[ -n $WEB_ADMIN_PASSWORD ]]; then
  WEB_ADMIN_LOGIN=$(cat "$MF_ETC/initial-admin-login" 2>/dev/null || echo "$ADMIN_EMAIL")
  printf '\n%sWeb interface login%s  %s\n' "$C_BOLD" "$C_RESET" "$WEB_URL"
  echo "  User:     $WEB_ADMIN_LOGIN"
  echo "  Password: $WEB_ADMIN_PASSWORD   (also in $MF_ETC/initial-admin-password; change it after logging in, then delete that file)"
fi
echo
echo "Log of this install: $MF_LOG"
# Proxmox template: the console shows the address (and the first login until the wizard is done)
if [[ -f $MF_ETC/appliance ]]; then bash "$MF_SRC/appliance/issue.sh" || true; fi
