# Installatiehandleiding

[English](../installation.md) · [Alle documentatie](README.md)

Deze handleiding brengt je van een kale Debian 13-server naar een werkende Mailfilter die de mail van je eerste domein filtert.

> **Op Proxmox?** Gebruik dan de kant-en-klare [Proxmox LXC-template](proxmox.md): download hem in Proxmox, maak een container aan, en een wizard in de webinterface doet de rest.
>
> **Nieuwe fysieke server of VM?** De [installatie-ISO](iso.md) zet er in een paar minuten Debian 13 met Mailfilter op, zonder internet.

## 1. Wat je nodig hebt

| | |
| --- | --- |
| Server | Een verse installatie van **Debian 13 (trixie)**, 64-bit, verder niets erop. Minimaal 2 CPU-cores, 4 GB RAM (ClamAV gebruikt alleen al ongeveer 1,5 GB) en 40 GB schijf. Meer schijf als je het archief gebruikt. |
| Netwerk | Een publiek IPv4-adres, liefst ook IPv6, waarbij poort 25 de server bereikt. De webinterface kan direct op internet staan, achter een firewall of in een DMZ, of achter een reverse proxy (zie *Webinterface* hieronder). |
| Poort 25 | Open **in en uit**. Veel cloudproviders blokkeren uitgaand poort 25 standaard; vraag ze die open te zetten. |
| Hostnaam | Een naam zoals `mailfilter01.voorbeeld.nl` met een **A**-record (en **AAAA** voor IPv6) naar de server. |
| Reverse DNS | Een **PTR**-record voor elk IP-adres dat terugwijst naar die hostnaam. Dit stel je in bij je hostingprovider. Zonder PTR weigeren veel ontvangers je mail. |
| Toegang | Roottoegang via SSH. |

## 2. Installeren

Log in als root en voer uit:

```bash
apt-get install -y git
git clone -b main https://github.com/rhisijmuiden/mailfilter.git /opt/mailfilter
/opt/mailfilter/install/install.sh
```

Gebruik `-b test` in plaats van `-b main` voor een testserver: die volgt het testkanaal, waar elke wijziging als eerste komt. Je kunt later in de webinterface van kanaal wisselen.

De installer vraagt niets. In een paar minuten installeert hij de software, de database en de webinterface, en opent hij de **installatiewizard** in je browser:

```
http://<adres van de server>:8080/      gebruikersnaam  admin      wachtwoord  Ab3d-Ef4g-Hj5k-Mn6p
```

Het wachtwoord is een willekeurig eenmalig wachtwoord dat de installer aan het eind laat zien (en tot het afronden van de setup in `/etc/mailfilter/initial-admin-password` bewaart). De wizard staat open op poort 8080 tot je hem afrondt, dus een server die direct aan internet hangt krijgt geen bekend wachtwoord. Het Proxmox-template gebruikt wel **admin** / **Mailfilter**.

De maildiensten blijven uit tot de wizard ze heeft ingericht. In de wizard:

