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
  update [--channel test|production] [--check] [--no-backup]
                           Update Mailfilter on its channel (same as Info > Update in the web
                           interface): a backup first, the new version, the settings applied
                           again, back to the old version if that fails. --channel switches
                           test <-> production, --check only shows what is new.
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
  update|upgrade)
    channel=""; check=0; extra=()
    while [[ $# -gt 0 ]]; do
      case $1 in
        --channel|-c) channel=${2:-}; shift 2 || { echo "--channel needs test or production" >&2; exit 1; } ;;
        --channel=*) channel=${1#*=}; shift ;;
        --check) check=1; shift ;;
        --no-backup) extra+=(--no-backup); shift ;;
        *) echo "Unknown option: $1 (see: mailfilter help)" >&2; exit 1 ;;
      esac
    done
    branch=""
    case $channel in
      "") ;;
      test) branch="test" ;;
      production|prod|main) branch="main" ;;
      *) echo "Unknown channel: $channel (test or production)" >&2; exit 1 ;;
    esac
    now=$(cat /etc/mailfilter/branch 2>/dev/null || echo test)
    echo "Mailfilter $(head -1 /etc/mailfilter/version 2>/dev/null || echo ?), channel $([[ $now == main ]] && echo production || echo "$now")"
    if [[ $check == 1 ]]; then
      /usr/local/sbin/mailfilterctl --json update check | python3 -c '
import json, sys
d = json.load(sys.stdin)
n = d.get("behind", 0)
print(f"{n} new change(s) on this channel" if n else "Up to date")
for c in d.get("commits", [])[:20]:
    print("  " + c.get("commit", "") + "  " + c.get("subject", ""))'
      exit 0
    fi
    [[ -n $branch && $branch != "$now" ]] && echo "Switching to the $([[ $branch == main ]] && echo production || echo test) channel"
    args=(update apply --wait "${extra[@]}")
    [[ -n $branch ]] && args+=(--branch "$branch")
    /usr/local/sbin/mailfilterctl "${args[@]}"
    echo "Now: Mailfilter $(head -1 /etc/mailfilter/version 2>/dev/null || echo ?) ($(cat /etc/mailfilter/branch 2>/dev/null || echo ?))"
    ;;
  help|-h|--help) usage ;;
  *) echo "Unknown command: $cmd" >&2; usage >&2; exit 1 ;;
esac
