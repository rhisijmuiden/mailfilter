# Updates en backups

## Versies en branches

Het versienummer staat in het bestand `VERSION` (bijvoorbeeld `0.1.0`). De server draait een git-checkout in `/opt/mailfilter` op een van twee branches:

| Branch | Kanaal | Getoond als |
| --- | --- | --- |
| `main` | Productie | `0.1.0` |
| `test` | Test, elke wijziging komt hier eerst | `0.1.0-test+abc1234` (versie, branch en commit) |

## Updaten

Open in de webinterface **Info** en klik op **Controleren op updates**. Je ziet de nieuwste versie van beide branches en de wijzigingen sinds jouw versie. **Updaten** doet dan:

1. een backup maken (incrementeel, of volledig als die aan de beurt is);
2. de checkout naar de nieuwste commit van de branch zetten;
3. de installer opnieuw draaien met de opgeslagen instellingen (`install.sh --reconfigure`), die de configuratie bijwerkt en de diensten herstart;
4. als stap 3 mislukt, de vorige versie terugzetten en de installer opnieuw draaien, zodat de server blijft werken.

Wisselen tussen productie en test gaat op dezelfde manier. Een branch die deze updater nog niet bevat, kan niet vanuit de webinterface geïnstalleerd worden; je krijgt dan een melding en er verandert niets.

De update draait als achtergrondtaak onder systemd en loopt dus door als de webinterface herstart. Voortgang en log zie je in de webinterface (`mailfilterctl job status ID` en `mailfilterctl job log ID` op de server). Er draait steeds maar één taak tegelijk (update, backup of restore).

## Backups

In de webinterface: **Systeem > Backups**. Daar zie je alle backups, maak je direct een volledige of incrementele backup, pas je de planning aan, controleer je een backup en zet je hem terug.

Een backup bevat:

| Onderdeel | Waar het vandaan komt |
| --- | --- |
| Bestanden | `/etc/mailfilter` (alle instellingen, lijsten, wachtwoorden), `/var/lib/rspamd/dkim` (DKIM-sleutels), `/etc/letsencrypt` (certificaten), `/var/spool/postfix/hold` (quarantaine) |
| Database | PostgreSQL-database `mailfilter` (mailtrace, gebruikers, instellingen), altijd volledig |
| Leerdata spamfilter | Redis: Bayes, fuzzy hashes, greylisting |

Een **volledige** backup bevat alle bestanden. Een **incrementele** backup bevat alleen wat sinds de vorige backup is veranderd, dus klein en snel. Een volledige backup met zijn incrementele backups heet een keten. De nachtelijke backup maakt een volledige backup als de laatste ouder is dan `full_every_days` (standaard 7) en anders een incrementele. De oudste ketens worden verwijderd als er meer zijn dan `keep_full` (standaard 4).

Backups staan in `/var/backups/mailfilter/<keten>/<stap>/` als gewone `tar`-archieven (zstd), een `pg_dump`-bestand en een Redis-dump, met een `manifest.json` met controlegetallen. Een backup-id ziet eruit als `20261111T023000Z.003`: keten plus stapnummer.

De instellingen staan in `/etc/mailfilter/backup.json` en zijn aan te passen in de webinterface of met `mailfilterctl backup config SLEUTEL=WAARDE`:

| Instelling | Standaard | Betekenis |
| --- | --- | --- |
| `enabled` | `true` | Nachtelijke backup aan of uit |
| `time` | `02:30` | Tijdstip van de nachtelijke backup (servertijd) |
| `full_every_days` | `7` | Na zoveel dagen een nieuwe volledige backup |
| `keep_full` | `4` | Aantal volledige backups (met hun incrementele) dat bewaard blijft |
| `location` | `/var/backups/mailfilter` | Map voor de backups |

## Externe kopieën (SCP, FTPS, FTP)

Onder **Systeem > Backups > Externe kopie** stel je een tweede server in die van elke backup een kopie krijgt. Na elke backup (ook de nachtelijke) wordt de nieuwe volledige of incrementele backup geüpload; **Nu kopiëren** haalt alles in wat eerder mislukte. Oude reeksen worden extern verwijderd na het aantal volledige backups dat je kiest. Een mislukte kopie laat de lokale backup niet mislukken: je ziet het op de Backups-pagina en het gaat als `remote.failed`-event naar buiten (zie hieronder).

