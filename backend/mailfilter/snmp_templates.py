"""Downloads for System > SNMP: the MIB and ready templates for monitoring
tools, all made from the object list in snmp_oids (so they always match)."""

from __future__ import annotations

import io
import json
import uuid
import zipfile

from . import snmp_oids as T

REVISION = "202611280000Z"
NS = uuid.UUID("5d0f4c84-3a54-4f43-9a8e-6d1c2b7e9a25")
SECTIONS = (  # group -> (node name, number, description)
    ("info", "mfInfo", "1", "Version, statistics age, uptime and services."),
    ("queue", "mfQueue", "2", "Postfix mail queues."),
    ("mail", "mfMail", "3", "Number of messages handled, per time window."),
    ("system", "mfSystem", "4", "CPU, load, memory, disk I/O, network and database size."),
    ("disks", "mfDisks", "5", "Disk space per file system."),
    ("conformance", "mfConformance", "99", "Conformance information."),
)


def _q(s: str) -> str:
    return s.replace('"', "'")


def _syntax(kind: str) -> str:
    return {"string": "DisplayString (SIZE (0..255))", "gauge": "Gauge32", "integer": "Integer32 (1..2147483647)"}[kind]


def _units(o) -> str:
    return {"s": "seconds", "%": "0.01 percent", "Bps": "bytes per second", "B": "KiB" if o.scale == 1024 else "MiB"}.get(o.units, "")


def mib() -> str:
    out = [f"{T.MIB_NAME} DEFINITIONS ::= BEGIN", "",
           "IMPORTS",
           "    MODULE-IDENTITY, OBJECT-TYPE, Gauge32, Integer32 FROM SNMPv2-SMI",
           "    DisplayString FROM SNMPv2-TC",
           "    MODULE-COMPLIANCE, OBJECT-GROUP FROM SNMPv2-CONF",
           "    netSnmpPlaypen FROM NET-SNMP-MIB;", "",
           "mailfilterMIB MODULE-IDENTITY",
           f'    LAST-UPDATED "{REVISION}"',
           '    ORGANIZATION "Mailfilter"',
           '    CONTACT-INFO "https://github.com/rhisijmuiden/mailfilter"',
           '    DESCRIPTION',
           '        "Statistics of a Mailfilter mail gateway: mail queues, messages',
           '        handled (spam, viruses, delivered), CPU, load, memory, disks and',
           '        the database. Read-only. Values are refreshed once a minute;',
           '        mfStatsAge tells how old they are."',
           f'    REVISION "{REVISION}"',
           '    DESCRIPTION "First version."',
           "    ::= { netSnmpPlaypen 25 }", ""]
    for _, node, num, descr in SECTIONS:
        out.append(f"{node} OBJECT IDENTIFIER ::= {{ mailfilterMIB {num} }}  -- {descr}")
    for wi, (_, wname, wdescr) in enumerate(T.MAIL_WINDOWS, 1):
        out.append(f"mfMail{wname} OBJECT IDENTIFIER ::= {{ mfMail {wi} }}  -- messages in {wdescr}")
    out += ["mfGroups OBJECT IDENTIFIER ::= { mfConformance 1 }", "mfCompliances OBJECT IDENTIFIER ::= { mfConformance 2 }", ""]
    parents = {"1": "mfInfo", "2": "mfQueue", "4": "mfSystem"}
    for o in T.SCALARS:
        parts = o.oid.split(".")
        if parts[0] == "3":
            parent = f"mfMail{T.MAIL_WINDOWS[int(parts[1]) - 1][1]}"
        else:
            parent = parents[parts[0]]
        units = _units(o)
        out += [f"{o.name} OBJECT-TYPE", f"    SYNTAX {_syntax(o.kind)}"]
        if units:
            out.append(f'    UNITS "{units}"')
        out += ["    MAX-ACCESS read-only", "    STATUS current", f'    DESCRIPTION "{_q(o.descr)}"',
                f"    ::= {{ {parent} {parts[-1]} }}", ""]
    cols = T.DISK_COLUMNS
    out += ["mfDiskTable OBJECT-TYPE", "    SYNTAX SEQUENCE OF MfDiskEntry", "    MAX-ACCESS not-accessible",
            "    STATUS current", '    DESCRIPTION "Disk space per file system."', "    ::= { mfDisks 1 }", "",
            "mfDiskEntry OBJECT-TYPE", "    SYNTAX MfDiskEntry", "    MAX-ACCESS not-accessible", "    STATUS current",
            '    DESCRIPTION "One file system."', "    INDEX { mfDiskIndex }", "    ::= { mfDiskTable 1 }", "",
            "MfDiskEntry ::= SEQUENCE {",
            ",\n".join(f"    {name} {_syntax(kind).split(' (')[0]}" for _, name, kind, _, _, _ in cols), "}", ""]
    for col, name, kind, descr, _, units in cols:
        u = {"MiB": "MiB", "%": "0.01 percent"}.get(units, "")
        out += [f"{name} OBJECT-TYPE", f"    SYNTAX {_syntax(kind)}"]
        if u:
            out.append(f'    UNITS "{u}"')
        out += ["    MAX-ACCESS read-only", "    STATUS current", f'    DESCRIPTION "{descr}"',
                f"    ::= {{ mfDiskEntry {col} }}", ""]
    names = [o.name for o in T.SCALARS] + [c[1] for c in cols]
    out += ["mfObjectsGroup OBJECT-GROUP", "    OBJECTS {", ",\n".join(f"        {n}" for n in names), "    }",
            "    STATUS current", '    DESCRIPTION "All Mailfilter objects."', "    ::= { mfGroups 1 }", "",
            "mfCompliance MODULE-COMPLIANCE", "    STATUS current",
            '    DESCRIPTION "A Mailfilter answers all objects."', "    MODULE", "        MANDATORY-GROUPS { mfObjectsGroup }",
            "    ::= { mfCompliances 1 }", "", "END", ""]
    return "\n".join(out)


