"""Restore a first-install snapshot without overwriting an existing database."""
import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile


def main():
    directory = Path(os.environ["ACCOUNTING_DATA_DIR"])
    if not directory.is_absolute() or not directory.is_dir():
        raise SystemExit("Set ACCOUNTING_DATA_DIR to an existing absolute directory")
    target = directory / "accounting.sqlite3"
    if target.exists() or any(directory.glob("accounting.sqlite3-*")):
        raise SystemExit("Existing database or journal found. Restore to a new directory.")
    folder = Path(__file__).resolve().parent
    archive = folder / "accounting.sqlite3.gpg"
    expected = (folder / "SHA256SUMS").read_text().split()[0]
    if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        raise SystemExit("Archive checksum mismatch")
    with tempfile.TemporaryDirectory(dir=directory) as work:
        snapshot = Path(work) / "snapshot.sqlite3"
        with snapshot.open("xb") as output:
            subprocess.run(
                ["gpg", "--batch", "--pinentry-mode", "loopback", "--no-symkey-cache",
                 "--passphrase-file", os.environ["HISTORY_KEY_FILE"], "--decrypt", str(archive)],
                stdout=output, check=True,
            )
        snapshot.chmod(0o600)
        db = sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True)
        try:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise SystemExit("Database integrity check failed")
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise SystemExit("Foreign key violation")
            counts = {
                "auth_user": 3030, "django_session": 0, "teaching_classroom": 84,
                "teaching_task": 114912, "teaching_taskevent": 114912,
                "teaching_dynamicsubmission": 101239,
            }
            for table, expected_count in counts.items():
                if db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] != expected_count:
                    raise SystemExit(f"Unexpected row count in {table}")
            if db.execute("SELECT 1 FROM auth_user WHERE password <> '!' OR last_login IS NOT NULL").fetchone():
                raise SystemExit("Unexpected login data")
        finally:
            db.close()
        os.link(snapshot, target)
    print(f"Restored {target}. Set account passwords before login.")


if __name__ == "__main__":
    main()