* **SCP / SFTP** (aanbevolen): Mailfilter maakt een SSH-sleutelpaar in `/etc/mailfilter/backup-ssh/`. Zet de publieke sleutel uit de instellingen in `~/.ssh/authorized_keys` op de backupserver. De eerste **Opslaan en verbinding testen** slaat de vingerafdruk van de server op; een gewijzigde sleutel wordt geweigerd tot je op **Vingerafdruk vergeten** drukt.
* **FTPS**: FTP met expliciete TLS (TLS 1.2 of nieuwer, versleutelde dataverbindingen). Het certificaat wordt gecontroleerd, tenzij je dat uitzet voor een zelfondertekend certificaat.
* **FTP**: alleen binnen een vertrouwd netwerk, het wachtwoord gaat onversleuteld over de lijn.

Bestanden worden met AES-256 (GnuPG) versleuteld voordat ze de server verlaten; alleen `manifest.json` (datums, groottes, controlegetallen) blijft leesbaar, zodat de lijst met externe backups ook zonder wachtwoordzin werkt. **Bewaar de wachtwoordzin in je wachtwoordmanager**: je hebt hem nodig om op een nieuwe server terug te zetten. De instellingen staan in `/etc/mailfilter/backup-remote.json`, het FTP-wachtwoord en de wachtwoordzin in `backup-remote.secret.json` (alleen root).

Opbouw extern: `<map>/<reeks>/<NNN>/` met `*.gpg`-bestanden en `manifest.json`, dat als laatste wordt geüpload en een complete backup markeert.

Opdrachtregel: `mailfilterctl remote show|set|test|list|sync|forget-hostkey`, bijvoorbeeld `mailfilterctl remote set protocol=scp host=backup.example.org username=mf enabled=true`.

## Updates-pagina (Mailfilter en het besturingssysteem)

*Systeem › Updates* is de plek voor alle updates. Bovenaan staat wat er nu klaarstaat:

- **Mailfilter**: de draaiende versie en het kanaal, nieuwe wijzigingen op dat kanaal (*Controleren op updates*), *Nu bijwerken*, en een link om tussen productie en test te wisselen (zoals de Info-knop).
- **Besturingssysteem**: Debian-versie en kernel, hoeveel pakketupdates klaarstaan, hoeveel daarvan beveiligingsupdates zijn, welke alleen een volledige upgrade installeert (een nieuwe kernel), en of een herstart nodig is. *Controleren op updates* downloadt de nieuwste pakketlijsten (`apt-get update`); *Updates installeren* draait `apt-get upgrade`, *Volledige upgrade* draait `apt-get dist-upgrade`. *Pakketten tonen* laat elk pakket zien met oude en nieuwe versie.
- **Alles nu bijwerken** (rechtsboven): eerst Mailfilter, daarna de systeempakketten, in één run.

Daaronder staan de schema's (vier taken):

| Taak | Wat hij doet | Standaard |
| --- | --- | --- |
| Alles bijwerken | Applicatie-update, daarna de systeempakketten (`upgrade` of `dist-upgrade`, naar keuze), in één run met één statusmail. Mislukt de applicatie-update, dan worden de systeempakketten toch bijgewerkt en telt de run als mislukt. | Uit, zondag 04:00 |
| Applicatie-update | Installeert de nieuwste Mailfilter-versie van het huidige kanaal (productie of test), net als de Info-knop: eerst een backup, terugdraaien als het misgaat. Doet niets als er geen nieuwe versie is. | Uit, dagelijks 04:30 |
| Systeempakketten bijwerken | `apt-get update` + `apt-get upgrade`: alle updates van Debian-pakketten. Verwijdert nooit pakketten. | **Aan, elke nacht om 03:30** |
| Volledige systeemupgrade | `apt-get dist-upgrade`: mag ook pakketten toevoegen of verwijderen als een update dat nodig heeft (een nieuwe kernel). Blijft op de huidige Debian-versie. | Uit, zondag 04:00 |