1. kies je **je eigen gebruikersnaam en wachtwoord** (en het e-mailadres voor een vergeten wachtwoord);
2. zet je eventueel **tweestapsaanmelding** aan (aanbevolen als de server direct aan internet hangt);
3. geef je de **servernaam** en het adres voor meldingen;
4. kies je **netwerk & webtoegang**: direct aan internet (Let's Encrypt), achter een firewall, achter een reverse proxy of gewoon HTTP, het IPv4- en IPv6-adres waarop hij luistert, en de poort;
5. druk je op **Installeren**: elke stap krijgt een statusbolletje (bezig, klaar, waarschuwing, mislukt) en het live log laat zien wat er gebeurt, pakket voor pakket. Dit duurt ongeveer 10 tot 15 minuten;
6. daarna, nog steeds in de wizard: **modules**, **domeinen**, **relaytoegang**, **e-mail versturen** en **back-ups**;
7. **Instellen afronden** sluit poort 8080; vanaf dan gebruik je het adres uit stap 4.

Aan het eind controleert de installatie zichzelf: elke dienst en timer, en de DNS van de hostnaam (A- en AAAA-records en de PTR van elk adres, vergeleken als IP-adres). Het volledige log staat in `/var/log/mailfilter-install.log`.

### Opties

Alles kan ook op de opdrachtregel worden meegegeven: dan richt de installer alles in één keer in, zonder wizard. Bijvoorbeeld:

```bash
/opt/mailfilter/install/install.sh --non-interactive \
  --hostname mailfilter01.voorbeeld.nl --admin-email beheer@voorbeeld.nl \
  --domain voorbeeld.nl --destination mail.voorbeeld.nl \
  --relay-net 203.0.113.25 --relay-net 2001:db8:42::/64 \
  --relay-port 2525 --ssh-from 198.51.100.7
```

| Optie | Betekenis |
| --- | --- |
| `--hostname NAAM` | Volledige hostnaam van deze server |
| `--admin-email ADRES` | Login van de beheerder en adres voor meldingen en certificaatberichten |
| `--domain DOMEIN` | Eerste domein om te filteren (optioneel) |
| `--destination HOST` | Mailserver die schone mail voor `--domain` ontvangt |
| `--relay-net CIDR` | Server of netwerk dat mail via Mailfilter naar buiten mag sturen (IPv4 of IPv6). Herhaalbaar |
| `--relay-port POORT` | Extra relaypoort naast 587 en 465, bijvoorbeeld 2525. Herhaalbaar |
| `--ssh-from CIDR` | SSH alleen toestaan vanaf dit adres of netwerk. Herhaalbaar. Zonder deze optie blijft SSH open (CrowdSec bewaakt het wel) |
| `--web-mode MODUS` | Hoe de webinterface bereikbaar is: `public`, `internal`, `proxy` of `http` (zie hieronder) |
| `--trusted-proxy CIDR` | Adres van de reverse proxy (`proxy`). Herhaalbaar |
| `--web-url URL` | Adres dat gebruikers openen op de reverse proxy (`proxy`), standaard `https://<hostnaam>` |
| `--web-port POORT` | HTTPS-poort voor `internal` (standaard 443; poort 80 stuurt erheen door), HTTP-poort voor `proxy` (standaard 8080) of `http` (standaard 80) |
| `--web-listen-v4 ADRES`, `--web-listen-v6 ADRES` | Het adres waarop de webinterface luistert per IP-versie: een adres, `all` (standaard) of `none` |
| `--admin-login NAAM` | Gebruikersnaam van de eerste webbeheerder (standaard `admin`) |
| `--admin-password-stdin` | Het wachtwoord van de eerste beheerder van stdin lezen |
| `--setup` | Alleen het eerste deel (software en de installatiewizard op poort 8080); de standaard zonder opties |
| `--web-from CIDR` | Webinterface alleen bereikbaar vanaf hier (`internal`, `http`). Herhaalbaar |
| `--web-cert BESTAND`, `--web-key BESTAND` | Eigen certificaat en sleutel (PEM) voor `internal` in plaats van het zelfgemaakte |
| `--skip-certificate` | Nog geen Let's Encrypt-certificaat aanvragen (DNS nog niet klaar) |
| `--non-interactive` | Nooit vragen; stoppen als een verplichte waarde ontbreekt |
| `--reconfigure` | Alles opnieuw toepassen met de instellingen van de vorige installatie, zonder vragen |

De installer opnieuw draaien is veilig: zonder opties op een ingerichte server past hij de configuratie opnieuw toe en houdt sleutels, wachtwoorden, lijsten en de database.

### Webinterface: op internet, in een DMZ of achter een proxy

| Modus | Wanneer | Wat er gebeurt |
| --- | --- | --- |
| `public` (standaard) | De server staat direct op internet | HTTPS met een Let's Encrypt-certificaat op poort 80 en 443, automatisch vernieuwd. Nodig voor MTA-STS en linkbescherming. |
| `internal` | Achter een firewall of in een DMZ | HTTPS met een certificaat dat Caddy zelf maakt (of je eigen met `--web-cert`/`--web-key`). **Geen Let's Encrypt-aanvraag.** Browsers waarschuwen tot je het vertrouwt. Eventueel alleen vanaf `--web-from`. |
| `proxy` | Achter nginx, HAProxy, Traefik of een vergelijkbare reverse proxy | Gewone HTTP op `--web-port` (8080), alleen bereikbaar vanaf `--trusted-proxy`. De proxy doet HTTPS; zijn `X-Forwarded-For` en `X-Forwarded-Proto` worden vertrouwd, zodat het auditlog de echte bezoeker toont. |
| `http` | Een afgesloten beheernetwerk | Gewone HTTP zonder versleuteling. De installer waarschuwt; beperk met `--web-from` wie mag verbinden. |

```bash
# In een DMZ, webinterface alleen vanaf het kantoornetwerk:
install.sh --web-mode internal --web-from 192.168.10.0/24
# Achter een reverse proxy op 10.0.0.5 die https://mail.voorbeeld.nl serveert:
install.sh --web-mode proxy --trusted-proxy 10.0.0.5 --web-url https://mail.voorbeeld.nl
```

Het filteren van mail is in elke modus gelijk; poort 25 moet de server nog steeds bereiken. Je kunt later omschakelen onder **Systeem › Netwerk & webtoegang**, waar je ook het IPv4- en IPv6-luisteradres en de poort instelt. Buitengesloten? Op de server: `sudo /opt/mailfilter/install/web-access.sh --mode public` (of een andere modus).

### Wat er geïnstalleerd wordt

| Onderdeel | Wat het doet |
| --- | --- |
| Postfix | Inkomend op poort 25 met postscreen, relay op 587 (STARTTLS), 465 (TLS) en je extra poorten, een afleverwachtrij per domein, IPv4 en IPv6 |
| Rspamd | Spamscore, SPF, DKIM-ondertekening, DMARC, ARC, greylisting, blocklists, Bayes-leren, throttling, toestaan- en blokkeerlijsten |
| ClamAV | Virusscan in beide richtingen |
| Dovecot | Wachtwoordcontrole voor SMTP-accounts, IMAP voor de Mailtrap; geen mailboxen |
| unbound | Eigen DNS-resolver voor blocklists en DNSSEC |
| Caddy + Let's Encrypt | De webinterface (standaard via HTTPS); het Let's Encrypt-certificaat wordt ook voor SMTP-TLS gebruikt en wordt automatisch vernieuwd |
| nftables + CrowdSec | Firewall en automatisch blokkeren van aanvallers |
| PostgreSQL, Redis | Database van de webapp, opslag voor het spamfilter |
| Mailfilter-webapp | De webinterface en API, de mailtrace-verzamelaar en de timers voor backups, rapporten, meldingen en meer |
| unattended-upgrades | 's Nachts beveiligingsupdates van Debian |

### Firewall

Open vanaf het internet: **25** (mail in), de webinterface (**80** en **443** in modus `public` en `internal`, of de `--web-port` vanaf de proxy of de `--web-from`-netwerken), **465** en **587** (relay), je extra relaypoorten, **22** (SSH, of alleen vanaf `--ssh-from`) en **993** alleen zolang een Mailtrap-mailbox IMAP toestaat. Al het andere is dicht.

## 3. Eerste keer inloggen en wachtwoorden

De wizard begint met de login **admin** en het eenmalige wachtwoord, en vraagt als eerste om je eigen gebruikersnaam en wachtwoord. Daarna:

1. Klik op **Info** (onderaan het linkermenu) om de versie te controleren en of het kanaal klopt.
2. Tweestapsaanmelding overgeslagen in de wizard? Zet het altijd later aan onder **Mijn account › Tweestapsaanmelding**.

**Wachtwoord vergeten?** Gebruik **Wachtwoord vergeten?** op de inlogpagina: er gaat een link naar je e-mailadres (een uur geldig, één keer). Op de server, als root:

```bash
mailfilter reset-password            # de eerste beheerder; vraagt om het nieuwe wachtwoord
mailfilter reset-password reinder    # een bepaalde login
mailfilter reset-password --generate # geeft een nieuw willekeurig wachtwoord
mailfilter reset-2fa reinder         # telefoon en herstelcodes kwijt
mailfilter users                     # alle logins
mailfilter status                    # versie en diensten
```

## 4. De basis instellen

Loop deze stappen door in de webinterface. De [beheerdershandleiding](beheerdershandleiding.md) legt elk scherm uit.

1. **Systeem › E-mail verzenden**: hoe Mailfilter zijn eigen mail verstuurt (meldingen, rapporten). De standaard, *via deze Mailfilter*, is voor de meeste situaties goed. Druk op **Testbericht versturen**.
2. **Systeem › Meldingen**: kies waar meldingen heen gaan (e-mail, Telegram of webhook).
3. **Systeem › Backups**: controleer het nachtelijke schema en stel een **externe kopie** in (SCP aanbevolen). Bewaar het wachtwoord voor de versleuteling in je wachtwoordmanager.
4. **DNS-toolbox › Cloudflare**: staan je domeinen bij Cloudflare, vul dan een API-token in met *Zone:Read* en *DNS:Edit*. Mailfilter kan dan alle records voor je publiceren.
5. **Configuratie › Domeinen**: voeg je domeinen toe (of gebruik **Systeem › Import uit PMG** als je van Proxmox Mail Gateway komt).
6. **Configuratie › Relay-toegang**: voeg de webservers en mailservers toe die via Mailfilter mail naar buiten mogen sturen.

## 5. Een domein overzetten

Per domein:

1. **Voeg het toe** onder Configuratie › Domeinen als *transportdomein* met zijn mailserver, of als *relaydomein* als het alleen verstuurt.
2. **Controleer de DNS** in de DNS-toolbox (*Domein controleren*). Publiceer SPF (Mailfilter voegt `include:_spf.<hostnaam>` toe aan het bestaande record), DKIM en eventueel DMARC met rapporten naar Mailfilter.
3. **Laat je mailserver via Mailfilter versturen** (zet zijn IP onder Relay-toegang en stel Mailfilter in als smarthost), en controleer in de mailtrace dat uitgaande mail wordt afgeleverd en met DKIM is ondertekend.
4. **Zorg dat je mailserver mail van Mailfilter accepteert** en, zodra je live bent, alleen nog van Mailfilter.
5. **Ga live**: druk in de DNS-toolbox op **Go live** voor het domein (Cloudflare), of wijzig het MX-record bij je DNS-provider naar de hostnaam van Mailfilter. Binnenkomende mail loopt nu via Mailfilter. Volg het in de mailtrace.

Gebruik voor Microsoft 365 of Google Workspace in plaats daarvan **Configuratie › Cloud-mail**: de wizard leidt je door connectors, DNS en afsluiten.

## 6. Updaten

Klik op **Info › Controleren op updates › Nu updaten**. Mailfilter maakt een backup, installeert de nieuwe versie, past de configuratie opnieuw toe en draait zichzelf terug als dat misgaat. Op de opdrachtregel:

```
sudo mailfilter update                      # de nieuwste versie op het kanaal van deze server
sudo mailfilter update --check              # alleen laten zien wat er nieuw is
sudo mailfilter update --channel production # van kanaal wisselen (test of production) en updaten
```

Zie [updates en backups](updates-en-backups.md).

## Problemen oplossen

| Probleem | Wat te doen |
| --- | --- |
| Let's Encrypt mislukt | Het A/AAAA-record wijst nog niet naar de server, of poort 80 is dicht. Herstel de DNS en draai `install.sh --reconfigure`. Gebruik `--skip-certificate` om eerst te installeren. |
| Uitgaande mail blijft in de wachtrij | Poort 25 uitgaand wordt door de provider geblokkeerd. De mailtrace toont "connection timed out". Vraag de provider hem te openen. |
| Mail wordt door Gmail of Microsoft geweigerd | Controleer PTR, SPF en DKIM in de DNS-toolbox (*Domein controleren*), en *Blacklistcontrole* voor je IP. |
| Een service draait niet | Het dashboard toont welke. Draai `install.sh --reconfigure`; het log in `/var/log/mailfilter-install.log` vertelt waarom het misging. |
| Buitengesloten door tweestapsverificatie | `mailfilter-admin reset-2fa jij@voorbeeld.nl` op de server. |
