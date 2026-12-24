#!/usr/bin/env bash
# Renders every template with sample values and checks it with the real
# tools from Debian 13. Runs in a plain debian:trixie container (no systemd):
#   docker run --rm -v "$PWD":/src debian:trixie /src/install/tests/validate-configs.sh
# shellcheck disable=SC2034
set -Eeuo pipefail
SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
TPL=$SRC/install/templates
MF_LOG=/tmp/validate.log
# shellcheck source=install/lib/common.sh
source "$SRC/install/lib/common.sh"
MF_LOG=/tmp/validate.log

export DEBIAN_FRONTEND=noninteractive
echo "postfix postfix/main_mailer_type select No configuration" | debconf-set-selections
apt-get update -qq
# FTP/FTPS tests need pyftpdlib as a test server; they run in the mailfilterctl CI job with the PyPI release,
# because the Debian package hangs on repeated TLS logins. SFTP and encryption are tested here on Debian 13.
apt-get install -y -qq --no-install-recommends postfix postfix-lmdb postfix-ldap rspamd dovecot-core dovecot-imapd unbound dns-root-data caddy nftables ssl-cert ca-certificates python3 \
  sudo systemd python3-pytest zstd git gnupg openssh-client openssh-server fail2ban python3-systemd snmpd snmp >/dev/null
echo "Versions: $(dpkg-query -W -f='${Package} ${Version}, ' postfix rspamd dovecot-core caddy unbound nftables fail2ban)"

fail=0
check() { local name=$1; shift; if "$@" >/tmp/check.out 2>&1; then echo "PASS $name"; else echo "FAIL $name"; sed 's/^/     /' /tmp/check.out | head -40; fail=1; fi; }

HOSTNAME=mailfilter01.example.nl
MF_SRC=$SRC
install -d /etc/mailfilter/postfix /etc/mailfilter/rspamd /etc/mailfilter/nftables /var/lib/rspamd/dkim
# The same empty files the installer creates; mailfilter-config fills them further down
touch /etc/mailfilter/relay_networks.list /etc/mailfilter/nftables/relay_ports.nft /etc/mailfilter/rspamd/local_addrs.map
for f in relay_domains transport sender_block tls_policy recipient_verify relay_recipients archive_bcc; do touch /etc/mailfilter/postfix/$f; done
touch /etc/mailfilter/postfix/relay_networks.cidr /etc/mailfilter/postfix/client_block.cidr /etc/mailfilter/postfix/postscreen_access.cidr /etc/mailfilter/postfix/cloud_relay.cidr
cp "$TPL/postfix/dnsbl_reply" "$TPL/postfix/bounce.cf" /etc/mailfilter/postfix/
for f in allow_from allow_domain allow_ip allow_from_re block_from block_domain block_ip block_from_re antivirus_skip dkim_selectors arc_trusted; do touch /etc/mailfilter/rspamd/$f.map; done
touch /etc/mailfilter/rspamd/ratelimit_overrides.conf /etc/mailfilter/smtp-users

render "$TPL/postfix/main.cf" /etc/postfix/main.cf
render "$TPL/postfix/master.cf" /etc/postfix/master.cf
for f in relay_domains transport sender_block tls_policy recipient_verify relay_recipients archive_bcc; do postmap hash:/etc/mailfilter/postfix/$f; done
postconf -e "smtpd_tls_chain_files = /etc/ssl/private/ssl-cert-snakeoil.key, /etc/ssl/certs/ssl-cert-snakeoil.pem"
[[ -f /etc/aliases ]] || printf 'postmaster: root\nroot: admin@example.nl\n' >/etc/aliases
newaliases
check "postfix check" postfix check
check "postconf warnings" bash -c '! postconf -n 2>&1 >/dev/null | grep -i warning'
check "bounce templates" postconf -b
# shellcheck disable=SC2016  # expanded by the inner bash
check "DMARC report address goes to the mfdmarc pipe" bash -c 'postconf -xh transport_maps | grep -q "dmarc-reports@mailfilter01.example.nl=mfdmarc:" && postconf -M mfdmarc/unix | grep -q mailfilter-dmarc-ingest'
# shellcheck disable=SC2016
check "DMARC report address lives on the host name" bash -c '[[ $(postconf -xh virtual_mailbox_domains) == mailfilter01.example.nl ]]'
# shellcheck disable=SC2016
check "Spam report addresses go to the mfreport pipe" bash -c 'postconf -xh transport_maps | grep -q "spam@mailfilter01.example.nl=mfreport:" && postconf -xh transport_maps | grep -q "notspam@mailfilter01.example.nl=mfreport:" && postconf -M mfreport/unix | grep -q mailfilter-spam-report && [[ $(postconf -xh mfreport_destination_recipient_limit) == 1 ]]'
# shellcheck disable=SC2016
check "archive copies go to the mfarchive pipe" bash -c 'postconf -xh transport_maps | grep -q "archive.mailfilter.invalid=mfarchive:" && postconf -M mfarchive/unix | grep -q mailfilter-archive-deliver && [[ $(postconf -xh recipient_bcc_maps) == hash:/etc/mailfilter/postfix/archive_bcc ]]'
# shellcheck disable=SC2016
check "system mail for the host name goes to local, never to the virtual agent" bash -c '[[ $(postconf -xh virtual_transport) == local ]]'
check "master.cf has the mailfilter-config block" grep -q '^# BEGIN mailfilter-config' /etc/postfix/master.cf

