# Systeemstatus en SNMP-monitoring

[English](../monitoring.md)

## Systeemstatus

**Overzicht › Systeemstatus** (beheerders) laat zien hoe de server ervoor staat:

- **Nu**, om de paar seconden ververst: CPU (en de tijd die op schijven wordt gewacht), belasting ten opzichte van het aantal cores, geheugen en swap, uptime, de mailwachtrij (actief, uitgesteld, vastgehouden, en berichten die langer dan een uur wachten), schijf-I/O, databasegrootte en de diensten.
- **Schijfruimte** per bestandssysteem en de **grootste databasetabellen**.
- **Verloop** (1 uur tot 30 dagen): CPU, belasting, geheugen, schijf-I/O, schijf bezig, netwerk, schijfruimte en databasegrootte.

Een timer (`mailfilter-sysstats.timer`) meet eens per minuut en bewaart de waarden 35 dagen. Stopt hij, dan meldt de pagina dat.

## SNMP

**Systeem › SNMP** laat monitoringsoftware Mailfilter uitlezen. Het staat uit tot je het aanzet.

- **SNMPv2c-communities** en **SNMPv3-gebruikers** (SHA-224 tot SHA-512, AES-128 tot AES-256; met of zonder versleuteling). **SNMPv1 krijgt nooit antwoord**, en MD5 en DES worden niet aangeboden.
- **Toegestane bronnen**: de monitoringservers die een community mogen gebruiken (ook per community). De poort komt automatisch in de firewall (Beveiliging › Firewall), waar je kiest wie erbij mag.
- **Luisteradressen** en **poort** (UDP, standaard 161), locatie en contactpersoon.
- Optioneel de standaard systeemwaarden (HOST-RESOURCES, UCD-SNMP, IF-MIB) voor CPU, geheugen, opslag, interfaces en schijf-I/O.
- Geheimen worden versleuteld bewaard en niet meer getoond, behalve als je op het oogje drukt (dat komt in het auditlog).

### Wat er uit te lezen is

Alle waarden staan in **MAILFILTER-MIB**, onder `1.3.6.1.4.1.8072.9999.9999.25` (de tak van Net-SNMP voor lokale uitbreidingen), elke minuut ververst:

| Tak | Waarden |
|---|---|
| `.1` info | versie, hostnaam, leeftijd van de waarden, uptime, diensten totaal / niet actief (en welke) |
| `.2` wachtrij | actief, uitgesteld, vastgehouden (quarantaine), inkomend, totaal, langer dan een uur blijven hangen |
| `.3` mail | per 5 minuten, 1 uur en 24 uur: totaal, in, uit, afgeleverd, spam, virus, geweigerd, mislukt, vertraagd |
| `.4` systeem | CPU en I/O-wachttijd (honderdste procenten), belasting ×100, cores, geheugen en swap (KiB), schijf lezen/schrijven en netwerk (bytes/s), IOPS, schijf bezig, databasegrootte (MiB) |
| `.5` schijven | tabel per bestandssysteem: koppelpunt, grootte, gebruikt, percentage |

Proberen: `snmpwalk -v3 -l authPriv -u monitor -a SHA-256 -A … -x AES -X … mailfilter.example.nl 1.3.6.1.4.1.8072.9999.9999.25`

### Sjablonen

De pagina heeft downloads die altijd bij de geïnstalleerde versie passen:

- **MIB-bestand** (`MAILFILTER-MIB.txt`).
- **Zabbix** 7.0+: sjabloon met alle items, schijfdetectie, triggers (uitgestelde wachtrij, hangende mail, dienst gestopt, statistiek gestopt, CPU, schijf vol, virussen) met macro's voor de grenzen, en een dashboard. Importeren onder *Data collection › Templates*; koppel ook *Linux by SNMP* voor de standaardwaarden.
- **LibreNMS**: een apparaattype (herkend aan sysObjectID) met sensoren voor wachtrijen, mail, spam, virussen en schijven. ZIP met een README.
- **PRTG**: MIB voor de Paessler MIB Importer (SNMP Library-sensor), alle OID's als CSV en voorgestelde *SNMP Custom Advanced*-sensoren. ZIP met een README.
- **Prometheus**: `generator.yml` voor de generator van snmp_exporter.
