# Installation guide

[Nederlands](nl/installatie.md) · [All documentation](README.md)

This guide takes you from a bare Debian 13 server to a working Mailfilter that filters the mail of your first domain.

> **On Proxmox?** Use the ready-made [Proxmox LXC template](proxmox.md) instead: download it in Proxmox, create a container, and a wizard in the web interface does the rest.
>
> **New physical server or VM?** The [installer ISO](iso.md) puts Debian 13 with Mailfilter on it in a few minutes, without internet.

## 1. What you need

| | |
| --- | --- |
| Server | A fresh **Debian 13 (trixie)** install, 64-bit, nothing else on it. At least 2 CPU cores, 4 GB RAM (ClamAV alone uses about 1.5 GB) and 40 GB disk. More disk if you use the archive. |
| Network | A public IPv4 address, preferably also IPv6, with port 25 reaching the server. The web interface can be directly on the internet, behind a firewall or in a DMZ, or behind a reverse proxy (see *Web interface* below). |
| Port 25 | Open **in and out**. Many cloud providers block outgoing port 25 by default; ask them to open it. |
| Host name | A name such as `mailfilter01.example.nl` with an **A** record (and **AAAA** for IPv6) pointing to the server. |
| Reverse DNS | A **PTR** record for each IP address pointing back to that host name. You set this at your hosting provider. Without it many receivers refuse your mail. |
| Access | Root access over SSH. |

## 2. Install

Log in as root and run:

```bash
apt-get install -y git
git clone -b main https://github.com/rhisijmuiden/mailfilter.git /opt/mailfilter
/opt/mailfilter/install/install.sh
```

Use `-b test` instead of `-b main` for a test server: it follows the test channel, where every change lands first. You can switch channel later from the web interface.

The installer asks nothing. In a few minutes it installs the software, the database and the web interface, and opens the **setup wizard** in your browser:

```
http://<server address>:8080/      user name  admin      password  Ab3d-Ef4g-Hj5k-Mn6p
```

The password is a random one-time password that the installer prints at the end (and keeps in `/etc/mailfilter/initial-admin-password` until the setup is finished). The wizard is open on port 8080 until you finish it, so a server directly on the internet does not get a known password. The Proxmox template uses **admin** / **Mailfilter** instead.

The mail services stay off until the wizard has set them up. In the wizard you:

