"""Hold Kafka's stdin open and shut it down in order when a stop file appears."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def main():
    conf = Path(sys.argv[1])
    stop = Path(sys.argv[2])
    pidfile = Path(sys.argv[3])
    java = Path.home() / ".jdks" / "openjdk-17.0.2" / "bin" / "java.exe"
    libs = BASE / ".local-state" / "kafka" / "kafka_2.13-4.1.2" / "libs" / "*"
    log = (BASE / ".local-state" / "a4" / "kafka.log").open("ab")
    proc = subprocess.Popen([
        str(java), "-Xms256m", "-Xmx768m",
        "-Dlog4j2.configurationFile=" + str(BASE / "tools" / "kafka-supervised-log4j2.properties"),
        "-cp", str(libs), str(BASE / "tools" / "ManagedKafka.java"), str(conf),
    ], stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    pidfile.write_text(json.dumps({"kafka": proc.pid, "keeper": os.getpid()}), encoding="utf-8")
    while proc.poll() is None:
        if stop.exists():
            try:
                proc.stdin.write(b"\n")
                proc.stdin.flush()
            except OSError:
                pass
            try:
                proc.wait(90)
            except subprocess.TimeoutExpired:
                proc.kill()
            break
        time.sleep(0.5)
    stop.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
