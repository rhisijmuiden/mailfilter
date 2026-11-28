# System status and SNMP monitoring

[Nederlands](nl/monitoring.md)

## System status

**Overview › System status** (admins) shows how the server is doing:

- **Now**, refreshed every few seconds: CPU (and time spent waiting for disks), load average against the number of cores, memory and swap, uptime, the mail queue (active, deferred, on hold, and messages waiting for more than an hour), disk I/O, database size and the services.
- **Disk space** per file system, and the **largest database tables**.
- **Over time** (1 hour to 30 days): CPU, load, memory, disk I/O, disk busy, network, disk space and database size.

A timer (`mailfilter-sysstats.timer`) measures once a minute and keeps the values for 35 days. When it stops, the page says so.

## SNMP

**System › SNMP** lets monitoring software read Mailfilter. It is off until you switch it on.

- **SNMPv2c communities** and **SNMPv3 users** (SHA-224 to SHA-512, AES-128 to AES-256; with or without encryption). **SNMPv1 is never answered**, and MD5 and DES are not offered.
- **Allowed sources**: the monitoring servers that may use a community (also per community). The port is added to the firewall automatically (Security › Firewall), where you choose who may reach it.
- **Listen addresses** and **port** (UDP, standard 161), location and contact.
- Optionally the standard system values (HOST-RESOURCES, UCD-SNMP, IF-MIB) for CPU, memory, storage, interfaces and disk I/O.
- Secrets are stored encrypted and never shown again unless you press the eye button (that is logged in the audit log).

### What can be read

All values are in **MAILFILTER-MIB**, under `1.3.6.1.4.1.8072.9999.9999.25` (Net-SNMP's branch for local extensions), refreshed every minute:

| Branch | Values |
|---|---|
| `.1` info | version, host name, age of the values, uptime, services total / not running (and which) |
| `.2` queue | active, deferred, on hold (quarantine), incoming, total, stuck for more than an hour |
| `.3` mail | per 5 minutes, 1 hour and 24 hours: total, in, out, delivered, spam, virus, refused, failed, delayed |
| `.4` system | CPU and I/O wait (hundredths of a percent), load ×100, cores, memory and swap (KiB), disk read/write and network (bytes/s), IOPS, disk busy, database size (MiB) |
| `.5` disks | table per file system: mount point, size, used, percentage |

Try it: `snmpwalk -v3 -l authPriv -u monitor -a SHA-256 -A … -x AES -X … mailfilter.example.nl 1.3.6.1.4.1.8072.9999.9999.25`

### Templates

The page has downloads that always match the installed version:

- **MIB file** (`MAILFILTER-MIB.txt`).
- **Zabbix** 7.0+: template with all items, disk discovery, triggers (deferred queue, stuck mail, service down, statistics stopped, CPU, disk full, viruses) with macros for the limits, and a dashboard. Import under *Data collection › Templates*; link *Linux by SNMP* as well for the standard values.
- **LibreNMS**: a device type (recognised by sysObjectID) with sensors for queues, mail, spam, viruses and disks. ZIP with a README.
- **PRTG**: MIB for the Paessler MIB Importer (SNMP Library sensor), all OIDs as CSV and suggested *SNMP Custom Advanced* sensors. ZIP with a README.
- **Prometheus**: `generator.yml` for the snmp_exporter generator.
