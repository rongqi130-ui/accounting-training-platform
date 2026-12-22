"""A4-03 functional checks: cross-process sessions, CSRF, permissions, isolation."""
import http.cookiejar
import json
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

BASE = "http://127.0.0.1:18080"
LOG = Path(r"E:\software\kuaiji\v030-delivery\.local-state\a4\nginx\logs\access.log")
OUT = Path(r"E:\software\kuaiji\DATA-evidence\DATA-07\A4")

PASSWORDS = {
    "demo_teacher": "A3Demo!Passw0rd42",
    "demo_student01": "A3Demo!Passw0rd42",
    "a3_admin": "A3Admin!Passw0rd42",
}
ROLE = {"demo_teacher": "teacher", "demo_student01": "student", "a3_admin": "admin"}


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), urllib.request.ProxyHandler({}))
        self.csrf = ""

    def get(self, path):
        try:
            with self.opener.open(BASE + path, timeout=20) as response:
                body = response.read().decode("utf-8", "replace")
                if not self.csrf:
                    match = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', body)
                    if match:
                        self.csrf = match.group(1)
                return response.status, body
        except urllib.error.HTTPError as exc:
            return exc.code, ""

    def post(self, path, data):
        body = urllib.parse.urlencode(data).encode()
        request = urllib.request.Request(BASE + path, data=body, headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": BASE + path,
        })
        try:
            with self.opener.open(request, timeout=20) as response:
                return response.status, response.geturl()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.geturl()

    def login(self, user, password):
        self.get("/login/")
        return self.post("/login/", {"username": user, "password": password,
                                     "role": ROLE[user],
                                     "csrfmiddlewaretoken": self.csrf})


def main():
    report = {}
    # 1. Login through nginx; repeat authenticated requests to hit both backends.
    clients = {}
    for user in PASSWORDS:
        client = Client()
        status, url = client.login(user, PASSWORDS[user])
        clients[user] = client
        report.setdefault("login", {})[user] = {"status": status, "landing": url}
    # 2. Session reuse across processes: 40 requests, collect upstream addresses from access log delta.
    before = LOG.read_text(encoding="utf-8", errors="replace").count("\n") if LOG.is_file() else 0
    for _ in range(40):
        clients["demo_student01"].get("/")
    after_text = LOG.read_text(encoding="utf-8", errors="replace").splitlines()[before:]
    ups = Counter()
    for line in after_text:
        match = re.search(r"up=([\d.]+:\d+)", line)
        if match:
            ups[match.group(1)] += 1
    report["upstream_distribution"] = dict(ups)
    report["session_requests"] = len(after_text)

    # 3. Permission isolation: student must not read admin statistics.
    status, _ = clients["demo_student01"].get("/management/statistics/")
    report["student_to_admin"] = status

    # 4. CSRF enforcement: POST login without token must fail (403).
    anon = Client()
    anon.get("/login/")
    try:
        status, url = anon.post("/login/", {"username": "demo_student01", "password": PASSWORDS["demo_student01"]})
    except urllib.error.HTTPError as exc:
        status = exc.code
    report["csrf_missing_token"] = status

    OUT.joinpath("a4-checks.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    raise SystemExit(main())