RSPAMD_PASSWORD_HASH=$(rspamadm pw -q -p test)
for f in "$TPL"/rspamd/local.d/*; do render "$f" "/etc/rspamd/local.d/$(basename "$f")"; done
install -d /etc/rspamd/lua.local.d
render "$TPL/rspamd/lua.local.d/mailfilter_reports.lua" /etc/rspamd/lua.local.d/mailfilter_reports.lua
check "rspamadm configtest" rspamadm configtest

# What the installer's "Domains, relay access and throttling" step does, on top of these templates
check "mailfilter-config seed" "$SRC/backend/bin/mailfilter-config" seed --no-reload \
  --relay-net 203.0.113.25 --relay-net 2a02:58:1f:42::/64 --relay-port 2525 \
  --domain example.nl --destination mail.example.nl
check "postconf -M (2525 listener from seed)" bash -c 'postconf -M | grep "^2525" >/dev/null'
check "postfix check after seed" postfix check
check "relay network in Postfix map" bash -c 'postmap -q 2a02:58:1f:42::1 cidr:/etc/mailfilter/postfix/relay_networks.cidr | grep OK >/dev/null'
check "rspamadm configtest after seed" rspamadm configtest
# Rspamd reads its maps as _rspamd, not as root: use the installer's permissions
chmod 0751 /etc/mailfilter
# shellcheck disable=SC2016  # expanded by the inner bash
check "_rspamd can read the Mailfilter maps" bash -c 'for f in /etc/mailfilter/rspamd/*; do runuser -u _rspamd -- cat "$f" >/dev/null || exit 1; done'
check "rspamd settings use no /0 mask (Rspamd 3.11+ crashes on it)" bash -c '! grep -Eq "/0[\"]" /etc/rspamd/local.d/settings.conf'
check "rspamd quarantine action known" bash -c 'rspamadm configdump actions 2>/dev/null | grep -qi quarantine'

render "$TPL/dovecot/dovecot.conf" /etc/dovecot/dovecot.conf
check "doveconf -n" doveconf -n
# Start Dovecot for real: some errors only show at start-up, not in doveconf
install -d /etc/mailfilter /var/spool/postfix/private
printf 'web01@example.nl:%s\n' "$(doveadm pw -s SHA512-CRYPT -p secret)" >/etc/mailfilter/smtp-users
chown root:dovecot /etc/mailfilter/smtp-users; chmod 0640 /etc/mailfilter/smtp-users
# shellcheck disable=SC2317,SC2329  # called through check()
dovecot_runs() {
  dovecot -F -o log_path=/dev/stderr >/tmp/dovecot.log 2>&1 &
  local pid=$! ok=1
  for _ in 1 2 3 4 5 6 7 8 9 10; do [[ -S /var/spool/postfix/private/auth ]] && { ok=0; break; }; sleep 0.5; done
  kill -0 "$pid" 2>/dev/null || ok=1
  cat /tmp/dovecot.log
  kill "$pid" 2>/dev/null || true
  return "$ok"
}
check "dovecot starts and opens the Postfix auth socket" dovecot_runs

render "$TPL/unbound/mailfilter.conf" /etc/unbound/unbound.conf.d/mailfilter.conf
install -d /var/lib/unbound
[[ -s /var/lib/unbound/root.key ]] || cp /usr/share/dns/root.key /var/lib/unbound/root.key
check "unbound-checkconf" unbound-checkconf

# shellcheck source=install/lib/web.sh
source "$SRC/install/lib/web.sh"
HOSTNAME_FQDN=$HOSTNAME; PUBLIC_V4=203.0.113.25; PUBLIC_V6=2001:db8::25
WEB_MODE=public; TRUSTED_PROXIES=(); WEB_FROM=(); web_defaults; web_firewall_rules
MGMT_V4_ELEMENTS="elements = { 198.51.100.7 }"; MGMT_V6_ELEMENTS=""
SSH_RULES=$'    ip saddr @mgmt_v4 tcp dport 22 accept\n    ip6 saddr @mgmt_v6 tcp dport 22 accept'
render "$TPL/nftables/nftables.conf" /tmp/nftables.conf
check "nft -c (with relay_ports from seed)" bash -c 'grep 2525 /etc/mailfilter/nftables/relay_ports.nft >/dev/null && nft -c -f /tmp/nftables.conf'
: >/etc/mailfilter/nftables/relay_ports.nft
check "nft -c (empty relay_ports, first install)" nft -c -f /tmp/nftables.conf

install -d /etc/letsencrypt/live/$HOSTNAME
cp /etc/ssl/certs/ssl-cert-snakeoil.pem /etc/letsencrypt/live/$HOSTNAME/fullchain.pem
cp /etc/ssl/private/ssl-cert-snakeoil.key /etc/letsencrypt/live/$HOSTNAME/privkey.pem
# Every web access mode (install/lib/web.sh): Caddy and the firewall rules.
for WEB_MODE in public internal proxy http; do
  WEB_PORT=""; WEB_URL=""; TRUSTED_PROXIES=(); WEB_FROM=()
  [[ $WEB_MODE == proxy ]] && TRUSTED_PROXIES=(10.0.0.5 2001:db8:1::/64)
  [[ $WEB_MODE == internal || $WEB_MODE == http ]] && WEB_FROM=(192.168.10.0/24 2001:db8:2::/48)
  web_defaults
  web_caddyfile_vars
  render "$TPL/caddy/Caddyfile" "/tmp/Caddyfile.$WEB_MODE"
  check "caddy validate ($WEB_MODE)" caddy validate --config "/tmp/Caddyfile.$WEB_MODE" --adapter caddyfile
  web_firewall_rules
  render "$TPL/nftables/nftables.conf" "/tmp/nftables.$WEB_MODE.conf"
  check "nft -c ($WEB_MODE web access)" nft -c -f "/tmp/nftables.$WEB_MODE.conf"
done
check "Caddy proxies to the web app on 127.0.0.1:18000" grep -q "reverse_proxy 127.0.0.1:18000" /tmp/Caddyfile.proxy
check "proxy mode trusts only the proxy" grep -q "trusted_proxies 10.0.0.5 2001:db8:1::/64" /tmp/Caddyfile.proxy
# Internal mode on its own HTTPS port (Proxmox template, setup wizard)
WEB_MODE=internal; WEB_PORT=8443; WEB_URL=""; TRUSTED_PROXIES=(); WEB_FROM=()
web_defaults; web_caddyfile_vars
render "$TPL/caddy/Caddyfile" /tmp/Caddyfile.internal8443
check "caddy validate (internal on port 8443)" caddy validate --config /tmp/Caddyfile.internal8443 --adapter caddyfile
check "internal mode on 8443 listens there" grep -q ':8443 {' /tmp/Caddyfile.internal8443
check "internal mode on 8443 redirects to it" grep -qF 'redir https://{host}:8443{uri}' /tmp/Caddyfile.internal8443
echo "$WEB_URL" >/tmp/web-url.internal8443
check "internal mode on 8443 address" grep -qx "https://$HOSTNAME:8443" /tmp/web-url.internal8443
web_firewall_rules
echo "$WEB_RULES" >/tmp/web-rules.internal8443
check "firewall opens 8443" grep -q "80, 8443" /tmp/web-rules.internal8443
check "internal mode does not use Let's Encrypt" bash -c '! grep -q letsencrypt /tmp/Caddyfile.internal && grep -q "issuer internal" /tmp/Caddyfile.internal'
# Own listen addresses per IP version, plus the setup wizard's port 8080 while it is open
WEB_MODE=internal; WEB_PORT=8443; WEB_URL=""; WEB_LISTEN_V4=203.0.113.25; WEB_LISTEN_V6=all
web_defaults; touch /etc/mailfilter/setup-wizard-pending; web_caddyfile_vars
render "$TPL/caddy/Caddyfile" /tmp/Caddyfile.listen
check "caddy validate (listen addresses + setup port)" caddy validate --config /tmp/Caddyfile.listen --adapter caddyfile
check "binds the IPv4 address and every IPv6 address" grep -qF 'bind tcp4/203.0.113.25 tcp6/[::]' /tmp/Caddyfile.listen
check "setup wizard on 8080 while it is open" grep -q '^http://:8080 {' /tmp/Caddyfile.listen
web_firewall_rules; echo "$WEB_RULES" >/tmp/web-rules.listen
check "firewall opens 8080 while the wizard is open" grep -q 'dport { 8080 }' /tmp/web-rules.listen
WEB_LISTEN_V4=none; WEB_LISTEN_V6=2001:db8::25; web_defaults; web_caddyfile_vars
render "$TPL/caddy/Caddyfile" /tmp/Caddyfile.listen6
check "caddy validate (IPv6 only)" caddy validate --config /tmp/Caddyfile.listen6 --adapter caddyfile
check "binds only the IPv6 address" grep -qF $'\tbind tcp6/[2001:db8::25]' /tmp/Caddyfile.listen6
# Directly on the internet before Let's Encrypt worked (setup wizard still open)
mv /etc/letsencrypt/live/$HOSTNAME /etc/letsencrypt/live/$HOSTNAME.off
WEB_MODE=public; WEB_PORT=""; WEB_LISTEN_V4=""; WEB_LISTEN_V6=""; web_defaults; web_caddyfile_vars
render "$TPL/caddy/Caddyfile" /tmp/Caddyfile.nocert
check "caddy validate (public, no certificate yet)" caddy validate --config /tmp/Caddyfile.nocert --adapter caddyfile
check "setup wizard stays reachable without a certificate" grep -q '^http://:8080 {' /tmp/Caddyfile.nocert
mv /etc/letsencrypt/live/$HOSTNAME.off /etc/letsencrypt/live/$HOSTNAME
rm -f /etc/mailfilter/setup-wizard-pending
WEB_MODE=http; WEB_PORT=8080; web_defaults; touch /etc/mailfilter/setup-wizard-pending; web_caddyfile_vars
check "no second 8080 site when the web interface itself is on 8080" test "$(grep -c '^http://:8080 {' <<<"$WEB_SITES")" = 1
rm -f /etc/mailfilter/setup-wizard-pending
render "$TPL/caddy/Caddyfile.acme" /tmp/Caddyfile.acme
check "caddy validate (acme)" caddy validate --config /tmp/Caddyfile.acme --adapter caddyfile

# Security > Firewall: the rules and fail2ban settings that mailfilterctl writes (ops/mailfilterctl/firewall.py)
for WEB_MODE in public internal proxy http; do
  printf 'MF_WEB_MODE=%s\nMF_WEB_PORT=8443\nMF_WEB_FROM=192.168.10.0/24 2001:db8:2::/48\nMF_TRUSTED_PROXIES=10.0.0.5\n' "$WEB_MODE" >/etc/mailfilter/mailfilter.env
  check "firewall rules ($WEB_MODE web access)" bash -c "MF_NFT_CONF=/tmp/fw.$WEB_MODE.nft MF_FIREWALL_DRYRUN=1 MF_STATE=/tmp/fw-state python3 '$SRC/ops/bin/mailfilterctl' firewall reload --seed-management 198.51.100.0/24 >/dev/null && nft -c -f /tmp/fw.$WEB_MODE.nft"
  rm -f /etc/mailfilter/firewall.json
done
MF_FIREWALL_DRYRUN=1 MF_NFT_CONF=/tmp/fw.f2b.nft MF_STATE=/tmp/fw-state python3 "$SRC/ops/bin/mailfilterctl" firewall reload >/dev/null
rm -f /etc/mailfilter/firewall.json
check "fail2ban accepts the Mailfilter jails" fail2ban-client -t
check "fail2ban: web login" bash -c "fail2ban-regex 'Nov 28 12:00:00 mf uvicorn[812]: mailfilter-auth: login failed from 203.0.113.5' /etc/fail2ban/filter.d/mailfilter-web.conf | grep -q '1 matched'"
check "fail2ban: SMTP AUTH" bash -c "fail2ban-regex 'Nov 28 12:00:00 mf postfix/submission/smtpd[9]: warning: unknown[198.51.100.9]: SASL LOGIN authentication failed: UGFzc3dvcmQ6' /etc/fail2ban/filter.d/mailfilter-smtp-auth.conf | grep -q '1 matched'"
check "fail2ban: SSH (sshd-session)" bash -c "fail2ban-regex 'Nov 28 12:00:00 mf sshd-session[9]: Failed password for root from 192.0.2.77 port 4242 ssh2' /etc/fail2ban/filter.d/mailfilter-sshd.conf | grep -q '1 matched'"
rm -f /etc/mailfilter/mailfilter.env

MF_SRC=/opt/mailfilter
render "$TPL/mailfilterctl.wrapper" /usr/local/sbin/mailfilterctl 0755
check "mailfilterctl wrapper" sh -n /usr/local/sbin/mailfilterctl
MF_VENV=/var/lib/mailfilter/venv
render "$TPL/mailfilter.cmd" /usr/local/sbin/mailfilter 0755
check "mailfilter admin command" bash -n /usr/local/sbin/mailfilter
install -m 0440 "$TPL/sudoers-mailfilterctl" /tmp/sudoers-mailfilterctl
check "sudoers rule" visudo -cf /tmp/sudoers-mailfilterctl
install -m 0644 "$TPL"/systemd/mailfilter-backup.* "$TPL"/systemd/mailfilter-tasks.* /etc/systemd/system/
printf '#!/bin/sh\n' >/usr/local/sbin/mailfilterctl; chmod 0755 /usr/local/sbin/mailfilterctl
check "systemd units" systemd-analyze verify /etc/systemd/system/mailfilter-backup.service /etc/systemd/system/mailfilter-backup.timer \
  /etc/systemd/system/mailfilter-tasks.service /etc/systemd/system/mailfilter-tasks.timer
# SNMP: the snmpd.conf that System > SNMP writes, run by Debian 13's snmpd as its own user
# shellcheck disable=SC2317,SC2329  # called through check()
snmp_works() {
  local dir=/tmp/snmp b=.1.3.6.1.4.1.8072.9999.9999.25
  install -d -o Debian-snmp "$dir" "$dir/persist"
  printf '{"time":"%s","version":"9.9.9","queue":{"deferred":7},"system":{"cpu":12.5},"disks":[{"mount":"/","total":1048576,"used":524288,"percent":50}]}' \
    "$(date -u +%Y-%m-%dT%H:%M:%S+00:00)" >"$dir/snmp.json"
  chmod 0644 "$dir/snmp.json"
  MF_SOURCE=$SRC python3 - "$SRC" >"$dir/snmpd.conf" <<'PY'
import sys; sys.path.insert(0, sys.argv[1] + "/ops")
from mailfilterctl import snmp
print(snmp.render(snmp.validate({"enabled": True, "port": 16161, "listen": ["127.0.0.1"], "sources": ["127.0.0.0/8"],
    "communities": [{"label": "ci", "community": "Ci-Community-1"}],
    "users": [{"username": "ci", "auth_protocol": "SHA-512", "priv_protocol": "AES-256", "auth_pass": "ci-auth-pass", "priv_pass": "ci-priv-pass"}]})))
PY
  sed -i "s#/usr/bin/python3 -I#/usr/bin/env MF_STATS_DIR=$dir /usr/bin/python3 -I#" "$dir/snmpd.conf"
  chmod 0600 "$dir/snmpd.conf"
  /usr/sbin/snmpd -Lf "$dir/log" -u Debian-snmp -g Debian-snmp -I -smux,mteTrigger,mteTriggerConf -C -c "$dir/snmpd.conf" \
    -p "$dir/pid" --persistentDir="$dir/persist"
  sleep 2
  local ok=0
  snmpget -v2c -c Ci-Community-1 -On 127.0.0.1:16161 "$b.2.2.0" | grep 'Gauge32: 7' >/dev/null &&
    snmpget -v2c -c Ci-Community-1 -On 127.0.0.1:16161 "$b.4.1.0" | grep 'Gauge32: 1250' >/dev/null &&
    snmpget -v3 -l authPriv -u ci -a SHA-512 -A ci-auth-pass -x AES-256 -X ci-priv-pass -On 127.0.0.1:16161 "$b.1.1.0" | grep '9.9.9' >/dev/null &&
    snmpwalk -v2c -c Ci-Community-1 -On 127.0.0.1:16161 "$b.5" | grep 'STRING: "/"' >/dev/null &&
    ! snmpget -v1 -c Ci-Community-1 -t 1 -r 0 127.0.0.1:16161 .1.3.6.1.2.1.1.5.0 && ok=1
  kill "$(cat "$dir/pid")" 2>/dev/null || true
  [[ $ok == 1 ]] || { cat "$dir/log"; return 1; }
}
check "snmpd answers MAILFILTER-MIB over v2c and v3, not v1" snmp_works

git config --global user.name ci; git config --global user.email ci@example.org
git config --global --add safe.directory '*'
check "mailfilterctl tests (Debian 13 Python)" python3 -m pytest -q -p no:cacheprovider "$SRC/ops/tests"

exit $fail
