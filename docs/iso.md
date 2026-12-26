# Installer ISO

[Nederlands](nl/iso.md) · [All documentation](README.md)

The **Mailfilter ISO** installs Debian 13 with Mailfilter already installed on a physical server or a virtual machine. Boot it, answer a few questions (disk, network, time zone, root password) and after the restart the console shows the address of the setup wizard with a one-time password. No internet is needed during the installation.

It boots on BIOS and UEFI, from a DVD, a USB stick or the CD-ROM drive of a VM (Proxmox VE, VMware, Hyper-V, KVM).

## 1. What you need

| | |
| --- | --- |
| Machine | 64-bit (amd64), 2 CPU cores, **4 GB RAM** (ClamAV alone uses about 1.5 GB), **40 GB disk** (at least 10 GB; more if you use the archive) |
| Network | A fixed IPv4 address, preferably also IPv6, with port 25 reaching the server in and out. Internet at the first start of the setup wizard (packages, virus definitions). |
| Secure Boot | Turn it off to start the ISO. The installed system boots with Secure Boot on (signed shim and GRUB from Debian). |

**The disk you choose is erased completely.**

## 2. Download

| Channel | URL |
| --- | --- |
| Production (recommended) | `https://github.com/rhisijmuiden/mailfilter/releases/latest/download/mailfilter-production_amd64.iso` |
| Test (every change first) | `https://github.com/rhisijmuiden/mailfilter/releases/download/iso-test/mailfilter-test_amd64.iso` |

The `.sha256` file next to it on the [releases page](https://github.com/rhisijmuiden/mailfilter/releases) holds the checksum (`sha256sum -c mailfilter-production_amd64.iso.sha256`).

- **USB stick**: write the file as it is, for example `sudo dd if=mailfilter-production_amd64.iso of=/dev/sdX bs=4M status=progress conv=fsync`, balenaEtcher, or Rufus in *DD image* mode.
- **Proxmox VE**: storage › ISO Images › *Download from URL*, then a VM with that ISO as CD/DVD, *OVMF (UEFI)* or *SeaBIOS*, a VirtIO SCSI or VirtIO Block disk and the *QEMU Guest Agent* option on (the agent is installed).
- **VMware / Hyper-V**: a Debian 12/13 64-bit VM (Hyper-V: generation 2, Secure Boot off for the installer).

## 3. Install

Start the machine from the ISO. The boot menu starts *Install Mailfilter* after 10 seconds. Other entries: *safe graphics* (a black screen on old video cards) and *serial console only* (servers you manage over IPMI, iDRAC or iLO serial-over-LAN, 115200 baud).

The installer asks, in English or Dutch:

1. **Disk**: the disk to install on. The installation medium itself is never offered.
2. **Network card** (when there are several) and **IPv4**: automatic (DHCP) or a fixed address with prefix length (`192.0.2.10/24`), gateway and DNS servers.
3. **IPv6**: automatic (router advertisements), a fixed address (`2001:db8::25/64`) with gateway, or none. A mail server on the internet needs IPv6 with a PTR record.
4. **Time zone**: `Europe/Amsterdam` by default.
5. **Root password** for the console and SSH (at least 10 characters), and whether root may log in over SSH with it. *No* is safer: use the console, or add an SSH key to `/root/.ssh/authorized_keys` later.
6. A summary; after *Yes* the installation takes a few minutes.

Remove the medium and press Enter to restart.

## 4. First start and setup wizard

The first start takes about a minute: the server makes its own passwords and keys and opens the setup wizard. The console then shows:

```
  RHIS Mailfilter  (1.1.0)
  ------------------------------------------------------------
  Setup (open in your browser):
    http://192.0.2.10:8080/

  Username:  admin
  Password:  Kx7m-Qa2r-Tz9p-Wb4n

  Log in and follow the setup wizard.
```

The password is a **random one-time password**, different on every server, so the wizard may be reachable from the internet. Open the address, log in and follow the wizard: it is the same as for a bare install and the Proxmox template, see [setup wizard](proxmox.md#5-setup-wizard). After *Finish setup* port 8080 closes and the password disappears from the console.

## Good to know

| | |
| --- | --- |
| Updates | Info › Check for updates › Update now, like any Mailfilter. The operating system updates on **System › Updates** (also scheduled, or *Update everything* in one go). |
| Disk layout | GPT: a BIOS boot partition, a 512 MB EFI partition and the rest ext4 for the system, plus a swap file (as large as the memory, at most 4 GB). The disk starts on BIOS and UEFI, so it can move to other hardware. |
| Network later | `/etc/network/interfaces`, then `systemctl restart networking`. |
| Drivers | Debian's kernel with free firmware plus Broadcom (bnx2, bnx2x) and Realtek network firmware and CPU microcode. |
| Installer log | `/var/log/mailfilter-iso-install.log` on the installed server. |
| Installation failed | The installer shows the failing step and offers *Try again*, a shell, or a restart. Alt+F2 opens a console on the installer (root, no password). |
| First start failed | Log in as root, read `/var/log/mailfilter-install.log` and run `systemctl restart mailfilter-firstboot`. |
| Forgot the password | *Forgot your password?* on the login page, or `mailfilter reset-password` on the console as root. |

## Unattended install

For roll-outs, add to the kernel command line (press `e` in the boot menu): `mf.auto=1 mf.disk=/dev/sda`, optionally `mf.lang=nl`, `mf.tz=Europe/Amsterdam` and `mf.done=reboot|poweroff`. It uses DHCP and IPv6 auto-configuration and locks the root password; log in through the setup wizard and set one with `passwd` later. `mf.rootpw=` sets one, but it is readable in the boot menu, so only use it in test labs.

## Building the ISO yourself

On a Debian or Ubuntu machine with Docker:

```bash
sudo apt-get install squashfs-tools xorriso mtools grub-pc-bin grub-efi-amd64-bin zstd
git clone -b main https://github.com/rhisijmuiden/mailfilter.git && cd mailfilter
sudo appliance/iso/build.sh --branch main      # appliance/out/mailfilter-production_amd64.iso
appliance/iso/tests/vm-test.sh appliance/out/mailfilter-production_amd64.iso uefi   # needs qemu and ovmf
```

`build.sh` makes the same system as the Proxmox template (`appliance/build.sh --flavor iso`: `install.sh --image`, then `generalize.sh`) with a kernel, firmware and boot loader packages, packs it as a squashfs next to a small live system with the installer, and makes a hybrid ISO with GRUB for BIOS and UEFI. GitHub Actions does this on every change to `main` and `test` (workflow *Installer ISO*), tests it in QEMU on BIOS and UEFI (install, first start, setup wizard) and publishes the result at the URLs above.
