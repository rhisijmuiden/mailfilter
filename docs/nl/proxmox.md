# Proxmox LXC-template

[English](../proxmox.md) · [Alle documentatie](README.md)

Mailfilter is ook beschikbaar als kant-en-klare **Proxmox CT-template**: een Debian 13-container waarin alles al geïnstalleerd is. Je downloadt hem in Proxmox, maakt er een container van, en de console toont het webadres met een gebruikersnaam en wachtwoord. De rest van de inrichting gaat via een wizard in de webinterface.

## 1. Wat je nodig hebt

| | |
| --- | --- |
| Proxmox VE | 8.4 of nieuwer (9 aanbevolen: die is ook op Debian 13 gebaseerd) |
| Container | 2 CPU-cores, **4 GB RAM** (ClamAV gebruikt alleen al zo'n 1,5 GB), 512 MB swap, **40 GB schijf** (meer als je het archief gebruikt) |
| Netwerk | Een vast IPv4-adres, liefst ook IPv6, met poort 25 in en uit naar de container. Internettoegang bij de eerste start (pakketten, virusdefinities). |

## 2. Template downloaden

Kies in Proxmox een opslag met containertemplates (meestal **local**), dan **CT Templates › Download from URL**:

| Kanaal | URL |
| --- | --- |
| Productie (aanbevolen) | `https://github.com/rhisijmuiden/mailfilter/releases/latest/download/mailfilter-production_amd64.tar.zst` |
| Test (elke wijziging eerst) | `https://github.com/rhisijmuiden/mailfilter/releases/download/ct-test/mailfilter-test_amd64.tar.zst` |

Klik op **Query URL** en dan **Download**. Vul eventueel de SHA-256-controlesom in uit het `.sha256`-bestand ernaast op de [releasespagina](https://github.com/rhisijmuiden/mailfilter/releases).

Op de commandoregel van de Proxmox-host doet dit hetzelfde:

```bash
cd /var/lib/vz/template/cache
wget https://github.com/rhisijmuiden/mailfilter/releases/latest/download/mailfilter-production_amd64.tar.zst
```

De URL geeft altijd de nieuwste versie. Een container die je al gemaakt hebt heeft geen nieuwe template nodig: die werkt zichzelf bij vanuit de webinterface (Info › Controleren op updates).

## 3. Container aanmaken

**Create CT** in Proxmox:

1. **General**: een hostnaam, bijvoorbeeld `mailfilter01` (of de volledige naam `mailfilter01.example.nl`), en een rootwachtwoord of SSH-sleutel voor de console. Laat *Unprivileged container* aan.
2. **Template**: de Mailfilter-template.
3. **Disks**: 40 GB of meer.
4. **CPU / Memory**: 2 cores, 4096 MB geheugen, 512 MB swap.
5. **Network**: het **IP-adres** van de container. Gebruik een vast adres (IPv4/CIDR en gateway, en IPv6 als je dat hebt). Het adres stel je hier in, in Proxmox, niet in de container.
6. **DNS**: laten staan. Mailfilter gebruikt na de eerste start zijn eigen resolver.
7. Vink **Start after created** aan en rond af.

Zorg dat *Options › Features › nesting* aan staat (Proxmox doet dat bij nieuwe unprivileged containers): Debian 13 heeft het nodig.

## 4. Eerste start

De eerste start duurt ongeveer een minuut en heeft geen internet nodig: de container maakt zijn eigen wachtwoorden en sleutels en opent de installatiewizard. Er wordt niets gevraagd, en de maildiensten blijven uit tot de wizard ze installeert. Open de **Console** van de container; als hij klaar is staat er:

```
  RHIS Mailfilter  (1.1.0)
  ------------------------------------------------------------
  Setup (open in your browser):
    http://192.168.1.50:8080/

  Username:  admin
  Password:  Mailfilter

  Log in and follow the setup wizard.
```

Druk in de console op Enter als er nog *being prepared* staat. Na inloggen als root zie je dezelfde tekst (of met `mailfilter setup-url`).

## 5. Installatiewizard

Open het adres in je browser en log in met **admin** / **Mailfilter**.

Omdat deze login bekend is, antwoordt de wizard op poort 8080 alleen aan privénetwerken (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 en IPv6 fc00::/7). Heeft de container alleen een publiek adres, rond de installatie dan af vanaf een machine in hetzelfde privénetwerk, of tijdelijk via een SSH-tunnel (`ssh -L 8080:127.0.0.1:8080 root@<container>`).

De wizard opent vanzelf:

1. **Je login**: je eigen gebruikersnaam (bijvoorbeeld `admin` of je naam), je e-mailadres voor een vergeten wachtwoord, en **je eigen wachtwoord**.
2. **Tweestapsaanmelding**: optioneel; aanbevolen als de server direct aan internet hangt. Kan ook later onder *Mijn account*.
3. **Server**: de echte hostnaam (bijvoorbeeld `mailfilter01.example.nl`, met een A- en AAAA-record ernaartoe) en het e-mailadres voor meldingen.
4. **Netwerk & webtoegang**: direct aan internet (*Let's Encrypt*, de hostnaam moet hierheen wijzen en poort 80 bereikbaar zijn), achter een firewall of in een DMZ (eigen certificaat), achter een reverse proxy, of gewoon HTTP. Ook het **IPv4- en IPv6-adres** waarop de webinterface luistert en de **poort** (bijvoorbeeld 8443).
5. **Installeren**: controleer de keuzes en druk op *Installeren*. Elke stap krijgt een statusbolletje (bezig, klaar, waarschuwing, mislukt) en het live log laat zien wat er gebeurt, pakket voor pakket. Dit duurt 5 tot 15 minuten en heeft internet nodig (virusdefinities, CrowdSec, Let's Encrypt).
6. **Modules**, **Domeinen**, **Relaytoegang**, **E-mail versturen** en **Back-ups**: de gewone pagina's, dus je kunt elke stap overslaan en alles later in het menu wijzigen.
7. **Klaar**: druk op *Instellen afronden*. Poort 8080 sluit, het eerste wachtwoord verdwijnt van de console, en je gaat verder op het adres uit stap 4.

Ga daarna verder met *Een domein overzetten* in de [installatiehandleiding](installatie.md).

## Goed om te weten

| | |
| --- | --- |
| Updates | Zoals bij elke Mailfilter: Info › Controleren op updates › Nu bijwerken. Productie- of testkanaal wissel je daar ook. |
| Back-ups | De Mailfilter-back-ups (Systeem › Back-ups) bevatten configuratie, database, DKIM-sleutels en archief. Proxmox-back-ups (vzdump) van de container zijn een goede aanvulling. |
| Hostnaam | Mailfilter houdt de naam uit de wizard aan, ook als Proxmox een andere toont (`/etc/.pve-ignore.hostname`). Zet dezelfde naam in Proxmox om verwarring te voorkomen. |
| DNS | Mailfilter laat de container zijn eigen resolver gebruiken (nodig voor blocklists) en zorgt dat Proxmox die niet overschrijft (`/etc/.pve-ignore.resolv.conf`). |
| PTR | Vraag de eigenaar van het publieke IP-adres om een PTR-record naar de hostnaam. Achter NAT gebruik je het publieke adres in de DNS-toolbox. |
| Archiefvergrendeling | Een unprivileged container kan gearchiveerde mail niet onveranderbaar maken (`chattr +i`). Mailfilter waarschuwt hiervoor; het archief werkt wel en de hashketen laat elke wijziging nog steeds zien. Vergrendeling nodig? Gebruik een privileged container. |
| Poort 25 | Achter NAT stuur je poort 25, 465, 587 (en 80/443 voor Let's Encrypt) door naar de container. |
| Eerste start mislukt | Log op de console in als root, lees `/var/log/mailfilter-install.log` en voer `systemctl restart mailfilter-firstboot` uit. |
| Installatiestap mislukt | De wizard toont de stap, de waarschuwingen en het log. Los de oorzaak op (meestal geen internet of DNS) en druk op *Opnieuw proberen*. |
| Wachtwoord vergeten | *Wachtwoord vergeten?* op de inlogpagina mailt een link. Op de console als root: `mailfilter reset-password`. |

## Zelf de template bouwen

Op een machine met Docker:

```bash
git clone -b main https://github.com/rhisijmuiden/mailfilter.git && cd mailfilter
sudo appliance/build.sh --branch main          # appliance/out/mailfilter-production_amd64.tar.zst
sudo appliance/tests/smoke.sh appliance/out/mailfilter-production_amd64.tar.zst
```

`build.sh` start een Debian 13-container met systemd, draait daarin de gewone installer (`install.sh --image`), verwijdert alles wat per server uniek moet zijn (`appliance/generalize.sh`: wachtwoorden, sleutels, certificaatautoriteit, SSH-hostsleutels, machine-ID, CrowdSec-gegevens, logs) en pakt het bestandssysteem in. GitHub Actions doet precies dit bij elke wijziging op `main` en `test` (workflow *Proxmox template*) en publiceert het resultaat op de URL's hierboven.
