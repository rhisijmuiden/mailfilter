#!/usr/bin/env bash
# Starts a built template the way Proxmox would (systemd as init, first boot) and walks
# through the setup wizard's API: first login admin / Mailfilter on port 8080, own login,
# the install with live steps, then "Finish setup". Run by CI after appliance/build.sh.
#
#   sudo appliance/tests/smoke.sh appliance/out/mailfilter-test_amd64.tar.zst
set -Eeuo pipefail
TAR=${1:?template .tar.zst}
CT=mf-ct-smoke-$$; IMG=mf-ct-smoke-$$
fail() { echo "FAIL: $*" >&2; docker exec "$CT" sh -c 'tail -n 100 /var/log/mailfilter-install.log; journalctl -u mailfilter-firstboot --no-pager | tail -n 60; journalctl -u crowdsec --no-pager | tail -n 20' >&2 || true; exit 1; }
cleanup() { docker rm -f "$CT" >/dev/null 2>&1 || true; docker rmi -f "$IMG" >/dev/null 2>&1 || true; }
trap cleanup EXIT
ex() { docker exec "$CT" "$@"; }
command -v jq >/dev/null || { echo "jq is needed" >&2; exit 1; }

zstd -dc "$TAR" | docker import - "$IMG" >/dev/null
docker run -d --name "$CT" --hostname mailfilter --privileged --cgroupns=private \
  --tmpfs /run --tmpfs /run/lock -e container=docker "$IMG" /sbin/init >/dev/null

echo "Waiting for the first boot (no internet needed, about a minute)"
for i in $(seq 60); do
  if ! ex test -e /etc/mailfilter/appliance-firstboot-pending 2>/dev/null && ex test -e /etc/mailfilter/setup-install-pending 2>/dev/null; then break; fi
  ex systemctl is-failed -q mailfilter-firstboot 2>/dev/null && fail "first boot setup failed"
  (( i % 6 == 0 )) && echo "  still preparing ($((i * 5))s)"
  sleep 5
done
ex test ! -e /etc/mailfilter/appliance-firstboot-pending || fail "first boot did not finish in 5 minutes"

echo "Console text"
ex cat /etc/issue
ex grep -q "Username:  admin" /etc/issue || fail "/etc/issue does not show the user name"
ex grep -qF "Password:  Mailfilter" /etc/issue || fail "/etc/issue does not show the first password"
ex grep -q ":8080/" /etc/issue || fail "/etc/issue does not show the setup address on port 8080"

echo "Unique secrets, mail services still off"
ex test -s /etc/mailfilter/secrets.env || fail "no secrets.env"
ex sh -c 'ls /etc/ssh/ssh_host_ed25519_key' >/dev/null || fail "no SSH host key"
ex test -s /etc/machine-id || fail "no machine-id"
for s in postfix rspamd dovecot clamav-daemon; do
  ex systemctl is-active -q "$s" && fail "$s runs before the setup installed it"
done

IP=$(ex sed -n 's/^MF_PUBLIC_V4=//p' /etc/mailfilter/mailfilter.env)
[[ -n $IP ]] || fail "no IPv4 address in mailfilter.env"
S="http://$IP:8080"
J=(-H 'Content-Type: application/json' -H 'X-Requested-With: mailfilter')
api() { ex curl -sk -b /tmp/c -c /tmp/c "${J[@]}" "$@"; }
for _ in $(seq 30); do api -f "$S"/api/health >/dev/null 2>&1 && break; sleep 2; done
api -f "$S"/api/health >/dev/null || fail "setup wizard does not answer on port 8080"

echo "Setup wizard: first login admin / Mailfilter"
api -f -X POST "$S"/api/auth/login -d '{"email":"admin","password":"Mailfilter"}' >/dev/null || fail "cannot log in as admin / Mailfilter"
api -f "$S"/api/system/info | jq -e '.setup_pending == true' >/dev/null || fail "setup wizard is not pending"
api -f "$S"/api/system/setup | jq -e '.phase == "install" and .default_password == true' >/dev/null || fail "setup does not start at the install phase"
INSTALL='{"hostname":"mf-smoke.example.org","admin_email":"it@example.org","web":{"mode":"internal","port":8443,"listen_v4":"","listen_v6":""}}'
code=$(api -o /dev/null -w '%{http_code}' -X PUT "$S"/api/system/setup/install -d "$INSTALL")
[[ $code == 409 ]] || fail "install allowed with the first password (HTTP $code)"

