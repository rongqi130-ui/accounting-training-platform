"""Start only the migrated local instance. No service installation or SQLite fallback."""
import argparse
import importlib.util
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time

BASE = Path(__file__).resolve().parents[1]
STATE = BASE / ".local-state" / "mysql02"


def campus_environment(args, db):
    # Validate before launching the database.
    sys.path.insert(0, str(BASE))
    from platform_config.campus_runtime import parse_address, validate_threads
    host, port = parse_address(args.address)
    validate_threads(args.threads)
    if importlib.util.find_spec("waitress") is None:
        raise ValueError("Waitress missing. Install requirements-production.txt first.")
    if not args.kafka or args.check or args.upgrade_queue or getattr(args, "upgrade_indexes", False):
        raise ValueError("Campus mode requires Kafka and does not perform checks or schema upgrades.")
    secret_file = STATE / f"{db}-campus-secret"
    if not secret_file.exists():
        try:
            with secret_file.open("x", encoding="ascii") as output:
                output.write(secrets.token_urlsafe(64))
        except FileExistsError:
            pass
    secret = secret_file.read_text(encoding="ascii").strip()
    if not secret:
        raise ValueError("Campus secret file is empty. Restore it before startup.")
    return {
        "DJANGO_SETTINGS_MODULE": "platform_config.settings_campus_mysql",
        "ACCOUNTING_CAMPUS_ADDRESS": f"{host}:{port}",
        "ACCOUNTING_SECRET_KEY": secret,
        "ACCOUNTING_DEBUG": "0",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kafka", action="store_true", help="Enable draft queue and start its consumer")
    parser.add_argument("--demo", action="store_true", help="Use the separate teaching demo database")
    parser.add_argument("--check", action="store_true", help="Verify database access and migrations, then stop")
    parser.add_argument("--address", default="127.0.0.1:8000")
    parser.add_argument("--campus", action="store_true", help="Use campus HTTP settings and Waitress")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--upgrade-queue", action="store_true", help="Apply only the two DATA-05 table additions")
    parser.add_argument("--upgrade-indexes", action="store_true", help="Apply only the DATA-07 statistics indexes")
    args = parser.parse_args()
    server = shutil.which("mysqld")
    if not server or not (STATE / "data/mysql.ibd").is_file():
        raise SystemExit("Local MySQL 8 instance or migrated data directory missing.")
    db = "kuaiji_demo" if args.demo else "kuaiji_platform"
    env = dict(os.environ, DJANGO_SETTINGS_MODULE="platform_config.settings_mysql",
               ACCOUNTING_MYSQL_DATABASE=db, ACCOUNTING_MYSQL_USER="kuaiji_app",
               ACCOUNTING_MYSQL_PASSWORD=(STATE / "application-password").read_text().strip(),
               ACCOUNTING_MYSQL_HOST="127.0.0.1", ACCOUNTING_MYSQL_PORT="13326")
    if args.kafka:
        env.update(ACCOUNTING_DRAFT_KAFKA="1", ACCOUNTING_KAFKA_NAMESPACE=db)
    if args.campus:
        try:
            env.update(campus_environment(args, db))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    admin = str(Path(server).with_name("mysqladmin.exe"))
    admin_env = dict(os.environ, MYSQL_PWD=(STATE / "pw").read_text().strip())
    memory = f"--shared-memory-base-name=KUA02_{os.getpid()}"
    admin_cmd = [admin, "--no-defaults", "--protocol=MEMORY", memory,
                 "--user=root", "--connect-timeout=2"]
    cmd = [server, "--no-defaults", "--basedir=" + str(Path(server).parents[1]),
           "--datadir=" + str(STATE / "data"), "--mysqlx=OFF", "--skip-log-bin",
           "--shared-memory", memory,
           "--bind-address=127.0.0.1", "--port=13326", "--console"]
    worker = web = None
    process = subprocess.Popen(cmd, cwd=BASE, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    manage = [sys.executable, str(BASE / "manage.py")]
    try:
        for _ in range(120):
            if process.poll() is not None:
                raise SystemExit("MySQL failed to start. Check the port and data directory.")
            if subprocess.run([*admin_cmd, "ping"], env=admin_env, capture_output=True).returncode == 0:
                break
            time.sleep(0.25)
        else:
            raise SystemExit("MySQL startup timed out.")
        try:
            with socket.create_connection(("127.0.0.1", 13326), timeout=5):
                pass
        except OSError as exc:
            raise SystemExit(f"MySQL started, but TCP 127.0.0.1:13326 failed: {exc}. "
                             "Django and HTTP checks did not run. SQLite was not used.") from exc
        if args.upgrade_queue:
            upgrade = dict(env, ACCOUNTING_MYSQL_USER="root", ACCOUNTING_MYSQL_PASSWORD=admin_env["MYSQL_PWD"])
            subprocess.run(manage + ["shell", "-c", """
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
executor = MigrationExecutor(connection)
target = [("teaching", "0015_rejected_message")]
plan = executor.migration_plan(target)
allowed = {"0014_command_receipt", "0015_rejected_message"}
if any(backwards or migration.app_label != "teaching" or migration.name not in allowed
       for migration, backwards in plan):
    raise RuntimeError("Unexpected migration plan. Refusing to change the database.")
if plan:
    executor.migrate(target, plan=plan)
print("Queue schema ready.")
"""], env=upgrade, cwd=BASE, check=True)
        if args.upgrade_indexes:
            upgrade = dict(env, ACCOUNTING_MYSQL_USER="root", ACCOUNTING_MYSQL_PASSWORD=admin_env["MYSQL_PWD"])
            subprocess.run(manage + ["shell", "-c", """
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
executor = MigrationExecutor(connection)
target = [("teaching", "0016_statistics_indexes")]
plan = executor.migration_plan(target)
if any(backwards or migration.app_label != "teaching" or migration.name != "0016_statistics_indexes"
       for migration, backwards in plan):
    raise RuntimeError("Unexpected migration plan. Refusing to change the database.")
if plan:
    executor.migrate(target, plan=plan)
print("Statistics indexes ready.")
"""], env=upgrade, cwd=BASE, check=True)
        for check in (["check", "--database", "default"], ["migrate", "--check", "--noinput"]):
            subprocess.run(manage + check, env=env, cwd=BASE, check=True)
        if args.kafka:
            subprocess.run(manage + ["kafka_consumer", "--check"], env=env, cwd=BASE, check=True)
        if args.check:
            subprocess.run(manage + ["check_platform_mysql", "--http"], env=env, cwd=BASE, check=True)
            if args.kafka and env.get("ACCOUNTING_KAFKA_SERVERS", "127.0.0.1:9092") == "127.0.0.1:9092":
                subprocess.run([sys.executable, str(BASE / "tools/check_kafka_workflow.py")],
                               env=env, cwd=BASE, check=True)
        else:
            print("HTTP / MySQL:", db, args.address, flush=True)
            if args.kafka:
                worker = subprocess.Popen(manage + ["kafka_consumer"], env=env, cwd=BASE)
            web_cmd = ([sys.executable, "-m", "platform_config.serve_campus", "--threads", str(args.threads)]
                       if args.campus else manage + ["runserver", args.address, "--noreload"])
            web = subprocess.Popen(web_cmd, env=env, cwd=BASE)
            while web.poll() is None:
                if worker is not None and worker.poll() is not None:
                    raise SystemExit("Kafka consumer stopped. Stopping HTTP to avoid unprocessed saves.")
                time.sleep(0.5)
            if web.returncode:
                raise SystemExit(web.returncode)
    finally:
        for child in (web, worker):
            if child is not None and child.poll() is None:
                try:
                    child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    child.terminate()
                    child.wait(timeout=10)
        if process.poll() is None:
            subprocess.run([*admin_cmd, "shutdown"], env=admin_env, check=True, timeout=60)
            process.wait(timeout=60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