def num(o) -> str:
    return f"{T.BASE}.{o.oid}.0"


def _uuid(name: str) -> str:
    return uuid.uuid5(NS, name).hex


# --------------------------------------------------------------------------- Zabbix

ZABBIX_TEMPLATE = "Mailfilter by SNMP"


def _key(o) -> str:
    return "mailfilter." + o.name[2:].lower()


def _y(s) -> str:
    return json.dumps(s, ensure_ascii=False)  # JSON strings are valid YAML scalars


def zabbix() -> str:
    """Zabbix 7.0 template (YAML). Import under Data collection > Templates."""
    tpl = ZABBIX_TEMPLATE
    triggers = {
        "mfQueueDeferred": ("last(/{t}/{k})>{{$MF.QUEUE.DEFERRED.MAX}}", "Mailfilter: many messages waiting in the deferred queue", "WARNING"),
        "mfQueueStuck": ("min(/{t}/{k},15m)>{{$MF.QUEUE.STUCK.MAX}}", "Mailfilter: messages stuck for more than an hour", "WARNING"),
        "mfServicesDown": ("last(/{t}/{k})>0", "Mailfilter: a service is not running", "HIGH"),
        "mfStatsAge": ("last(/{t}/{k})>600", "Mailfilter: statistics are not updated (timer stopped?)", "AVERAGE"),
        "mfCpuUsage": ("min(/{t}/{k},15m)>{{$MF.CPU.MAX}}", "Mailfilter: CPU usage is high", "WARNING"),
        "mfMail1HourVirus": ("last(/{t}/{k})>{{$MF.VIRUS.HOUR.MAX}}", "Mailfilter: many viruses in the last hour", "INFO"),
    }
    lines = ["zabbix_export:", "  version: '7.0'", "  template_groups:", f"    - uuid: {_uuid('group')}",
             "      name: Templates/Applications", "  templates:", f"    - uuid: {_uuid(tpl)}",
             f"      template: {_y(tpl)}", f"      name: {_y(tpl)}",
             "      description: " + _y("Mailfilter mail gateway: queues, mail handled, spam, viruses, CPU, load, memory, "
                                       "disks and database (MAILFILTER-MIB). Link 'Linux by SNMP' as well for the "
                                       "standard host values."),
             "      vendor:", "        name: Mailfilter", "        version: '1.0'",
             "      groups:", "        - name: Templates/Applications", "      items:"]
    for o in T.SCALARS:
        float_ = o.scale != 1 and o.scale < 1
        lines += [f"        - uuid: {_uuid(o.name)}", f"          name: {_y(_zname(o))}", "          type: SNMP_AGENT",
                  f"          snmp_oid: {_y(num(o))}", f"          key: {_key(o)}"]
        if o.kind == "string":
            lines += ["          value_type: CHAR", "          trends: '0'", "          delay: 5m"]
        elif float_:
            lines.append("          value_type: FLOAT")
        units = {"s": "s", "%": "%", "Bps": "Bps", "B": "B"}.get(o.units, "")
        if units:
            lines.append(f"          units: {_y(units)}")
        lines.append(f"          description: {_y(o.descr)}")
        if o.scale != 1:
            lines += ["          preprocessing:", "            - type: MULTIPLIER", "              parameters:",
                      f"                - '{o.scale:g}'"]
        lines += ["          tags:", "            - tag: component", f"              value: {_y(_component(o))}"]
        if o.name in triggers:
            expr, name, prio = triggers[o.name]
            lines += ["          triggers:", f"            - uuid: {_uuid('trigger-' + o.name)}",
                      f"              expression: {_y(expr.format(t=tpl, k=_key(o)))}", f"              name: {_y(name)}",
                      f"              priority: {prio}"]
    lines += ["      discovery_rules:", f"        - uuid: {_uuid('disk-discovery')}", "          name: 'Disk discovery'",
              "          type: SNMP_AGENT", f"          snmp_oid: {_y(f'discovery[{{#MFMOUNT}},{T.BASE}.5.1.1.2]')}",
              "          key: mailfilter.disk.discovery", "          delay: 1h", "          item_prototypes:"]
    for col, name, _, descr, _, units in T.DISK_COLUMNS[2:]:
        label = {3: "size", 4: "used", 5: "used, in %"}[col]
        lines += [f"            - uuid: {_uuid('disk-' + name)}", f"              name: {_y('Disk {#MFMOUNT}: ' + label)}",
                  "              type: SNMP_AGENT", f"              snmp_oid: {_y(f'{T.BASE}.5.1.1.{col}.{{#SNMPINDEX}}')}",
                  f"              key: {_y(f'mailfilter.disk.{name[6:].lower()}[{{#MFMOUNT}}]')}"]
        if units == "%":
            lines += ["              value_type: FLOAT", "              units: '%'", "              preprocessing:",
                      "                - type: MULTIPLIER", "                  parameters:", "                    - '0.01'"]
            lines += ["              trigger_prototypes:", f"                - uuid: {_uuid('disk-trigger')}",
                      f"                  expression: {_y(f'last(/{tpl}/mailfilter.disk.percent[{{#MFMOUNT}}])>{{$MF.DISK.PUSED.MAX}}')}",
                      f"                  name: {_y('Mailfilter: disk {#MFMOUNT} is almost full')}",
                      "                  priority: WARNING"]
        else:
            lines += ["              units: B", "              preprocessing:", "                - type: MULTIPLIER",
                      "                  parameters:", "                    - '1048576'"]
        lines += [f"              description: {_y(descr)}", "              tags:", "                - tag: component",
                  "                  value: disk"]
    lines += ["      macros:"]
    for m, v, d in (("{$MF.QUEUE.DEFERRED.MAX}", "200", "Alert when more messages wait in the deferred queue"),
                    ("{$MF.QUEUE.STUCK.MAX}", "0", "Alert when more messages are stuck for over an hour"),
                    ("{$MF.CPU.MAX}", "90", "Alert when CPU usage stays above this percentage for 15 minutes"),
                    ("{$MF.DISK.PUSED.MAX}", "90", "Alert when a disk is fuller than this percentage"),
                    ("{$MF.VIRUS.HOUR.MAX}", "50", "Note when more viruses arrive in an hour")):
        lines += [f"        - macro: {_y(m)}", f"          value: {_y(v)}", f"          description: {_y(d)}"]
    lines += ["      dashboards:", f"        - uuid: {_uuid('dashboard')}", "          name: Mailfilter", "          pages:",
              "            - widgets:"]
    graphs = (("Mail queues", ["mfQueueActive", "mfQueueDeferred", "mfQueueHold"]),
              ("Mail in the last 5 minutes", ["mfMail5MinDelivered", "mfMail5MinSpam", "mfMail5MinVirus", "mfMail5MinRefused"]),
              ("CPU and load", ["mfCpuUsage", "mfLoad1"]),
              ("Memory", ["mfMemUsed", "mfMemCache", "mfSwapUsed"]))
    for i, (title, objs) in enumerate(graphs):
        x, y = (i % 2) * 36, (i // 2) * 5
        lines += ["                - type: svggraph", f"                  name: {_y(title)}", f"                  x: '{x}'",
                  f"                  'y': '{y}'", "                  width: '36'", "                  height: '5'",
                  "                  fields:"]
        for j, n in enumerate(objs):
            lines += ["                    - type: STRING", f"                      name: ds.{j}.hosts.0", "                      value: '*'",
                      "                    - type: STRING", f"                      name: ds.{j}.items.0",
                      f"                      value: {_y(_zname(next(o for o in T.SCALARS if o.name == n)))}"]
    return "\n".join(lines) + "\n"


def _component(o) -> str:
    return {"info": "application", "queue": "queue", "system": "system"}.get(o.group, "mail")


def _zname(o) -> str:
    special = {"mfQueueStuck": "Queue: stuck for more than an hour", "mfStatsAge": "Statistics age"}
    if o.name in special:
        return special[o.name]
    if o.group.startswith("mail"):
        w = {"mail5Min": "5 min", "mail1Hour": "1 hour", "mail24Hours": "24 hours"}[o.group]
        return f"Mail ({w}): {o.name.split(o.group[4:])[-1].lower()}"
    words = o.name[2:]
    out = "".join(" " + c.lower() if c.isupper() else c for c in words).strip()
    return out[0].upper() + out[1:]


# --------------------------------------------------------------------------- LibreNMS

def librenms_zip() -> bytes:
    """OS definition and sensors for LibreNMS (detected by sysObjectID)."""
    detection = "\n".join([
        "os: mailfilter", "text: 'Mailfilter'", "type: server", "icon: linux", "group: unix", "mib_dir: mailfilter",
        "over:", "    - { graph: device_processor, text: 'Processor Usage' }",
        "    - { graph: device_mempool, text: 'Memory Usage' }", "    - { graph: device_storage, text: 'Storage Usage' }",
        "discovery:", "    - sysObjectID:", f"        - .{T.BASE}", ""])
    sensors = ["mib: MAILFILTER-MIB", "modules:", "    os:", "        version: MAILFILTER-MIB::mfVersion.0",
               "        hostname: MAILFILTER-MIB::mfHostname.0", "    sensors:", "        count:", "            data:"]
    picks = [o for o in T.SCALARS if o.group in ("queue",) or o.name in ("mfServicesDown", "mfStatsAge")
             or (o.group == "mail1Hour" and o.name.split("1Hour")[1] in ("Total", "Delivered", "Spam", "Virus", "Refused", "Failed"))]
    limits = {"mfQueueDeferred": 200, "mfServicesDown": 0, "mfQueueStuck": 0, "mfStatsAge": 600}
    for o in picks:
        sensors += [f"                - oid: {o.name}", f"                  num_oid: '.{T.BASE}.{o.oid}.{{{{ $index }}}}'",
                    f"                  index: {o.name}.0", f"                  descr: '{_zname(o)}'",
                    f"                  group: '{_component(o).capitalize()}'"]
        if o.name in limits:
            sensors.append(f"                  high_limit: {limits[o.name]}")
    sensors += ["        percent:", "            data:",
                "                - oid: mfDiskTable", "                  value: mfDiskPercent",
                f"                  num_oid: '.{T.BASE}.5.1.1.5.{{{{ $index }}}}'", "                  divisor: 100",
                "                  descr: 'Disk {{ $mfDiskMount }}'", "                  index: 'mfDiskPercent.{{ $index }}'",
                "                  group: Disks", "                  high_limit: 90", ""]
    readme = "\n".join([
        "# Mailfilter for LibreNMS", "",
        "Mailfilter answers with its own sysObjectID, so LibreNMS can show it as its own device type",
        "with queue, mail, spam and virus sensors next to the usual CPU, memory and storage graphs.", "",
        "Copy the files into your LibreNMS installation (usually /opt/librenms):", "",
        "    os_detection/mailfilter.yaml  ->  resources/definitions/os_detection/mailfilter.yaml",
        "    os_discovery/mailfilter.yaml  ->  resources/definitions/os_discovery/mailfilter.yaml",
        "    mibs/mailfilter/MAILFILTER-MIB ->  mibs/mailfilter/MAILFILTER-MIB", "",
        "(Older LibreNMS versions use includes/definitions/ and includes/definitions/discovery/.)", "",
        "Then run as the librenms user:", "",
        "    lnms dev:check            # optional", "    ./discovery.php -h <mailfilter host> -d", "",
        "Add the device with the community or SNMPv3 user you made under System > SNMP in Mailfilter.",
        "LibreNMS overwrites files it ships on an update; these are new files, so they stay.", ""])
    return _zip({"os_detection/mailfilter.yaml": detection, "os_discovery/mailfilter.yaml": "\n".join(sensors),
                 "mibs/mailfilter/MAILFILTER-MIB": mib(), "README.md": readme})


# --------------------------------------------------------------------------- PRTG

def prtg_zip() -> bytes:
    rows = ["name;oid;type;unit;divide by;description"]
    for o in T.SCALARS:
        div = {0.01: "100"}.get(o.scale, "1")
        rows.append(f"{o.name};{num(o)};{o.kind};{_units(o)};{div};{o.descr}")
    groups = (("Mailfilter queues", ["mfQueueActive", "mfQueueDeferred", "mfQueueHold", "mfQueueIncoming", "mfQueueStuck"]),
              ("Mailfilter mail (5 minutes)", [f"mfMail5Min{k[1]}" for k in T.MAIL_KEYS][:9]),
              ("Mailfilter mail (1 hour)", [f"mfMail1Hour{k[1]}" for k in T.MAIL_KEYS][:9]),
              ("Mailfilter system", ["mfCpuUsage", "mfLoad1", "mfMemUsed", "mfDiskBusy", "mfServicesDown", "mfStatsAge"]))
    by_name = {o.name: o for o in T.SCALARS}
    sensors = []
    for title, names in groups:
        sensors += [f"## {title}", "", "| Channel | OID | Divide by |", "|---|---|---|"]
        for n in names[:10]:
            o = by_name[n]
            sensors.append(f"| {_zname(o)} | {num(o)} | {'100' if o.scale == 0.01 else '1'} |")
        sensors.append("")
    readme = "\n".join([
        "# Mailfilter for PRTG", "",
        "Two ways to monitor Mailfilter in PRTG:", "",
        "## 1. SNMP Library sensor (all values, with names)", "",
        "1. Open the Paessler MIB Importer (free, from paessler.com) and load MAILFILTER-MIB.txt.",
        "   It also asks for NET-SNMP-MIB, which comes with the importer.",
        "2. Save it as an .oidlib file into the PRTG folder 'snmplibs' on the PRTG core server.",
        "3. Add an 'SNMP Library' sensor to the Mailfilter device and pick MAILFILTER-MIB.", "",
        "## 2. SNMP Custom Advanced sensors (no import needed)", "",
        "Each sensor holds up to 10 channels. Suggested sensors and their OIDs are below.",
        "Values marked 'divide by 100' are hundredths (CPU 1234 = 12.34 %); set that in the channel settings.", "",
        *sensors,
        "oids.csv has every OID with its unit. Also add PRTG's standard 'SNMP CPU Load', 'SNMP Memory' and",
        "'SNMP Disk Free' sensors; Mailfilter answers the standard HOST-RESOURCES-MIB for those.", ""])
    return _zip({"MAILFILTER-MIB.txt": mib(), "oids.csv": "\n".join(rows) + "\n", "README.md": readme})


# --------------------------------------------------------------------------- Prometheus

def prometheus() -> str:
    """generator.yml for the Prometheus snmp_exporter generator."""
    lines = ["# Prometheus snmp_exporter: input for its generator (github.com/prometheus/snmp_exporter, folder generator).",
             "# Put MAILFILTER-MIB in the generator's mibs folder, run `./generator generate`, and use the",
             "# resulting snmp.yml with module 'mailfilter' and auth 'mailfilter_v3' (or 'mailfilter_v2c').",
             "auths:", "  mailfilter_v2c:", "    version: 2", "    community: CHANGE-ME", "  mailfilter_v3:", "    version: 3",
             "    username: CHANGE-ME", "    security_level: authPriv", "    password: CHANGE-ME", "    auth_protocol: SHA256",
             "    priv_protocol: AES", "    priv_password: CHANGE-ME", "modules:", "  mailfilter:", "    walk:",
             f"      - {T.BASE}", "      - 1.3.6.1.2.1.25.3.3.1.2  # hrProcessorLoad", "      - 1.3.6.1.4.1.2021.10.1.3  # laLoad",
             "    lookups:", "      - source_indexes: [mfDiskIndex]", "        lookup: mfDiskMount", "    overrides:",
             "      mfDiskMount:", "        ignore: true", "      mfVersion:", "        type: DisplayString",
             "      mfHostname:", "        type: DisplayString", "      mfServicesDownList:", "        type: DisplayString", ""]
    return "\n".join(lines)


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


FILES = {
    "mib": ("MAILFILTER-MIB.txt", "text/plain; charset=utf-8", lambda: mib().encode()),
    "zabbix": ("mailfilter-zabbix-template.yaml", "application/yaml", lambda: zabbix().encode()),
    "librenms": ("mailfilter-librenms.zip", "application/zip", librenms_zip),
    "prtg": ("mailfilter-prtg.zip", "application/zip", prtg_zip),
    "prometheus": ("mailfilter-snmp-exporter-generator.yml", "application/yaml", lambda: prometheus().encode()),
}
