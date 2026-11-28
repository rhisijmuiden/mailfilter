#!/usr/bin/env bash
# First start of a container made from the Mailfilter Proxmox template.
# Run once by mailfilter-firstboot.service. Asks nothing and needs no internet: it makes
# this server's own passwords and keys, the first login (admin / Mailfilter) and opens
# the setup wizard on http://<address>:8080/. The wizard installs the mail services,
# with live progress, once the admin has chosen how this server works.
#
# Failed? Look in /var/log/mailfilter-install.log and run: systemctl restart mailfilter-firstboot
set -Eeuo pipefail
MF_SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ETC=/etc/mailfilter
issue() { bash "$MF_SRC/appliance/issue.sh" "$@" || true; }

issue preparing
echo "Mailfilter: first boot, preparing this server (about a minute)"

# The address from Proxmox (static or DHCP); the console shows it. At most 30 seconds:
# without a default route the setup still works on the local network.
for _ in $(seq 15); do
  ip -4 route show default | grep -q . && break
  ip -6 route show default | grep -q . && break
  sleep 2
done

# CrowdSec: this server's own credentials (generalize.sh removed the shared ones). It
# starts with the mail services, when the setup wizard installs them.
if command -v cscli >/dev/null; then
  cscli machines add --auto --force >/dev/null 2>&1 || echo "CrowdSec: could not register the local machine"
  BOUNCER=/etc/crowdsec/bouncers/crowdsec-firewall-bouncer.yaml
  if [[ -f $BOUNCER ]]; then
    key=$(cscli bouncers add "firewall-$(date +%s)" -o raw 2>/dev/null || true)
    [[ -n $key ]] && sed -i "s|^api_key:.*|api_key: $key|" "$BOUNCER"
  fi
fi

ssh-keygen -A >/dev/null 2>&1 || true

if printf 'Mailfilter\n' | bash "$MF_SRC/install/install.sh" --setup --admin-login admin --admin-password-stdin; then
  rm -f "$ETC/appliance-firstboot-pending"
  issue
  echo "Mailfilter is ready for the setup wizard."
else
  issue failed
  echo "Mailfilter: first boot setup failed, see /var/log/mailfilter-install.log" >&2
  exit 1
fi
