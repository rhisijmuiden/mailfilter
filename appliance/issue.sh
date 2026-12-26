#!/usr/bin/env bash
# The text on the console of a Mailfilter container or ISO-installed server (before login, /etc/issue, and after
# login, /etc/motd): where the web interface is and, while the setup wizard is open,
# its address (port 8080) with the first login.
#
#   issue.sh [preparing|failed]
# Called by firstboot.sh, by install.sh and web-access.sh, and when the setup is finished.
set -uo pipefail
ETC=/etc/mailfilter
state=${1:-}
sv() { sed -n "s/^$1=//p" "$ETC/mailfilter.env" 2>/dev/null | tail -1; }

{
  echo
  echo "  RHIS Mailfilter  ($(head -1 "$ETC/version" 2>/dev/null || echo ?))"
  echo "  ------------------------------------------------------------"
  v4=$(sv MF_PUBLIC_V4); v6=$(sv MF_PUBLIC_V6)
  if [[ $state == preparing || -f $ETC/appliance-firstboot-pending && $state != failed ]]; then
    echo "  This server is being prepared. This takes about a minute."
    echo "  Press Enter to refresh this screen."
  elif [[ $state == failed ]]; then
    echo "  Preparing this server failed. Log in as root and see"
    echo "  /var/log/mailfilter-install.log, then: systemctl restart mailfilter-firstboot"
  else
    if [[ -f $ETC/setup-wizard-pending ]]; then
      echo "  Setup (open in your browser):"
      [[ -n $v4 ]] && echo "    http://$v4:8080/"
      [[ -n $v6 ]] && echo "    http://[$v6]:8080/"
      if ! grep -qx 'wizard=open' "$ETC/appliance" 2>/dev/null || ! grep -qx 'flavor=iso' "$ETC/appliance" 2>/dev/null; then
        echo "  (only from private networks: 10/8, 172.16/12, 192.168/16, fc00::/7)"
      fi
    fi
    if [[ ! -f $ETC/setup-install-pending ]]; then
      port=$(sv MF_WEB_PORT); mode=$(sv MF_WEB_MODE); url=$(sv MF_WEB_URL)
      scheme=https; [[ $mode == http || $mode == proxy ]] && scheme=http
      sfx=""
      if [[ $scheme == https && -n $port && $port != 443 ]] || [[ $scheme == http && -n $port && $port != 80 ]]; then sfx=":$port"; fi
      [[ -f $ETC/setup-wizard-pending ]] && echo
      echo "  Web interface:"
      [[ -n $url && $url != *.localdomain* ]] && echo "    $url/"
      [[ -n $v4 ]] && echo "    $scheme://$v4$sfx/"
      [[ -n $v6 ]] && echo "    $scheme://[$v6]$sfx/"
    fi
    if [[ -s $ETC/initial-admin-password ]]; then
      echo
      echo "  Username:  $(cat "$ETC/initial-admin-login" 2>/dev/null || echo admin)"
      echo "  Password:  $(cat "$ETC/initial-admin-password")"
      echo
      echo "  Log in and follow the setup wizard."
    fi
  fi
  echo
} >/etc/motd.mailfilter.tmp

# agetty treats backslashes in /etc/issue as escapes; the text has none.
cp /etc/motd.mailfilter.tmp /etc/issue
mv /etc/motd.mailfilter.tmp /etc/motd
# Logins already waiting on a console show the new text without pressing Enter.
agetty --reload 2>/dev/null || true
