"""Admin CLI.

    python -m stockmonitor.cli hash-password          # prompts, prints SM_PASSWORD_HASH=...
    python -m stockmonitor.cli backup  /path/file.db  # online consistent backup
    python -m stockmonitor.cli restore /path/file.db  # restore (stop the service first!)
    python -m stockmonitor.cli check                  # config sanity check
"""
from __future__ import annotations

import argparse
import getpass
import shutil
import sqlite3
import sys
from pathlib import Path

from .auth import hash_password
from .config import load_settings
from .db import Database


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="stockmonitor.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    hp = sub.add_parser("hash-password")
    hp.add_argument("--stdin", action="store_true", help="read password from stdin")
    b = sub.add_parser("backup")
    b.add_argument("dest")
    r = sub.add_parser("restore")
    r.add_argument("src")
    sub.add_parser("check")
    a = p.parse_args(argv)

    if a.cmd == "hash-password":
        if a.stdin:
            pw = sys.stdin.readline().rstrip("\n")
        else:
            pw = getpass.getpass("Password: ")
            if pw != getpass.getpass("Repeat: "):
                print("passwords differ", file=sys.stderr)
                return 1
        if len(pw) < 8:
            print("password must be at least 8 characters", file=sys.stderr)
            return 1
        print(f"SM_PASSWORD_HASH={hash_password(pw)}")
        return 0

    s = load_settings()
    if a.cmd == "backup":
        db = Database(s.db_path)
        db.backup(Path(a.dest))
        db.close()
        print(f"backup written to {a.dest}")
        return 0
    if a.cmd == "restore":
        src = Path(a.src)
        con = sqlite3.connect(str(src))
        ok = con.execute("PRAGMA integrity_check").fetchone()[0]
        con.close()
        if ok != "ok":
            print(f"integrity check failed: {ok}", file=sys.stderr)
            return 1
        for ext in ("-wal", "-shm"):
            Path(str(s.db_path) + ext).unlink(missing_ok=True)
        shutil.copy2(src, s.db_path)
        print(f"restored {src} -> {s.db_path}")
        return 0
    if a.cmd == "check":
        print(f"db:        {s.db_path}")
        print(f"bind:      {s.bind}:{s.port}")
        print(f"auth:      {'DISABLED' if s.auth_disabled else ('ok' if s.password_hash else 'NO PASSWORD SET')}")
        print(f"cookie:    secure={s.cookie_secure}")
        print(f"smtp:      {'configured' if s.smtp_configured else 'not configured'}")
        print(f"static:    {s.static_dir}")
        return 0 if (s.auth_disabled or s.password_hash) else 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
