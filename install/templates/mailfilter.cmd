#!/usr/bin/env bash
# Installed by the Mailfilter installer as /usr/local/sbin/mailfilter: everyday admin tasks
# on the shell. Run `mailfilter help` for the list.
set -euo pipefail
ADMIN={{MF_VENV}}/bin/mailfilter-admin

usage() {
  cat <<'TXT'
Usage: mailfilter COMMAND

  reset-password [LOGIN]   Set a new password for a web login (default: the first admin).
                           Asks for it, or makes one with --generate. Logs out its sessions.
  reset-2fa LOGIN          Turn off two-factor login of a user (lost phone and codes)
  users                    List the web logins
  status                   Version and the state of the Mailfilter services
  setup-url                Where the web interface and the setup wizard are
  update                   Update Mailfilter (same as Info > Update in the web interface)
  help                     This text
TXT
}

[[ $EUID -eq 0 ]] || { echo "Run as root (sudo mailfilter ...)" >&2; exit 1; }
cmd=${1:-help}; shift || true

first_admin() {
  "$ADMIN" list-users --admins | awk 'NR==1 {print $1}'
}

case $cmd in
  reset-password|reset-passwd|passwd)
    gen=0; login=""
    for a in "$@"; do case $a in --generate) gen=1 ;; -*) echo "Unknown option: $a" >&2; exit 1 ;; *) login=$a ;; esac; done
    [[ -n $login ]] || login=$(first_admin)
    [[ -n $login ]] || { echo "There is no admin yet" >&2; exit 1; }
    if [[ $gen == 1 || ! -t 0 ]]; then
      pw=$("$ADMIN" set-password "$login")
      echo "New password for $login: $pw"
    else
      read -r -s -p "New password for $login (at least 10 characters): " pw; echo
      read -r -s -p "Again: " pw2; echo
      [[ $pw == "$pw2" ]] || { echo "The passwords differ" >&2; exit 1; }
      printf '%s\n' "$pw" | "$ADMIN" set-password "$login" --password-stdin
      echo "Password of $login changed."
    fi
    ;;
  reset-2fa)
    [[ -n ${1:-} ]] || { echo "Usage: mailfilter reset-2fa LOGIN" >&2; exit 1; }
    "$ADMIN" reset-2fa "$1"
    ;;
  users) "$ADMIN" list-users ;;
  status)
    echo "Mailfilter $(head -1 /etc/mailfilter/version 2>/dev/null || echo ?) ($(cat /etc/mailfilter/branch 2>/dev/null || echo ?))"
    [[ -f /etc/mailfilter/setup-install-pending ]] && echo "Setup: waiting for the setup wizard in the web interface"
    for s in postfix rspamd clamav-daemon dovecot postgresql redis-server unbound caddy crowdsec mailfilter-web mailfilter-tracer; do
      printf '  %-20s %s\n' "$s" "$(systemctl is-active "$s" 2>/dev/null || true)"
    done
    ;;
  setup-url)
    if [[ -f /etc/mailfilter/appliance ]]; then cat /etc/motd; else
      sed -n 's/^MF_WEB_URL=//p' /etc/mailfilter/mailfilter.env
      ip=$(sed -n 's/^MF_PUBLIC_V4=//p' /etc/mailfilter/mailfilter.env)
      if [[ -f /etc/mailfilter/setup-wizard-pending && -n $ip ]]; then echo "http://$ip:8080/  (setup wizard)"; fi
    fi
    ;;
  update) exec /usr/local/sbin/mailfilterctl update apply --wait "$@" ;;
  help|-h|--help) usage ;;
  *) echo "Unknown command: $cmd" >&2; usage >&2; exit 1 ;;
esac
