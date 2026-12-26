#!/usr/bin/env bash
# Run inside the build container after `install.sh --image` (see appliance/build.sh).
# Removes everything that must be unique per server, so every container made from the
# template gets its own keys and passwords at its first boot (appliance/firstboot.sh).
#
#   appliance/generalize.sh BRANCH COMMIT [lxc|iso]
set -Eeuo pipefail
BRANCH=${1:?branch}; COMMIT=${2:?commit}; FLAVOR=${3:-lxc}
MF_SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ETC=/etc/mailfilter

echo "Stopping services"
systemctl stop 'mailfilter-*.timer' 'mailfilter-*.service' caddy postfix rspamd dovecot crowdsec \
  crowdsec-firewall-bouncer clamav-daemon clamav-freshclam redis-server unbound 2>/dev/null || true
systemctl stop postgresql

echo "Secrets and keys"
# Database, Rspamd, session and link signing secrets: install.sh makes new ones at the first boot
rm -f "$ETC/secrets.env" "$ETC/link-protection.key" "$ETC/tracer.env" "$ETC/initial-admin-password" "$ETC/initial-admin-login"
rm -f "$ETC"/dkim-*.txt /var/lib/rspamd/dkim/*
rm -f /etc/ssh/ssh_host_*
# Caddy's own certificate authority (internal mode) must differ per server
rm -rf /var/lib/caddy/.local/share/caddy /var/lib/caddy/.config/caddy
rm -f /var/lib/redis/dump.rdb
rm -rf /var/lib/rspamd/*.sqlite /var/lib/rspamd/*.hs* /var/lib/rspamd/rspamd.history 2>/dev/null || true
# CrowdSec: own machine and bouncer credentials (re-registered at the first boot)
rm -f /var/lib/crowdsec/data/crowdsec.db
: >/etc/machine-id
rm -f /var/lib/dbus/machine-id

if [[ $FLAVOR == iso ]]; then
  # The ISO's installer puts the boot loader for this machine's firmware (BIOS or UEFI) in
  # place without internet: both sets of packages travel along in the image.
  echo "Boot loader packages for the installer"
  apt-get update -qq
  ISO_DEBS=/var/cache/mailfilter-iso
  rm -rf "$ISO_DEBS"; install -d "$ISO_DEBS/bios" "$ISO_DEBS/efi"
  apt-get clean
  apt-get install -y -qq --download-only --no-install-recommends grub-pc >/dev/null
  mv /var/cache/apt/archives/*.deb "$ISO_DEBS/bios/"
  apt-get install -y -qq --download-only --no-install-recommends grub-efi-amd64 grub-efi-amd64-signed shim-signed >/dev/null
  mv /var/cache/apt/archives/*.deb "$ISO_DEBS/efi/"
fi

echo "State, logs and caches"
rm -rf /var/lib/mailfilterctl/* /var/backups/mailfilter/* /var/lib/mailfilter/pmg-import/*
rm -rf "$MF_SRC/frontend/node_modules" /root/.npm /root/.cache /root/.bash_history
rm -rf /var/lib/clamav/*.c[lv]d /var/lib/clamav/*.inc 2>/dev/null || true
find /var/log -type f \( -name '*.gz' -o -name '*.[0-9]' -o -name '*.old' \) -delete
# Some logs are append-only or owned by a service; a log that cannot be emptied is no problem
find /var/log -type f -exec sh -c 'for f; do truncate -s 0 "$f" 2>/dev/null || true; done' sh {} +
rm -rf /var/log/journal/*
apt-get clean
rm -rf /var/lib/apt/lists/*
# Debian's Docker image tweaks (no man pages, auto-clean) do not belong in a server
rm -f /etc/apt/apt.conf.d/docker-* /etc/dpkg/dpkg.cfg.d/docker-*
rm -f /etc/.pve-ignore.*

echo "First boot"
install -m 0644 "$MF_SRC/appliance/mailfilter-firstboot.service" /etc/systemd/system/mailfilter-firstboot.service
install -d /etc/systemd/system/ssh.service.d
printf '[Service]\n# Proxmox normally makes host keys when it creates the container; this is the fallback.\nExecStartPre=-/usr/bin/ssh-keygen -A\n' \
  >/etc/systemd/system/ssh.service.d/mailfilter-hostkeys.conf
systemctl enable mailfilter-firstboot.service
# flavor: lxc (Proxmox template) or iso (installer ISO). wizard: who may open the setup
# wizard on port 8080. The template starts with the known login admin / Mailfilter, so only
# private networks; the ISO starts with a random one-time password on the console, so
# everyone, like a bare Debian install (install/lib/web.sh, mailfilterctl firewall).
if [[ $FLAVOR == iso ]]; then wizard=open; else wizard=private; fi
printf 'flavor=%s\nwizard=%s\nbranch=%s\ncommit=%s\nbuilt=%s\n' "$FLAVOR" "$wizard" "$BRANCH" "$COMMIT" "$(date -Is)" >"$ETC/appliance"
touch "$ETC/appliance-firstboot-pending"
bash "$MF_SRC/appliance/issue.sh"
echo "Generalised."