Elke taak kan aan of uit, dagelijks, wekelijks of maandelijks op een vaste tijd draaien (servertijd), of met *Nu uitvoeren* gestart worden. De OS-taken kunnen opruimen (`autoremove`, `autoclean`) en de server herstarten als een update dat nodig heeft (`/run/reboot-required`), twee minuten na de run.

Er draait één taak of backup tegelijk; een taak die aan de beurt is terwijl een andere klus loopt, start direct daarna. Een gemiste run (server uit) start alsnog als de server terug is, tot 6 uur te laat. Elke run staat in de geschiedenis met het volledige logboek.

**Statusmail.** Na elke run (of alleen als het misgaat, of nooit: per taak) gaat er een mail uit via *E-mail verzenden*, in de taal van de meldingen, met het resultaat, de bijgewerkte pakketten en, als het misging, het einde van het logboek. De ontvangers stel je op de pagina in; leeg betekent de ontvangers van Meldingen. De meldingstimer verstuurt de mail binnen twee minuten, ook na een herstart die de taak zelf deed.

Onder de motorkap: `mailfilter-tasks.timer` draait elke minuut `mailfilterctl task tick`. Instellingen, status en geschiedenis staan in `/var/lib/mailfilterctl/tasks*.json`. Vanaf de shell: `mailfilterctl os status --packages`, `os refresh --wait`, `task list`, `task run full_update --wait`, `task run os_update --wait`, `task set os_update time=02:45`, `task history`. Elke run eindigt met een event `task.succeeded` of `task.failed` (zie hieronder).

## Events en hooks

Elke afgeronde taak geeft een event: `backup.succeeded|failed`, `remote.succeeded|failed`, `restore.succeeded|failed`, `update.succeeded|failed`. Ze worden bewaard in `/var/lib/mailfilterctl/events.jsonl` (`mailfilterctl events`, API `GET /api/system/events`) en als JSON op stdin (naam in `$MF_EVENT`) doorgegeven aan elk uitvoerbaar bestand in `/etc/mailfilter/hooks.d/` dat van root is en niet door anderen te wijzigen. Hooks krijgen 60 seconden en kunnen een taak niet laten mislukken. Hier haken meldingen op in.

## Terugzetten

Kies in de webinterface een backup en klik op **Terugzetten**, of draai `mailfilterctl restore ID`. Terugzetten:

1. controleert de controlegetallen van de backup en van elke backup waarop hij voortbouwt;
2. maakt eerst een volledige veiligheidsbackup van de huidige situatie ("before restore");
3. stopt Postfix, Rspamd en de webinterface;
4. zet de bestanden terug: de volledige backup en daarna elke incrementele tot en met de gekozen, zodat bestanden die op dat moment verwijderd waren ook weer weg zijn;
5. zet de database en de leerdata van het spamfilter terug;
6. draait de installer met de teruggezette instellingen en start alles weer.

Met `--only files,database,redis` zet je alleen bepaalde onderdelen terug. Dit werkt ook op een vers geïnstalleerde server: installeer Mailfilter, kopieer de backupmap naar `/var/backups/mailfilter` en zet hem terug, of stel de externe locatie in met dezelfde wachtwoordzin en kies **Externe backups tonen > Terugzetten** (`mailfilterctl restore ID --from-remote`).

## E-mail verzenden

Mailfilter verstuurt zijn eigen berichten (meldingen, quarantainerapporten, wachtwoord- en backupberichten). Dit stel je in onder **Systeem > E-mail verzenden**:

- **Via deze Mailfilter** (standaard): de eigen Postfix van de gateway op 127.0.0.1:25, zodat de berichten net als alle andere mail met DKIM ondertekend worden.
- **Via een andere SMTP-server**: server, poort, STARTTLS (587) of TLS (465), gebruikersnaam en wachtwoord. TLS 1.2 of nieuwer met certificaatcontrole; het wachtwoord wordt versleuteld in de database bewaard.

**Testbericht versturen** probeert de instellingen uit het formulier al voordat je opslaat, en legt in gewone woorden uit wat er misging (verkeerd wachtwoord, ongeldig certificaat, server onbereikbaar, enzovoort).
