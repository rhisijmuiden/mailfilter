# Installatie-ISO

[English](../iso.md) · [Alle documentatie](README.md)

De **Mailfilter-ISO** installeert Debian 13 met Mailfilter al geïnstalleerd op een fysieke server of een virtuele machine. Start ervan op, beantwoord een paar vragen (schijf, netwerk, tijdzone, rootwachtwoord) en na de herstart staat op de console het adres van de installatiewizard met een eenmalig wachtwoord. Tijdens de installatie is geen internet nodig.

Hij start op BIOS en UEFI, vanaf een dvd, een USB-stick of de cd-romspeler van een VM (Proxmox VE, VMware, Hyper-V, KVM).

## 1. Wat je nodig hebt

| | |
| --- | --- |
| Machine | 64-bit (amd64), 2 CPU-cores, **4 GB RAM** (ClamAV gebruikt alleen al zo'n 1,5 GB), **40 GB schijf** (minstens 10 GB; meer als je het archief gebruikt) |
| Netwerk | Een vast IPv4-adres, liefst ook IPv6, met poort 25 in en uit bereikbaar. Internet bij de eerste start van de installatiewizard (pakketten, virusdefinities). |
| Secure Boot | Zet het uit om de ISO te starten. Het geïnstalleerde systeem start wel met Secure Boot aan (ondertekende shim en GRUB van Debian). |

**De schijf die je kiest wordt helemaal gewist.**

## 2. Downloaden

| Kanaal | URL |
| --- | --- |
| Productie (aangeraden) | `https://github.com/rhisijmuiden/mailfilter/releases/latest/download/mailfilter-production_amd64.iso` |
| Test (elke wijziging eerst) | `https://github.com/rhisijmuiden/mailfilter/releases/download/iso-test/mailfilter-test_amd64.iso` |

Het `.sha256`-bestand ernaast op de [releasepagina](https://github.com/rhisijmuiden/mailfilter/releases) bevat de controlesom (`sha256sum -c mailfilter-production_amd64.iso.sha256`).

- **USB-stick**: schrijf het bestand zoals het is, bijvoorbeeld `sudo dd if=mailfilter-production_amd64.iso of=/dev/sdX bs=4M status=progress conv=fsync`, balenaEtcher, of Rufus in *DD-image*-modus.
- **Proxmox VE**: opslag › ISO Images › *Download from URL*, dan een VM met die ISO als cd/dvd, *OVMF (UEFI)* of *SeaBIOS*, een VirtIO SCSI- of VirtIO Block-schijf en de optie *QEMU Guest Agent* aan (de agent is geïnstalleerd).
- **VMware / Hyper-V**: een Debian 12/13 64-bit VM (Hyper-V: generatie 2, Secure Boot uit voor de installer).

## 3. Installeren

Start de machine vanaf de ISO. Het opstartmenu start *Install Mailfilter* na 10 seconden. Andere keuzes: *safe graphics* (zwart scherm op oude videokaarten) en *serial console only* (servers die je via IPMI, iDRAC of iLO serial-over-LAN beheert, 115200 baud).

De installer vraagt, in het Engels of Nederlands:

1. **Schijf**: de schijf om op te installeren. Het installatiemedium zelf wordt nooit aangeboden.
2. **Netwerkkaart** (als er meer zijn) en **IPv4**: automatisch (DHCP) of een vast adres met prefixlengte (`192.0.2.10/24`), gateway en DNS-servers.
3. **IPv6**: automatisch (router advertisements), een vast adres (`2001:db8::25/64`) met gateway, of geen. Een mailserver op internet heeft IPv6 met een PTR-record nodig.
4. **Tijdzone**: standaard `Europe/Amsterdam`.
5. **Rootwachtwoord** voor de console en SSH (minstens 10 tekens), en of root daarmee via SSH mag inloggen. *Nee* is veiliger: gebruik de console, of zet later een SSH-sleutel in `/root/.ssh/authorized_keys`.
6. Een samenvatting; na *Ja* duurt de installatie een paar minuten.

Haal het medium eruit en druk op Enter om te herstarten.

## 4. Eerste start en installatiewizard

De eerste start duurt ongeveer een minuut: de server maakt zijn eigen wachtwoorden en sleutels en opent de installatiewizard. Op de console staat dan:

```
  RHIS Mailfilter  (1.1.0)
  ------------------------------------------------------------
  Setup (open in your browser):
    http://192.0.2.10:8080/

  Username:  admin
  Password:  Kx7m-Qa2r-Tz9p-Wb4n

  Log in and follow the setup wizard.
```

Het wachtwoord is een **willekeurig eenmalig wachtwoord**, op elke server anders, dus de wizard mag vanaf internet bereikbaar zijn. Open het adres, log in en volg de wizard: die is hetzelfde als bij een kale installatie en de Proxmox-template, zie [installatiewizard](proxmox.md#5-installatiewizard). Na *Instellen afronden* gaat poort 8080 dicht en verdwijnt het wachtwoord van de console.

## Goed om te weten

| | |
| --- | --- |
| Updates | Info › Controleren op updates › Nu updaten, zoals elke Mailfilter. Het besturingssysteem werk je bij op **Systeem › Updates** (ook gepland, of *Alles bijwerken* in één keer). |
| Schijfindeling | GPT: een BIOS-bootpartitie, een EFI-partitie van 512 MB en de rest ext4 voor het systeem, plus een swapbestand (zo groot als het geheugen, hooguit 4 GB). De schijf start op BIOS en UEFI, dus kan naar andere hardware verhuizen. |
| Netwerk later | `/etc/network/interfaces`, daarna `systemctl restart networking`. |
| Drivers | De Debian-kernel met vrije firmware plus Broadcom- (bnx2, bnx2x) en Realtek-netwerkfirmware en CPU-microcode. |
| Installatielog | `/var/log/mailfilter-iso-install.log` op de geïnstalleerde server. |
| Installatie mislukt | De installer toont de stap die misging en biedt *Opnieuw proberen*, een shell of herstarten. Alt+F2 opent een console op de installer (root, zonder wachtwoord). |
| Eerste start mislukt | Log in als root, lees `/var/log/mailfilter-install.log` en draai `systemctl restart mailfilter-firstboot`. |
| Wachtwoord vergeten | *Wachtwoord vergeten?* op de inlogpagina, of `mailfilter reset-password` op de console als root. |

## Onbeheerd installeren

Voor uitrol, zet op de kernelregel (druk `e` in het opstartmenu): `mf.auto=1 mf.disk=/dev/sda`, eventueel `mf.lang=nl`, `mf.tz=Europe/Amsterdam` en `mf.done=reboot|poweroff`. Dit gebruikt DHCP en IPv6-autoconfiguratie en vergrendelt het rootwachtwoord; log in via de installatiewizard en zet later een wachtwoord met `passwd`. `mf.rootpw=` zet er een, maar dat is leesbaar in het opstartmenu, dus alleen voor testomgevingen.

## Zelf de ISO bouwen

Op een Debian- of Ubuntu-machine met Docker:

```bash
sudo apt-get install squashfs-tools xorriso mtools grub-pc-bin grub-efi-amd64-bin zstd
git clone -b main https://github.com/rhisijmuiden/mailfilter.git && cd mailfilter
sudo appliance/iso/build.sh --branch main      # appliance/out/mailfilter-production_amd64.iso
appliance/iso/tests/vm-test.sh appliance/out/mailfilter-production_amd64.iso uefi   # heeft qemu en ovmf nodig
```

`build.sh` maakt hetzelfde systeem als de Proxmox-template (`appliance/build.sh --flavor iso`: `install.sh --image`, daarna `generalize.sh`) met een kernel, firmware en bootloaderpakketten, pakt het in als squashfs naast een klein live-systeem met de installer, en maakt een hybride ISO met GRUB voor BIOS en UEFI. GitHub Actions doet dit bij elke wijziging op `main` en `test` (workflow *Installer ISO*), test hem in QEMU op BIOS en UEFI (installatie, eerste start, installatiewizard) en zet het resultaat op de URL's hierboven.
