"""mailfilter-admin: command line tasks for the installer and for emergencies.

  mailfilter-admin migrate                     bring the database schema up to date
  mailfilter-admin create-admin LOGIN          create an admin (prints a generated password)
  mailfilter-admin set-password LOGIN          set a new generated password (or --password-stdin)
  mailfilter-admin reset-2fa LOGIN             turn off two-factor login (lost phone and codes)
  mailfilter-admin list-users [--admins]       logins, roles and last login
  mailfilter-admin has-users                   exit 0 when at least one user exists
  mailfilter-admin abuse-scan                  pause senders that suddenly send spam (run by a timer)
  mailfilter-admin notify-check                send alerts by e-mail, Telegram and webhook, and task status mails (timer)
  mailfilter-admin system-sample               store CPU, memory, disk and mail numbers for Statistics and SNMP (timer)
  mailfilter-admin write-lists                 rewrite the allow/block list maps for Rspamd
  mailfilter-admin quarantine-report [--now]   send the daily quarantine reports when due
  mailfilter-admin monthly-report [--now]      measure usage, store last month's numbers, send the monthly reports when due
  mailfilter-admin cluster-sync                exchange configuration with the other cluster nodes (timer)
  mailfilter-admin cluster-leave               take this server out of its cluster (keeps its configuration)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import func, select


def _alembic_config():
    from alembic.config import Config

    return Config(str(Path(__file__).with_name("alembic.ini")))


def migrate() -> None:
    from alembic import command

    command.upgrade(_alembic_config(), "head")


def _archive(db, args) -> int:
    from datetime import datetime, timezone

    from .archive import maintain
    from .archive.verify import verify
    from .settings_store import set_setting

    rc = 0
    if args.cmd == "archive-maintain":
        res = maintain.run(db)
        print(f"envelopes: {res.envelopes}, sealed: {len(res.sealed)}, purged: {sum(res.purged.values())}")
        for s in res.sealed:
            print(f"  sealed {s}")
        for d, n in res.purged.items():
            print(f"  removed {n} messages of {d} (retention passed)")
        if res.errors:
            for e in res.errors:
                print(f"  {e}", file=sys.stderr)
            # Locking needs the root helper and a file system with chattr; that alone is not an alert.
            serious = [e for e in res.errors if not e.startswith("lock:")]
            if serious:
                maintain.alert_failed(db, serious)
                rc = 1
        files = args.full_check or datetime.now(timezone.utc).weekday() == 6
    else:
        files = not args.no_files
    rep = verify(db, files=files)
    set_setting(db, "archive.verify", {**rep.as_dict(), "running": False, "files_checked": files})
    db.commit()
    print(f"check: {'ok' if rep.ok else 'PROBLEMS'} ({rep.messages} messages, {rep.files} files, {rep.seals} seals)")
    for p in rep.problems:
        print(f"  {p['domain']} #{p['seq']}: {p['code']} {p['detail']}", file=sys.stderr)
    if not rep.ok:
        maintain.alert_problems(db, rep.problems)
        rc = 1
    return rc


def main(argv: list[str] | None = None) -> int:
    from .cluster import tracking
    from .db import session
    from .models import User
    from .security import MIN_PASSWORD_LENGTH, generate_password, hash_password

    tracking.install()  # changes made here (e.g. set-password) reach the other nodes
    p = argparse.ArgumentParser(prog="mailfilter-admin")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    c = sub.add_parser("create-admin")
    c.add_argument("email")
    c.add_argument("--name", default="Admin")
    c.add_argument("--language", choices=["en", "nl"], default="en")
    c.add_argument("--contact-email", default="", help="where password reset links go (login without @)")
    c.add_argument("--password-stdin", action="store_true", help="read the password from stdin instead of generating one")
    c.add_argument("--first-password", action="store_true",
                   help="a one-time password for the setup wizard: its first step asks for a new one")
    s = sub.add_parser("set-password")
    s.add_argument("email")
    s.add_argument("--password-stdin", action="store_true", help="read the password from stdin instead of generating one")
    r = sub.add_parser("reset-2fa")
    r.add_argument("email")
    sub.add_parser("has-users")
    lu = sub.add_parser("list-users")
    lu.add_argument("--admins", action="store_true", help="only admins")
    sub.add_parser("abuse-scan")
    sub.add_parser("notify-check")
    sub.add_parser("system-sample", help="store one sample of the system statistics (run every minute)")
    sub.add_parser("write-lists")
    sub.add_parser("gateway-apply", help="write the gateway configuration again from the database")
    qr = sub.add_parser("quarantine-report")
    qr.add_argument("--now", action="store_true", help="send now, even when not due")
    mr = sub.add_parser("monthly-report")
    mr.add_argument("--now", action="store_true", help="send last month's reports now, even when not due")
    sub.add_parser("dkim-rotate", help="start due DKIM key rotations and move running ones forward")
    sub.add_parser("cluster-sync")
    am = sub.add_parser("archive-maintain", help="mail archive: recipients, day seals, locking, retention clean-up")
    am.add_argument("--full-check", action="store_true", help="also read every archived file (done on Sundays anyway)")
    av = sub.add_parser("archive-verify", help="check the mail archive's hash chain, seals and files")
    av.add_argument("--no-files", action="store_true", help="skip reading the files (much faster)")
    sub.add_parser("cluster-leave")
    args = p.parse_args(argv)

    if args.cmd == "migrate":
        migrate()
        return 0
    from . import modules

    with session() as db:
        if args.cmd == "abuse-scan":
            from .abuse import scan

            for h in scan(db):
                print(f"paused {h.kind} {h.value}: {h.reason}")
            return 0
        if args.cmd == "system-sample":
            from .sysstats import sample

            snap = sample(db)
            db.commit()
            s = snap.system
            print(f"cpu {s['cpu']}% load {s['load1']} mem {s['mem_used'] // 2**20} MiB queue {snap.queue}")
            return 0
        if args.cmd == "notify-check":
            from .notify import run_checks

            for a in run_checks(db):
                print(f"{a.event} {a.key}")
            db.commit()
            # Status mails of scheduled tasks (System > Scheduled tasks) ride along on this timer.
            from .tasks_report import send_reports

            try:
                for job in send_reports(db):
                    print(f"task-report {job}")
                db.commit()
            except Exception:  # noqa: BLE001 - alerts above are already sent; log and go on
                import logging

                logging.getLogger("mailfilter.tasks").exception("task status mails failed")
                db.rollback()
            return 0
        if args.cmd == "dkim-rotate":
            from .dkim_rotation import run as rotate

            res = rotate(db)
            switched = db.info.pop("dkim_switched", False)
            db.info.pop("cluster_push", None)
            db.commit()
            if switched:
                from .cluster.peer import push_all

                push_all()
            if not res.ran:
                print(f"not run: {res.reason}")
                return 0 if res.reason.startswith("not_leader") else 1
            for e in res.events:
                print(e)
            for e in res.errors:
                print(e, file=sys.stderr)
            return 1 if res.errors else 0
        if args.cmd in ("cluster-sync", "cluster-leave"):
            from .cluster import peer, state

            if not state.enabled(db):
                if args.cmd == "cluster-leave":
                    print("This server is not in a cluster", file=sys.stderr)
                return 0
            if args.cmd == "cluster-leave":
                peer.leave(db)
                print("Left the cluster; this server keeps its configuration")
                return 0
            # A peer that is down is shown on the Cluster page; it is not a failure of this timer.
            for name, result in peer.sync_all(db).items():
                print(f"{name}: {result}")
            from .cluster import failover

            if state.enabled(db):  # backup mode: take over or hand back the failover name
                result = failover.check(db)
                if result not in ("off", "not_standby", "ok"):
                    print(f"failover: {result}")
            return 0
        if args.cmd in ("archive-maintain", "archive-verify"):
            return _archive(db, args)
        if args.cmd == "has-users":
            return 0 if db.execute(select(func.count(User.id))).scalar_one() else 1
        if args.cmd == "gateway-apply":
            from fastapi import HTTPException

            from .gateway import apply_changes, ensure_imported

            ensure_imported(db)
            try:
                result = apply_changes(db)
            except HTTPException as e:
                print(f"gateway apply failed: {e.detail}", file=sys.stderr)
                return 1
            db.commit()
            print(f"changed: {', '.join(result.get('changed') or []) or 'nothing'}")
            return 0
        if args.cmd == "write-lists":
            from .lists import write_maps

            counts = write_maps(db)
            print(f"allow: {counts['allow']}, block: {counts['block']}")
            return 0
        if args.cmd == "quarantine-report":
            from .digest import run

            if not modules.enabled(db, "quarantine_report"):
                print("not sent: module_off")
                return 0

            res = run(db, force=args.now)
            if not res.ran:
                print(f"not sent: {res.reason}")
                return 0 if res.reason in ("disabled", "not_due") else 1
            print(f"sent {res.sent}, skipped {res.skipped} (nothing new), failed {len(res.failed)}")
            for f in res.failed:
                print(f"  {f}", file=sys.stderr)
            return 1 if res.failed else 0
        if args.cmd == "monthly-report":
            from .monthly import run as monthly_run
            from .usage import run as usage_run

            if modules.enabled(db, "usage"):
                try:
                    for m in usage_run(db):
                        print(f"stored the usage of {m}")
                except Exception as e:  # noqa: BLE001 - the monthly report must still go out
                    db.rollback()
                    print(f"usage measurement failed: {e}", file=sys.stderr)
            if not modules.enabled(db, "monthly_report"):
                print("not sent: module_off")
                return 0
            res = monthly_run(db, force=args.now)
            for m in res.stored:
                print(f"stored the numbers of {m}")
            if not res.ran:
                print(f"not sent: {res.reason}")
                return 0
            print(f"report {res.month}: sent {res.sent}, skipped {res.skipped} (switched off or no domains), failed {len(res.failed)}")
            for f in res.failed:
                print(f"  {f}", file=sys.stderr)
            return 1 if res.failed else 0
        if args.cmd == "list-users":
            q = select(User).order_by(User.role, User.email)
            if args.admins:
                q = q.where(User.role == "admin")
            for u in db.execute(q).scalars():
                last = u.last_login_at.strftime("%Y-%m-%d %H:%M") if u.last_login_at else "never"
                state = "" if u.is_active else "  (disabled)"
                print(f"{u.email:<40} {u.role:<9} last login {last}{state}")
            return 0
        email = args.email.strip().lower()
        user = db.execute(select(User).where(func.lower(User.email) == email)).scalar_one_or_none()
        if args.cmd == "reset-2fa":
            if not user:
                print(f"No user {email}", file=sys.stderr)
                return 1
            from . import twofactor
            from .audit import audit
            from .models import AuthSession

            twofactor.disable(user)
            db.query(AuthSession).filter(AuthSession.user_id == user.id).delete()
            audit(db, None, None, "2fa_reset", user.email, via="cli")
            db.commit()
            print(f"Two-factor login turned off for {email}")
            return 0
        if args.password_stdin:
            # Used by the Proxmox template's first-boot setup, where the admin chose the password.
            password = sys.stdin.readline().rstrip("\r\n")
            if len(password) < MIN_PASSWORD_LENGTH:
                print(f"The password needs at least {MIN_PASSWORD_LENGTH} characters", file=sys.stderr)
                return 1
        else:
            password = generate_password()
        if args.cmd == "create-admin":
            if user:
                print(f"User {email} already exists", file=sys.stderr)
                return 1
            contact = args.contact_email.strip().lower()
            contact = contact if "@" in contact and not contact.endswith(".localdomain") else None
            pw_hash = hash_password(password)
            db.add(User(email=email, name=args.name, role="admin", language=args.language, contact_email=contact,
                        password_hash=pw_hash))
            if getattr(args, "first_password", False):
                from .settings_store import set_setting

                set_setting(db, "setup.first_password_hash", pw_hash)
        else:
            if not user:
                print(f"No user {email}", file=sys.stderr)
                return 1
            user.password_hash = hash_password(password)
            from .audit import audit
            from .models import AuthSession

            # Every session of this user ends: whoever had the old password is logged out.
            db.query(AuthSession).filter(AuthSession.user_id == user.id).delete()
            audit(db, None, None, "password_changed", user.email, via="cli")
        db.commit()
        if not args.password_stdin:
            print(password)
    return 0


if __name__ == "__main__":
    sys.exit(main())
