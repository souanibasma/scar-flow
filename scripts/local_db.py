"""Private PostgreSQL cluster for SCAR FLOW in scar-flow/.pgdata (port 5433), independent of any other PostgreSQL.

usage: python scripts/local_db.py start|stop|status
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA, LOG, PORT = ROOT / ".pgdata", ROOT / ".pglog", "5433"


def env(key):
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()
    raise SystemExit(f"{key} missing from .env")


def bin_dir():
    if os.environ.get("PG_BIN"):
        return Path(os.environ["PG_BIN"])
    if shutil.which("initdb"):
        return Path(shutil.which("initdb")).parent
    base = Path(r"C:\Program Files\PostgreSQL")
    found = [p.parent for p in [*base.glob("bin/initdb.exe"), *base.glob("*/bin/initdb.exe")]]
    if not found:
        raise SystemExit("PostgreSQL programs not found. Install PostgreSQL, or use Docker: docker compose up -d --build")
    return sorted(found)[-1]


def run(exe, *a, check=True):
    # No pipes: a started server would inherit them and block the caller.
    return subprocess.run([str(bin_dir() / exe), *map(str, a)], check=check, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=None if check else subprocess.DEVNULL).returncode


def running():
    return DATA.exists() and run("pg_ctl", "-D", DATA, "status", check=False) == 0


cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
if cmd == "start":
    if not (DATA / "PG_VERSION").exists():
        with tempfile.TemporaryDirectory() as tmp:
            pw = Path(tmp) / "pw"
            pw.write_text(env("POSTGRES_PASSWORD"))
            run("initdb", "-D", DATA, "-U", "scarflow", "-E", "UTF8", "--locale=C", "-A", "scram-sha-256", "--pwfile", pw)
        with open(DATA / "postgresql.conf", "a") as f:
            f.write(f"\nport = {PORT}\nlisten_addresses = 'localhost'\n")
    if not running():
        run("pg_ctl", "-D", DATA, "-l", LOG, "-w", "start")
    os.environ["PGPASSWORD"] = env("POSTGRES_PASSWORD")
    run("createdb", "-h", "localhost", "-p", PORT, "-U", "scarflow", "scarflow", check=False)
    print(f"Database running on localhost:{PORT}")
elif cmd == "stop":
    if running():
        run("pg_ctl", "-D", DATA, "-m", "fast", "stop")
    print("Database stopped")
else:
    print("running" if running() else "stopped")
