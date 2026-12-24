# Proxmox LXC template

[Nederlands](nl/proxmox.md) · [All documentation](README.md)

Mailfilter is also available as a ready-made **Proxmox CT template**: a Debian 13 container with everything already installed. You download it in Proxmox, create a container from it, and the console shows the web address with a user name and password. The rest of the setup happens in a wizard in the web interface.

## 1. What you need

| | |
| --- | --- |
| Proxmox VE | 8.4 or newer (9 recommended: it is based on Debian 13 too) |
| Container | 2 CPU cores, **4 GB RAM** (ClamAV alone uses about 1.5 GB), 512 MB swap, **40 GB disk** (more if you use the archive) |
| Network | A fixed IPv4 address, preferably also IPv6, with port 25 reaching the container in and out. Internet access at the first start (packages, virus definitions). |

## 2. Download the template

In Proxmox, select a storage that holds container templates (usually **local**), then **CT Templates › Download from URL**:

| Channel | URL |
| --- | --- |
| Production (recommended) | `https://github.com/rhisijmuiden/mailfilter/releases/latest/download/mailfilter-production_amd64.tar.zst` |
| Test (every change first) | `https://github.com/rhisijmuiden/mailfilter/releases/download/ct-test/mailfilter-test_amd64.tar.zst` |

Click **Query URL**, then **Download**. Optionally fill in the SHA-256 checksum from the `.sha256` file next to it on the [releases page](https://github.com/rhisijmuiden/mailfilter/releases).

On the command line of the Proxmox host this does the same:

```bash
cd /var/lib/vz/template/cache
wget https://github.com/rhisijmuiden/mailfilter/releases/latest/download/mailfilter-production_amd64.tar.zst
```

The URL always gives the newest version. A container you already made does not need a new template: it updates itself from the web interface (Info › Check for updates).

## 3. Create the container

**Create CT** in Proxmox:

1. **General**: a host name, for example `mailfilter01` (or the full name `mailfilter01.example.nl`), and a root password or SSH key for the console. Leave *Unprivileged container* on.
2. **Template**: the Mailfilter template.
3. **Disks**: 40 GB or more.
4. **CPU / Memory**: 2 cores, 4096 MB memory, 512 MB swap.
5. **Network**: the **IP address** of the container. Use a static address (IPv4/CIDR and gateway, and IPv6 if you have it). The address is set here, in Proxmox, not inside the container.
6. **DNS**: leave as is. Mailfilter uses its own resolver after the first start.
7. Tick **Start after created** and finish.

Make sure *Options › Features › nesting* is on (Proxmox does this for new unprivileged containers): Debian 13 needs it.

## 4. First start

The first start takes about a minute and needs no internet: the container makes its own passwords and keys and opens the setup wizard. Nothing is asked, and the mail services stay off until the wizard installs them. Open the **Console** of the container; when it is ready it shows:

```
  RHIS Mailfilter  (1.1.0)
  ------------------------------------------------------------
  Setup (open in your browser):
    http://192.168.1.50:8080/

  Username:  admin
  Password:  Mailfilter

  Log in and follow the setup wizard.
```

Press Enter in the console if it still says *being prepared*. You see the same text after logging in as root (or with `mailfilter setup-url`).

## 5. Setup wizard

Open the address in your browser and log in with **admin** / **Mailfilter**.

Because this login is known, the wizard on port 8080 only answers private networks (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 and IPv6 fc00::/7). A container with only a public address: finish the setup from a machine in the same private network, or temporarily over an SSH tunnel (`ssh -L 8080:127.0.0.1:8080 root@<container>`).

The wizard opens by itself:

1. **Your login**: your own user name (for example `admin` or your name), your e-mail address for a forgotten password, and **your own password**.
2. **Two-factor login**: optional; recommended when the server is directly on the internet. You can also turn it on later under *My account*.
3. **Server**: the real host name (for example `mailfilter01.example.nl`, with an A and AAAA record pointing to it) and the e-mail address for alerts.
4. **Network & web access**: directly on the internet (*Let's Encrypt*, needs the host name pointing here and port 80), behind a firewall or in a DMZ (own certificate), behind a reverse proxy, or plain HTTP. Also the **IPv4 and IPv6 address** the web interface listens on and its **port** (for example 8443).
5. **Install**: check the choices and press *Install*. Every step gets a status dot (running, done, warning, failed) and the live log shows what happens, package by package. This takes 5 to 15 minutes and needs internet (virus definitions, CrowdSec, Let's Encrypt).
6. **Modules**, **Domains**, **Relay access**, **E-mail sending** and **Backups**: the normal pages, so you can skip any of them and change everything later in the menu.
7. **Ready**: press *Finish setup*. Port 8080 closes, the first password disappears from the console, and you continue at the address from step 4.

Then continue with *Move a domain over* in the [installation guide](installation.md#5-move-a-domain-over).

## Good to know

| | |
| --- | --- |
| Updates | Like any Mailfilter: Info › Check for updates › Update now. Production or test channel can be switched there. |
| Backups | The Mailfilter backups (System › Backups) hold the configuration, database, DKIM keys and archive. Proxmox backups (vzdump) of the container are a good extra. |
| Host name | Mailfilter keeps the name from the wizard, also when Proxmox shows another one (`/etc/.pve-ignore.hostname`). Set the same name in Proxmox to avoid confusion. |
| DNS | Mailfilter points the container at its own resolver (needed for blocklists) and tells Proxmox not to overwrite it (`/etc/.pve-ignore.resolv.conf`). |
| PTR | Ask the owner of the public IP address for a PTR record to the host name. Behind NAT, use the public address in the DNS toolbox. |
| Archive lock | An unprivileged container cannot make archived mail unchangeable (`chattr +i`). Mailfilter warns about it; the archive still works and its hash chain still shows any change. Need the lock? Use a privileged container. |
| Port 25 | Behind NAT, forward ports 25, 465, 587 (and 80/443 for Let's Encrypt) to the container. |
| First start failed | Log in on the console as root, read `/var/log/mailfilter-install.log` and run `systemctl restart mailfilter-firstboot`. |
| Install step failed | The wizard shows the step, its warnings and the log. Fix the cause (usually no internet or DNS) and press *Try again*. |
| Forgot the password | *Forgot your password?* on the login page mails a link. On the console as root: `mailfilter reset-password`. |

## Building the template yourself

On a machine with Docker:

```bash
git clone -b main https://github.com/rhisijmuiden/mailfilter.git && cd mailfilter
sudo appliance/build.sh --branch main          # appliance/out/mailfilter-production_amd64.tar.zst
sudo appliance/tests/smoke.sh appliance/out/mailfilter-production_amd64.tar.zst
```

`build.sh` starts a Debian 13 container with systemd, runs the normal installer in it (`install.sh --image`), removes everything that must be unique per server (`appliance/generalize.sh`: passwords, keys, certificate authority, SSH host keys, machine ID, CrowdSec credentials, logs) and packs the file system. GitHub Actions does exactly this on every change to `main` and `test` (workflow *Proxmox template*) and publishes the result at the URLs above.
