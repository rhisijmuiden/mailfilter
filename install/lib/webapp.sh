# Web app: Python API (FastAPI) in a venv plus the React frontend, built on
# this server. Sourced by install.sh; uses its helpers and variables.
# shellcheck shell=bash disable=SC2034

MF_VAR=/var/lib/mailfilter
MF_VENV=$MF_VAR/venv

install_webapp() {
  if ! id mailfilter >/dev/null 2>&1; then
    run useradd --system --home-dir "$MF_VAR" --shell /usr/sbin/nologin mailfilter
  fi
  install -d -o mailfilter -g mailfilter -m 0750 "$MF_VAR"
  # The app reads its settings and secrets from /etc/mailfilter.
  chgrp mailfilter "$MF_ETC" "$MF_ETC/mailfilter.env" "$MF_ETC/secrets.env"
  # 0751: services such as Rspamd (user _rspamd) must reach their maps in here; the
  # secrets themselves stay 0640, and the directory cannot be listed by others.
  chmod 0751 "$MF_ETC"; chmod 0640 "$MF_ETC/mailfilter.env" "$MF_ETC/secrets.env"
  if ! grep -q '^APP_SECRET=' "$MF_ETC/secrets.env"; then echo "APP_SECRET=$(gen_secret 48)" >>"$MF_ETC/secrets.env"; fi

  # Python packages and the web interface are only built again when their source changed
  # (fast re-runs, and a quick first boot of the Proxmox template that has them built in).
  local py_hash fe_hash
  py_hash=$(tree_hash "$MF_SRC/backend")
  if [[ -x $MF_VENV/bin/mailfilter-admin && $(cat "$MF_VENV/.mailfilter-build" 2>/dev/null) == "$py_hash" ]]; then
    ok "Python packages for the web app are up to date"
  else
    info "Python packages for the web app"
    [[ -x $MF_VENV/bin/python ]] || run python3 -m venv "$MF_VENV"
    run "$MF_VENV/bin/pip" install --quiet --upgrade pip
    # eager: also upgrade dependencies that already satisfy the floors, so security
    # fixes in FastAPI, Starlette, cryptography etc. reach existing servers too
    run "$MF_VENV/bin/pip" install --quiet --upgrade --upgrade-strategy eager "$MF_SRC/backend"
    printf '%s\n' "$py_hash" >"$MF_VENV/.mailfilter-build"
  fi
  run "$MF_VENV/bin/mailfilter-admin" migrate
  ok "Database schema up to date"

  # Mailtrap mailboxes (Maildir per mailbox): the mftrap pipe writes, the web app and Dovecot (IMAP) read.
  install -d -o mailfilter -g mailfilter -m 0750 "$MF_VAR/mailtrap"

  # Mail archive (gzip files per domain): the mfarchive pipe writes, the web app reads,
  # the root helper locks finished days (chattr +i). Part of every backup.
  install -d -o mailfilter -g mailfilter -m 0750 /var/lib/mailfilter-archive

  # Allow/block lists from the web interface, read by Rspamd (multimap.conf).
  install -d -o mailfilter -g mailfilter -m 0755 "$MF_VAR/lists"
  run runuser -u mailfilter -- "$MF_VENV/bin/mailfilter-admin" write-lists

  fe_hash=$(tree_hash "$MF_SRC/frontend")
  if [[ -s $MF_SRC/frontend/dist/index.html && $(cat "$MF_VAR/frontend-build" 2>/dev/null) == "$fe_hash" ]]; then
    ok "Web interface is up to date"
  else
    info "Building the web interface"
    (cd "$MF_SRC/frontend" && run npm ci --no-audit --no-fund --loglevel=error && run npm run build)
    printf '%s\n' "$fe_hash" >"$MF_VAR/frontend-build"
    ok "Web interface built"
  fi

  # The web app may run only the queue helper as root (quarantine release/block).
  local sudoers=/etc/sudoers.d/mailfilter
  printf '# Managed by Mailfilter.\nmailfilter ALL=(root) NOPASSWD: %s\n' "$MF_SRC/backend/bin/mf-queuectl" >"$sudoers.tmp"
  chmod 0440 "$sudoers.tmp"
  if visudo -cqf "$sudoers.tmp"; then mv "$sudoers.tmp" "$sudoers"; else rm -f "$sudoers.tmp"; warn "Could not install $sudoers"; fi
  chmod 0755 "$MF_SRC/backend/bin/mf-queuectl"

  [[ -n ${APP_PORT:-} ]] || APP_PORT=18000
  render "$TPL/systemd/mailfilter-web.service" /etc/systemd/system/mailfilter-web.service
  install -m 0644 "$TPL/systemd/mailfilter-quarantine-report.service" /etc/systemd/system/mailfilter-quarantine-report.service
  install -m 0644 "$TPL/systemd/mailfilter-quarantine-report.timer" /etc/systemd/system/mailfilter-quarantine-report.timer
  install -m 0644 "$TPL/systemd/mailfilter-monthly-report.service" /etc/systemd/system/mailfilter-monthly-report.service
  install -m 0644 "$TPL/systemd/mailfilter-monthly-report.timer" /etc/systemd/system/mailfilter-monthly-report.timer
  install -m 0644 "$TPL/systemd/mailfilter-dkim-rotate.service" /etc/systemd/system/mailfilter-dkim-rotate.service
  install -m 0644 "$TPL/systemd/mailfilter-dkim-rotate.timer" /etc/systemd/system/mailfilter-dkim-rotate.timer
  run systemctl daemon-reload
  run systemctl enable mailfilter-web
  run systemctl enable --now mailfilter-quarantine-report.timer
  run systemctl enable --now mailfilter-monthly-report.timer
  # Every six hours: replace DKIM keys older than the interval set on the DNS page
  run systemctl enable --now mailfilter-dkim-rotate.timer
  run systemctl restart mailfilter-web

  # Every night: seal, lock and clean up the mail archive (Archive page)
  install -m 0644 "$TPL/systemd/mailfilter-archive.service" /etc/systemd/system/mailfilter-archive.service
  install -m 0644 "$TPL/systemd/mailfilter-archive.timer" /etc/systemd/system/mailfilter-archive.timer
  run systemctl daemon-reload
  run systemctl enable --now mailfilter-archive.timer

  # Every minute: pause relay IPs and SMTP accounts that suddenly send spam or a flood of mail
  install -m 0644 "$TPL/systemd/mailfilter-abuse.service" /etc/systemd/system/mailfilter-abuse.service
  install -m 0644 "$TPL/systemd/mailfilter-abuse.timer" /etc/systemd/system/mailfilter-abuse.timer
  run systemctl daemon-reload
  run systemctl enable --now mailfilter-abuse.timer

  # Every two minutes: alerts by e-mail, Telegram and webhook (Settings > Notifications)
  install -m 0644 "$TPL/systemd/mailfilter-notify.service" /etc/systemd/system/mailfilter-notify.service
  install -m 0644 "$TPL/systemd/mailfilter-notify.timer" /etc/systemd/system/mailfilter-notify.timer
  run systemctl daemon-reload
  run systemctl enable --now mailfilter-notify.timer

  # Every minute: CPU, memory, disks and mail numbers for Statistics > System and for SNMP.
  # The snapshot folder is readable by snmpd (user Debian-snmp); /var/lib/mailfilter is not.
  install -d -o mailfilter -g mailfilter -m 0755 /var/lib/mailfilter-stats
  install -m 0644 "$TPL/systemd/mailfilter-sysstats.service" /etc/systemd/system/mailfilter-sysstats.service
  install -m 0644 "$TPL/systemd/mailfilter-sysstats.timer" /etc/systemd/system/mailfilter-sysstats.timer
  run systemctl daemon-reload
  run systemctl enable --now mailfilter-sysstats.timer

  # Every minute: cluster nodes check each other and exchange configuration (idle on a single server)
  install -m 0644 "$TPL/systemd/mailfilter-cluster.service" /etc/systemd/system/mailfilter-cluster.service
  install -m 0644 "$TPL/systemd/mailfilter-cluster.timer" /etc/systemd/system/mailfilter-cluster.timer
  run systemctl daemon-reload
  run systemctl enable --now mailfilter-cluster.timer

  if [[ ${IMAGE:-0} == 1 ]]; then
    info "No admin account in an image: the first boot makes one."
  elif ! "$MF_VENV/bin/mailfilter-admin" has-users; then
    local pw login=${ADMIN_LOGIN:-admin}
    # The setup (--setup) starts with a one-time password (random, or admin / Mailfilter in the
    # Proxmox template) that the wizard replaces; a full install gets a random one.
    if [[ -n ${ADMIN_PASSWORD:-} ]]; then
      local first=()
      [[ ${SETUP:-0} == 1 ]] && first=(--first-password)
      printf '%s\n' "$ADMIN_PASSWORD" | "$MF_VENV/bin/mailfilter-admin" create-admin "$login" --name Admin \
        --contact-email "$ADMIN_EMAIL" --password-stdin "${first[@]}" >>"$MF_LOG" 2>&1 || die "Could not create the admin account"
      pw=$ADMIN_PASSWORD
    else
      pw=$("$MF_VENV/bin/mailfilter-admin" create-admin "$login" --name Admin --contact-email "$ADMIN_EMAIL")
    fi
    install -m 0600 /dev/null "$MF_ETC/initial-admin-password"
    printf '%s\n' "$pw" >"$MF_ETC/initial-admin-password"
    printf '%s\n' "$login" >"$MF_ETC/initial-admin-login"
    WEB_ADMIN_PASSWORD=$pw
    ok "Admin account $login created"
  fi
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if curl -fsS "http://127.0.0.1:${APP_PORT:-18000}/api/health" >/dev/null 2>&1; then ok "Web app running"; return; fi
    sleep 1
  done
  warn "The web app did not answer yet; check: journalctl -u mailfilter-web"
}
