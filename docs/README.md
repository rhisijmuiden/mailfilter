# Mailfilter documentation

[Nederlands](nl/README.md) · [Back to the project](../README.md)

## Manuals

| Manual | For whom |
| --- | --- |
| [Installation guide](installation.md) | Whoever sets up the server: requirements, installer options, first login, moving a domain over |
| [Proxmox LXC template](proxmox.md) | Installing on Proxmox: download the CT template, create the container, setup wizard |
| [Installer ISO](iso.md) | Physical servers and VMs: a bootable ISO with Debian 13 and Mailfilter already installed |
| [User manual](user-guide.md) | Customers and everyday use: mail trace, quarantine, lists, spam reports, Mailtrap, archive, reports |
| [Administrator manual](admin-guide.md) | Administrators: every screen and setting, how a message is filtered, server reference |

## Reference

| Page | About |
| --- | --- |
| [Updates and backups](updates-and-backups.md) | Channels, the update process, backup contents, remote copies, restore, own SMTP settings, event hooks |
| [Relay domains](relay-domains.md) | Outbound-only domains, SMTP accounts, sender lock |
| [DKIM key rotation](dkim-rotation.md) | How keys are rotated automatically and safely |
| [Mailtrap](mailtrap.md) | Catching mail from test environments |
| [System status and SNMP](monitoring.md) | CPU, memory, disks and database over time; SNMP monitoring with MIB and templates |
| [Link protection](link-protection.md) | Checking links in incoming mail when they are clicked |
| [Archive](archive.md) | The tamper-evident mail archive, retention, legal hold, export and verification |
| [Cluster](cluster.md) | Several Mailfilter servers with one configuration |
| [REST API](api.md) | API keys, scopes and examples |

What changed per version: [CHANGELOG.md](../CHANGELOG.md).