echo "Own login and password"
api -f -X PUT "$S"/api/system/setup/account \
  -d '{"username":"reinder","contact_email":"it@example.org","new_password":"smoke-test-password-1"}' >/dev/null || fail "cannot set the own login"

echo "Install with live steps"
JOB=$(api -f -X PUT "$S"/api/system/setup/install -d "$INSTALL" | jq -r .id)
[[ -n $JOB && $JOB != null ]] || fail "install did not start a job"
state=""; last=""
for i in $(seq 240); do
  out=$(api "$S"/api/system/jobs/"$JOB" 2>/dev/null || true)
  state=$(jq -r '.state // empty' <<<"$out" 2>/dev/null || true)
  step=$(jq -r '.steps[-1].params.title // .steps[-1].text // empty' <<<"$out" 2>/dev/null || true)
  [[ -n $step && $step != "$last" ]] && { echo "  $step"; last=$step; }
  [[ $state == "done" || $state == "failed" ]] && break
  sleep 10
done
if [[ $state != "done" ]]; then
  api "$S"/api/system/jobs/"$JOB"/log | jq -r .log | tail -n 60 || true
  fail "install job: ${state:-no answer}"
fi
jq -e '.steps | length > 10' <<<"$out" >/dev/null || fail "the install showed fewer than 10 steps"
api -f "$S"/api/system/jobs/"$JOB"/log | jq -e '.log | test("Mail server")' >/dev/null || fail "the job log does not show the installer"
ex grep -q '^MF_HOSTNAME=mf-smoke.example.org$' /etc/mailfilter/mailfilter.env || fail "host name not saved"
ex postconf -h myhostname | grep -x mf-smoke.example.org >/dev/null || fail "Postfix has the old host name"
api -f "$S"/api/system/setup | jq -e '.phase == "configure"' >/dev/null || fail "setup is not in the configure phase after the install"

echo "Chosen web access on 8443, setup still on 8080"
B="https://$IP:8443"
for _ in $(seq 30); do api -f "$B"/api/health >/dev/null 2>&1 && break; sleep 2; done
api -f "$B"/api/health >/dev/null || fail "web interface does not answer on 8443"
api -f "$S"/api/health >/dev/null || fail "the setup address closed before the setup was finished"

echo "Finish setup"
api -f -X POST "$S"/api/system/setup/finish | jq -e '.pending == false' >/dev/null || fail "finish failed"
ex test ! -e /etc/mailfilter/initial-admin-password || fail "initial password still on disk"
ex grep -q "Password:" /etc/issue && fail "/etc/issue still shows a password"
ex grep -q ":8080/" /etc/issue && fail "/etc/issue still shows the setup address"
closed=0
for _ in $(seq 30); do api -f "$S"/api/health >/dev/null 2>&1 || { closed=1; break; }; sleep 2; done
if [[ $closed == 0 ]]; then
  ex journalctl -u mailfilter-setup-close --no-pager | tail -n 40 >&2 || true
  fail "port 8080 still answers after the setup"
fi
ex rm -f /tmp/c
api -f -X POST "$B"/api/auth/login -d '{"email":"reinder","password":"smoke-test-password-1"}' >/dev/null || fail "cannot log in with the own login on 8443"

echo "Services"
for s in postfix rspamd dovecot postgresql redis-server unbound caddy mailfilter-web mailfilter-tracer; do
  ex systemctl is-active -q "$s" || fail "$s is not running"
done
ex /usr/local/sbin/mailfilter users | grep '^reinder ' >/dev/null || fail "mailfilter users does not list the admin"
echo "PASS"
