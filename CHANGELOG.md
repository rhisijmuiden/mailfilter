# Changelog

## Unreleased

### Installer ISO
- New: a bootable **installer ISO** with Debian 13 and Mailfilter already installed, for physical servers and VMs (BIOS and UEFI, DVD, USB stick or a VM's CD-ROM). No internet needed during the installation. See [docs/iso.md](docs/iso.md).
- The installer (English or Dutch) asks for the disk, network card, IPv4 (DHCP or fixed), IPv6 (automatic, fixed or off), time zone and root password. Serial-console entry for IPMI/iDRAC/iLO, and an unattended mode for roll-outs.
- After the restart the console shows the setup wizard address with **admin** and a random one-time password, like a bare-Debian install. The Proxmox template keeps **admin** / **Mailfilter** with the wizard limited to private networks.
- Published on every change: `releases/download/iso-test/mailfilter-test_amd64.iso` (test) and `releases/latest/download/mailfilter-production_amd64.iso` (production), tested in QEMU on BIOS and UEFI first.

### Updates
- System › Scheduled tasks is now **System › Updates**: one page that shows what is available for Mailfilter (new changes on the channel) and the operating system (package updates, security updates first, what only a full upgrade installs, restart needed), installs it right away, and schedules it.
- New task **Update everything**: Mailfilter first, then the system packages (upgrade or dist-upgrade), in one run with one status mail. Button *Update everything now* at the top of the page.

### Mail queue
- New page Mail flow › **Mail queue**: everything Postfix still has to deliver (delayed, being delivered, incoming) with the reason it waits, filters per domain, sender and recipient, and a search.
- Bulk actions with a confirmation: **Delete all delayed** in one go, delete or retry the selected messages or everything that matches the filter, and **Retry all now**. The quarantine is never touched from here. Every action is in the audit log.
- Customers see and handle only the mail of their own domains.
- From the shell: `mailfilterctl queue list`, `queue delete-deferred`, `queue delete --domain example.nl`, `queue retry`.
- The dashboard's "large queue" alert, the queue notification and the System status tile now open this page.

### Setup in the web interface
- A bare-Debian install starts the wizard with **admin** and a random one-time password that the installer prints (the wizard is reachable until it is finished). The Proxmox template keeps **admin** / **Mailfilter**.
- The installer without options (and the Proxmox template's first start) only installs the software and opens a setup wizard on `http://<server>:8080/`. The mail services stay off until the wizard installs them.
- The wizard: own user name and password, optional two-factor login (recommended directly on the internet), server name, network & web access, then **Install** with a status dot per step, warnings and a live log, then modules, domains, relay access, e-mail sending and backups. *Finish setup* closes port 8080.
- The Proxmox template's first start no longer needs internet and takes about a minute; its output no longer goes to the console (which could stall the container).
- Packages that are already there are not fetched again, so the template installs without the Debian mirrors.
- CrowdSec's local API moves from 127.0.0.1:8080 to 127.0.0.1:8180, so it no longer clashes with the setup wizard or the web interface on port 8080 (proxy and http mode).

### Security and maintenance
- Dependencies with known CVEs updated: React Router 7.18 (open redirect and ReDoS advisories), i18next 27 / react-i18next 18, and minimum versions for Starlette 1.3.1, FastAPI 0.135, cryptography 50 and dnspython 2.9.2.
- Updates now also upgrade the Python libraries that are already installed (before, an existing server kept its old versions as long as they met the minimum, so their security fixes never arrived).
- Mail queue: customers see only their own recipients (and delay reasons) of mail they receive, and cannot delete a message that also goes to another organisation. Retrying still works.
- Quarantine: a customer cannot release or delete a message that is also addressed to another organisation; an administrator can.
- Proxmox template: the setup wizard on port 8080 (first login admin / Mailfilter) only answers private networks (10/8, 172.16/12, 192.168/16, fc00::/7). It shows as a locked "Setup wizard" rule under System › Firewall until the setup is finished. Bare Debian installs (random one-time password) are unchanged.
- Smaller fixes: the recipient test accepts only a plain mailbox, Mailtrap mailboxes are closed for customers while the module is off, a Subject with an encoded line break no longer breaks Mailtrap forwarding, password reset and two-factor tokens refuse to work without APP_SECRET, and a changed reset e-mail address is written to the audit log.
- Unused code, translations and exports removed.
- Web interface on React 19 and Vite 8 (faster builds with Rolldown); all libraries on their latest versions. React Router stays on 7.18, because version 8 needs a newer Node.js than Debian 13 ships.

### Fixes
- Debian 13's one-shot freshclam timer is switched off next to the freshclam daemon: it failed every day on the daemon's log lock and showed as a failed service.
- Dashboard over 30 days about 4x faster for administrators and 10x for customers, the trace list for customers about 10x (same numbers; new indexes on the mail trace, migration 0026).
- System mail for the server's own name (cron and service mail to `root@<hostname>`) is delivered locally again. Before, Postfix's virtual agent kept stopping with `bad string length 0 < 1: virtual_mailbox_base` and the mail stayed in the queue.
- Rspamd 3.11 and newer no longer crash on the inbound throttling rule (`settings.lua: attempt to index local 'res'`): it no longer uses a `/0` network.
- Audit log: archive searches show as "Searched the archive" again (the text was filed under the wrong key).
- Faster dashboard live view, quarantine counter and mail trace lists on busy servers: the open-quarantine index is used again, a new index on the last activity of a message (migration 0025), and lists no longer fetch the Rspamd symbols they do not show.

### Network & web access
- IPv4 and IPv6 listen address of the web interface (an address, all or none) and its port, under System › Network & web access, in the wizard and as `--web-listen-v4` / `--web-listen-v6`.
- The web app's internal port moves from 127.0.0.1:8000 to 127.0.0.1:18000 (`MF_APP_PORT`, installer option `--app-port`). An extra relay port 8000 (older setups) no longer stops Postfix from starting. Existing servers move over with `mailfilter update`.
- Extra relay ports can no longer be a port Mailfilter itself uses (web interface, web app, wizard 8080, CrowdSec 8180, ClamAV, Rspamd); the web interface port cannot be an extra relay port either.

### Logins
- Admin logins can be a plain user name (default `admin`) with a separate e-mail address for password resets (My account).
- *Forgot your password?* on the login page mails a reset link (one hour, once; every session is logged out).
- New shell command `mailfilter`: `reset-password [login]`, `reset-2fa`, `users`, `status`, `setup-url`, `update [--channel test|production] [--check]`.

### System status and SNMP
- New page Overview › System status: CPU, load, memory, swap, disk space, disk I/O, network, mail queue, database size and services, live and as graphs (1 hour to 30 days), measured every minute by `mailfilter-sysstats.timer`.
- New page System › SNMP: SNMPv2c communities and SNMPv3 users (SHA-2, AES), allowed sources, listen addresses and port; SNMPv1 is never answered. The port is registered with the firewall module.
- MAILFILTER-MIB with queues, stuck mail, mail per 5 min / 1 h / 24 h (spam, virus, delivered…), CPU, load, memory, disk I/O and disks; downloadable MIB and templates for Zabbix, LibreNMS, PRTG and Prometheus.
- The installer installs snmpd (off until configured).

### Scheduled tasks
- New page System › Scheduled tasks: application update, nightly Debian package updates (apt upgrade, on by default at 03:30) and a full system upgrade (apt dist-upgrade). Each with its own schedule (daily, weekly, monthly), on/off switch, *Run now*, run history with logs, optional clean-up and restart when an update needs it.
- A status mail after every run (or only on failure) with the result and the updated packages, through the configured e-mail sending.

### Branding
- Own Mailfilter house style as the default: a logo of an envelope that runs into a funnel, ink black and indigo with a cyan-to-violet gradient, Archivo Expanded for the name (`huisstijl/mailfilter/`).
- A fresh install has a neutral look: own icon and colours, no RHIS logo or RHIS colours. The "Powered by RHIS" mark at the bottom right is smaller and quieter.
- System › Branding has a "Use RHIS house style" button that sets the RHIS colours, logo and browser icon in one click.

### Proxmox LXC template
- Ready-made Proxmox CT template (Debian 13, everything installed), built and tested by GitHub Actions on every change and published at a fixed address for Proxmox' *Download from URL* (production: latest release, test: release `ct-test`). See docs/proxmox.md.
- The first start asks nothing: network and name come from Proxmox, every container gets its own passwords and keys, and the console shows only the web address, user name and password.
- New setup wizard in the web interface (opens by itself until finished): server name, own e-mail login and password, web access, domains, relay access, e-mail sending and backups.

### Installer
- Mode `internal` can use its own HTTPS port (`--web-port`, also under System › Web access).
- Works in LXC containers (no hostnamectl needed, Proxmox does not overwrite resolv.conf), and warns when the archive cannot be locked there.
- Checks A, AAAA and PTR of the host name at the end, comparing addresses as IPs; the self-test covers every timer.
- Re-runs and updates skip rebuilding the web app when its source did not change; a busy ClamAV mirror no longer stops the install.

### Fixes
- DNS check "Reverse DNS (PTR) of Mailfilter": IPv6 addresses are now compared as addresses (`::1` equals `0:0:0:0:0:0:0:1`), a failing A lookup no longer hides a good AAAA record, and when the PTR is right but the host name has no matching AAAA/A record the check now says that instead of "No matching PTR record".

## 1.1.0 (2026-11-15)

### Fixes
- Installer on servers without a UTF-8 locale (minimal Debian, Proxmox LXC): `mailfilter-admin migrate` stopped with "cannot use a string pattern on a bytes-like object" because PostgreSQL made the database SQL_ASCII. The database is now always created as UTF-8 (an empty SQL_ASCII database from a failed run is recreated) and the app asks PostgreSQL for UTF-8.
- Installer: no more "unbound-anchor: command not found" on Debian 13 (the DNSSEC root key from dns-root-data is used).

### Web access
- The installer asks how the web interface is reached (`--web-mode`): directly on the internet (HTTPS with Let's Encrypt, default), behind a firewall or in a DMZ (HTTPS with a self-made or own certificate, no Let's Encrypt request), behind a reverse proxy (plain HTTP only from the proxy, X-Forwarded-* trusted) or plain HTTP (with a clear warning). Optional `--web-from` limits who may open it.
- New page System › Web access to switch mode from the web interface; `install/web-access.sh` does the same on the server (also to get back in when locked out).
- Links in mails (quarantine report, alerts) use the address of the web interface.

### Cluster
- Cluster mode "primary with a backup server" next to "work together": the standby gets every change but is read-only, can be promoted, and takes over the sending host name in Cloudflare when the primary is down, handing it back once it is up.
- MX records for all live domains can be set from the Cluster page (primary 10, standby 20).

### Modules
- New page System › Modules: switch optional modules on or off (usage & billing, monthly report, quarantine report, spam reports, DMARC reports, link protection, mail archive, Mailtrap, cloud mail, REST API, cluster, PMG import). A module that is off leaves the menu, its API answers 403 and its background work stops; modules that change the mail flow re-apply the gateway. Synced in a cluster (Mailtrap stays per server).

### Open source and branding
- Mailfilter is open source under AGPLv3 (was GPLv3) with additional terms (`NOTICE`): the "Powered by RHIS" mark at the bottom right of every page must stay.
- New page System › Branding: own product name, accent and dark colour, logo, dark-mode logo and browser icon. Used in the web app, login page, quarantine report, monthly report and link protection pages; synced in a cluster. The RHIS house style stays the default.
- Info window shows the licence with a link to the source code.

### Documentation
- New README in English and Dutch with every feature.
- Installation guide, user manual and administrator manual in English and Dutch (`docs/`, `docs/nl/`).

## 1.0.0 (2026-11-12)

First official release of RHIS Mailfilter: an inbound and outbound mail filter gateway and trusted relay for Debian 13.

### Mail filtering
- Spam and virus filtering in both directions (Rspamd, ClamAV), greylisting, SPF, DKIM signing, DMARC and ARC.
- Quarantine with release, block and filter training; daily quarantine report; allow and block lists per mailbox or domain.
- Newsletter filter, phishing protection, attachment policy and custom rules.
- Spam reports from Outlook, phones or any mail app.
- Mailtrap for test environments, mail archive per domain, recipient check per domain (mail server, LDAP / Active Directory or a fixed list).
- Microsoft 365 and Google Workspace behind Mailfilter.

### Domains and relay
- Transport and relay domains, relay access per IP with customer servers limited to their own domains, SMTP accounts.
- Throttling per domain, per-domain queues, automatic pause of hacked senders with one-click release.
- Automatic DKIM key rotation, BIMI.

### DNS
- DNS toolbox with Cloudflare: SPF, DKIM, DMARC, MX, MTA-STS, TLS-RPT and DANE; DNS check against the authoritative name servers.
- DMARC report processing with a road-to-p=reject dashboard.

### Interface and administration
- Modern web interface in English and Dutch: dashboard, mail trace, Ctrl+K search, light and dark theme, phone layout.
- Admins and customer-scoped users, two-factor login (TOTP), audit log, REST API with API keys and OpenAPI docs.
- Monthly report per customer, usage per customer for billing.
- Import from Proxmox Mail Gateway.

### Operations
- One-command installer for a bare Debian 13 server (HTTPS with Let's Encrypt, firewall, IPv6).
- Info screen with version, update check and updates from the web interface; switch between the production (main) and test channels.
- Full and incremental backups with restore, copies to SCP, FTPS or FTP (encrypted) and restore from there.
- Own SMTP settings for mail sent by Mailfilter itself.
- Notifications by e-mail, Telegram and webhook.
- Cluster: configuration sync between Mailfilter servers.