1. choose **your own user name and password** (and the e-mail address for a forgotten password);
2. turn on **two-factor login** if you like (recommended when the server is directly on the internet);
3. give the **server name** and the address for alerts;
4. choose **network & web access**: directly on the internet (Let's Encrypt), behind a firewall, behind a reverse proxy or plain HTTP, the IPv4 and IPv6 address it listens on, and the port;
5. press **Install**: every step gets a status dot (running, done, warning, failed) and the live log shows what happens, package by package. This takes about 10 to 15 minutes;
6. then, still in the wizard: **modules**, **domains**, **relay access**, **e-mail sending** and **backups**;
7. **Finish setup** closes port 8080; from then on you use the address chosen in step 4.

At the end the install checks itself: every service and timer, and the DNS of the host name (A and AAAA records and the PTR of each address, compared as IP addresses). The full log is in `/var/log/mailfilter-install.log`.

### Options

Everything can also be given on the command line: then the installer sets up everything at once, without the wizard. For example:

```bash
/opt/mailfilter/install/install.sh --non-interactive \
  --hostname mailfilter01.example.nl --admin-email admin@example.nl \
  --domain example.nl --destination mail.example.nl \
  --relay-net 203.0.113.25 --relay-net 2001:db8:42::/64 \
  --relay-port 2525 --ssh-from 198.51.100.7
```

| Option | Meaning |
| --- | --- |
| `--hostname NAME` | Full host name of this server |
| `--admin-email ADDRESS` | Admin login and address for alerts and certificate notices |
| `--domain DOMAIN` | First domain to filter (optional) |
| `--destination HOST` | Mail server that receives clean mail for `--domain` |
| `--relay-net CIDR` | Server or network that may send mail out through Mailfilter (IPv4 or IPv6). Repeatable |
| `--relay-port PORT` | Extra relay port next to 587 and 465, for example 2525. Repeatable |
| `--ssh-from CIDR` | Only allow SSH from this address or network. Repeatable. Without it SSH stays open (CrowdSec still guards it) |
| `--web-mode MODE` | How the web interface is reached: `public`, `internal`, `proxy` or `http` (see below) |
| `--trusted-proxy CIDR` | Address of the reverse proxy (`proxy`). Repeatable |
| `--web-url URL` | Address users open on the reverse proxy (`proxy`), default `https://<host name>` |
| `--web-port PORT` | HTTPS port for `internal` (default 443; port 80 redirects to it), HTTP port for `proxy` (default 8080) or `http` (default 80) |
| `--web-listen-v4 ADDR`, `--web-listen-v6 ADDR` | The address the web interface listens on per IP version: an address, `all` (default) or `none` |
| `--admin-login NAME` | User name of the first web admin (default `admin`) |
| `--admin-password-stdin` | Read the first admin's password from stdin |
| `--setup` | Only the first part (software and the setup wizard on port 8080); the default without options |
| `--web-from CIDR` | Only allow the web interface from here (`internal`, `http`). Repeatable |
| `--web-cert FILE`, `--web-key FILE` | Own certificate and key (PEM) for `internal` instead of the self-made one |
| `--skip-certificate` | Do not request a Let's Encrypt certificate yet (DNS not ready) |
| `--non-interactive` | Never ask; stop when a required value is missing |
| `--reconfigure` | Re-apply everything with the settings of the previous install, without questions |

Running the installer again is safe: without options on a set-up server it re-applies the configuration and keeps keys, passwords, lists and the database.

### Web interface: on the internet, in a DMZ or behind a proxy

| Mode | When | What happens |
| --- | --- | --- |
| `public` (default) | The server is directly on the internet | HTTPS with a Let's Encrypt certificate on ports 80 and 443, renewed automatically. Needed for MTA-STS and link protection. |
| `internal` | Behind a firewall or in a DMZ | HTTPS with a certificate Caddy makes itself (or your own with `--web-cert`/`--web-key`). **No Let's Encrypt request.** Browsers warn until you trust it. Optionally only from `--web-from`. |
| `proxy` | Behind nginx, HAProxy, Traefik or a similar reverse proxy | Plain HTTP on `--web-port` (8080), only reachable from `--trusted-proxy`. The proxy does HTTPS; its `X-Forwarded-For` and `X-Forwarded-Proto` are trusted so the audit log shows the real visitor. |
| `http` | A closed management network | Plain HTTP without encryption. The installer warns; use `--web-from` to limit who can connect. |

```bash
# In a DMZ, web interface only from the office network:
install.sh --web-mode internal --web-from 192.168.10.0/24
# Behind a reverse proxy at 10.0.0.5 that serves https://mail.example.nl:
install.sh --web-mode proxy --trusted-proxy 10.0.0.5 --web-url https://mail.example.nl
```

Mail filtering is the same in every mode; port 25 must still reach the server. You can switch later under **System › Network & web access**, where you also set the IPv4 and IPv6 listen address and the port. Locked out? On the server: `sudo /opt/mailfilter/install/web-access.sh --mode public` (or another mode).

### What gets installed

| Part | What it does |
| --- | --- |
| Postfix | Inbound on port 25 with postscreen, relay on 587 (STARTTLS), 465 (TLS) and your extra ports, a delivery queue per domain, IPv4 and IPv6 |
| Rspamd | Spam score, SPF, DKIM signing, DMARC, ARC, greylisting, blocklists, Bayes learning, throttling, allow and block lists |
| ClamAV | Virus scanning in both directions |
| Dovecot | Password checks for SMTP accounts, IMAP for the Mailtrap; no mailboxes |
| unbound | Local DNS resolver for blocklists and DNSSEC |
| Caddy + Let's Encrypt | The web interface (HTTPS by default); the Let's Encrypt certificate is also used for SMTP TLS and renews automatically |
| nftables + CrowdSec | Firewall and automatic blocking of attackers |
| PostgreSQL, Redis | Web app database, spam filter storage |
| Mailfilter web app | The web interface and API, the mail trace collector and the timers for backups, reports, alerts and more |
| unattended-upgrades | Nightly Debian security updates |

### Firewall

Open from the internet: **25** (mail in), the web interface (**80** and **443** in `public` and `internal` mode, or the `--web-port` from the proxy or `--web-from` networks), **465** and **587** (relay), your extra relay ports, **22** (SSH, or only from `--ssh-from`), and **993** only while a Mailtrap mailbox allows IMAP. Everything else is closed.

## 3. First login and passwords

The wizard starts with the login **admin** and the one-time password, and asks for your own user name and password first. Then:

1. Click **Info** (at the bottom of the left menu) to check the version and that the channel is the one you want.
2. Two-factor login skipped in the wizard? Set it up any time under **My account › Two-factor login**.

**Forgot your password?** Use **Forgot your password?** on the login page: a link goes to your e-mail address (it works for one hour, once). On the server, as root:

```bash
mailfilter reset-password            # the first admin; asks for the new password
mailfilter reset-password reinder    # a specific login
mailfilter reset-password --generate # prints a new random password
mailfilter reset-2fa reinder         # lost phone and recovery codes
mailfilter users                     # all logins
mailfilter status                    # version and services
```

## 4. Set up the basics

Work through these in the web interface. The [administrator manual](admin-guide.md) explains each screen.

1. **System › E-mail sending**: how Mailfilter sends its own mail (alerts, reports). The default, *through this Mailfilter*, is fine for most setups. Press **Send a test message**.
2. **System › Notifications**: choose where alerts go (e-mail, Telegram or webhook).
3. **System › Backups**: check the nightly schedule and set up a **remote copy** (SCP recommended). Store the encryption passphrase in your password manager.
4. **DNS toolbox › Cloudflare**: if your domains are in Cloudflare, enter an API token with *Zone:Read* and *DNS:Edit*. Mailfilter can then publish all records for you.
5. **Configuration › Domains**: add your domains (or **System › Import from PMG** when you come from Proxmox Mail Gateway).
6. **Configuration › Relay access**: add the web servers and mail servers that may send mail out through Mailfilter.

## 5. Move a domain over

For each domain:

1. **Add it** under Configuration › Domains as a *transport domain* with its mail server, or as a *relay domain* when it only sends.
2. **Check the DNS** in the DNS toolbox (*Check domain*). Publish SPF (Mailfilter adds `include:_spf.<host name>` to the existing record), DKIM and, if you like, DMARC with reports to Mailfilter.
3. **Let your mail server send through Mailfilter** (add its IP under Relay access and set Mailfilter as its smarthost), and check in the mail trace that outgoing mail is delivered and DKIM-signed.
4. **Make sure your mail server accepts mail from Mailfilter** and, once you are live, only from Mailfilter.
5. **Go live**: in the DNS toolbox press **Go live** for the domain (Cloudflare), or change the MX record at your DNS provider to the Mailfilter host name. Incoming mail now flows through Mailfilter. Follow it in the mail trace.

For Microsoft 365 or Google Workspace use **Configuration › Cloud mail** instead: the wizard walks you through connectors, DNS and lockdown.

## 6. Updating

Click **Info › Check for updates › Update now**. Mailfilter makes a backup, installs the new version, re-applies the configuration and rolls back by itself if that fails. On the command line:

```
sudo mailfilter update                      # the newest version on this server's channel
sudo mailfilter update --check              # only show what is new
sudo mailfilter update --channel production # switch channel (test or production) and update
```

See [updates and backups](updates-and-backups.md).

## Troubleshooting

| Problem | What to do |
| --- | --- |
| Let's Encrypt failed | The A/AAAA record does not point to the server yet, or port 80 is blocked. Fix DNS and run `install.sh --reconfigure`. Use `--skip-certificate` to install first. |
| Outgoing mail stays in the queue | Port 25 outbound is blocked by the provider. The mail trace shows "connection timed out". Ask the provider to open it. |
| Mail is refused by Gmail or Microsoft | Check the PTR record, SPF and DKIM in the DNS toolbox (*Check domain*), and *Blacklist check* for your IP. |
| A service is not running | The dashboard shows which. Run `install.sh --reconfigure`; the log in `/var/log/mailfilter-install.log` tells why it failed. |
| Locked out by two-factor login | `mailfilter-admin reset-2fa you@example.nl` on the server. |
