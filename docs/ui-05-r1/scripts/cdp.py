"""最小 CDP 驱动：真实 Chrome、真实渲染、仅标准库。

复用前几轮已经验证过的 WebSocket 手写实现，避免引入新依赖。
"""
import base64
import http.cookiejar
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PASSWORD = open(r"E:/software/kuaiji/v030-dev-env/ui/demo-password.txt", encoding="ascii").read().strip()
ROOT = r"E:/software/kuaiji/ui05r1-evidence"
PORTS = {"baseline": 8020, "defect": 8021, "fix": 8022}


class WS:
    def __init__(self, url):
        parsed = urllib.parse.urlparse(url)
        self.sock = socket.create_connection((parsed.hostname, parsed.port), timeout=25)
        key = base64.b64encode(os.urandom(16)).decode()
        path = parsed.path + (("?" + parsed.query) if parsed.query else "")
        self.sock.sendall((
            f"GET {path} HTTP/1.1\r\nHost: {parsed.hostname}:{parsed.port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        ).encode())
        buffer = b""
        while b"\r\n\r\n" not in buffer:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("websocket handshake failed")
            buffer += chunk
        head, _, rest = buffer.partition(b"\r\n\r\n")
        if b"101" not in head.split(b"\r\n")[0]:
            raise RuntimeError(head.decode(errors="replace"))
        self.buffer = rest
        self.next_id = 1

    def _recv(self, size):
        while len(self.buffer) < size:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("socket closed")
            self.buffer += chunk
        data, self.buffer = self.buffer[:size], self.buffer[size:]
        return data

    def _frame(self, opcode, payload):
        header = bytearray([0x80 | opcode])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", length)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", length)
        mask = os.urandom(4)
        header += mask
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def send(self, payload):
        self._frame(0x1, json.dumps(payload).encode())

    def recv_message(self):
        while True:
            first, second = self._recv(2)
            opcode = first & 0x0F
            length = second & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._recv(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._recv(8))[0]
            payload = self._recv(length) if length else b""
            if opcode == 0x9:
                self._frame(0xA, payload)
                continue
            if opcode == 0x8:
                raise RuntimeError("websocket closed by peer")
            if opcode in (0x1, 0x2):
                return json.loads(payload.decode())


class Tab:
    def __init__(self, port, ws_url):
        self.port = port
        self.ws = WS(ws_url)
        self.events = []
        for method in ("Page.enable", "Network.enable", "Runtime.enable", "Log.enable"):
            try:
                self.call(method)
            except RuntimeError:
                pass

    def _accept_dialog(self):
        """页面有未保存修改时 beforeunload 会弹确认框；无头环境必须代为确认，
        否则 Page.navigate 会永久阻塞（本轮曾因此卡死三次）。"""
        self.ws.send({"id": self.ws.next_id, "method": "Page.handleJavaScriptDialog",
                      "params": {"accept": True}})
        self.ws.next_id += 1

    def call(self, method, **params):
        for attempt in range(2):
            message_id = self.ws.next_id
            self.ws.next_id += 1
            try:
                self.ws.send({"id": message_id, "method": method, "params": params})
                while True:
                    message = self.ws.recv_message()
                    if message.get("method") == "Page.javascriptDialogOpening":
                        self.events.append(message)
                        self._accept_dialog()
                        continue
                    if message.get("id") == message_id:
                        if "error" in message:
                            raise RuntimeError(f"{method}: {message['error']}")
                        return message.get("result", {})
                    self.events.append(message)
            except TimeoutError:
                # 渲染进程被未应答的对话框或长任务卡住时，先代答对话框再重试一次。
                if attempt:
                    raise
                self.events.clear()
                try:
                    self._accept_dialog()
                except OSError:
                    raise
                time.sleep(0.4)

    def wait_event(self, name, timeout=40):
        deadline = time.time() + timeout
        while time.time() < deadline:
            for index, event in enumerate(self.events):
                if event.get("method") == name:
                    return self.events.pop(index)
            try:
                message = self.ws.recv_message()
            except TimeoutError:
                # 无事件可读时继续等到截止时间，避免把「安静」当成「失败」。
                self._accept_dialog()
                continue
            if message.get("method") == "Page.javascriptDialogOpening":
                self.events.append(message)
                self._accept_dialog()
                continue
            self.events.append(message)
        raise RuntimeError(f"event timeout: {name}")

    def eval(self, expression, await_promise=False):
        reply = self.call("Runtime.evaluate", returnByValue=True, expression=expression,
                          awaitPromise=await_promise)
        if reply.get("exceptionDetails"):
            detail = reply["exceptionDetails"]
            raise RuntimeError(detail.get("exception", {}).get("description") or detail.get("text"))
        return reply["result"].get("value")

    def json(self, expression):
        value = self.eval(expression)
        return json.loads(value) if isinstance(value, str) else value

    def viewport(self, width, height):
        self.call("Emulation.setDeviceMetricsOverride", width=width, height=height,
                  deviceScaleFactor=1, mobile=False)

    def activate(self):
        """后台标签页的 requestAnimationFrame 会被暂停，操作前先切到前台。"""
        try:
            self.call("Page.bringToFront")
        except RuntimeError:
            pass

    def goto(self, url, attempts=3):
        last = None
        for _ in range(attempts):
            try:
                self.activate()
                try:
                    self.call("Page.stopLoading")
                except RuntimeError:
                    pass
                time.sleep(0.15)
                self.events.clear()
                self.call("Page.navigate", url=url)
                self.wait_event("Page.loadEventFired", timeout=40)
                time.sleep(0.35)
                return
            except Exception as error:  # 导航偶发丢帧时重试一次，避免整轮作废
                last = error
                time.sleep(0.8)
        raise RuntimeError(f"goto failed: {url}: {last}")

    def settle(self, seconds=0.25):
        # 后台标签页可能不触发 rAF，这里用定时器兜底，避免 awaitPromise 永久挂起。
        self.eval("""new Promise(resolve => {
          let done = false;
          const finish = () => { if (!done) { done = true; resolve(true); } };
          requestAnimationFrame(() => requestAnimationFrame(finish));
          setTimeout(finish, 250);
        })""", True)
        time.sleep(seconds)

    def shot(self, path, full=True):
        if full:
            size = self.call("Page.getLayoutMetrics")["cssContentSize"]
            if size["height"] > 6000:
                full = False
        if full:
            size = self.call("Page.getLayoutMetrics")["cssContentSize"]
            self.call("Emulation.setDeviceMetricsOverride", width=int(size["width"]),
                      height=int(size["height"]), deviceScaleFactor=1, mobile=False)
            time.sleep(0.2)
        data = self.call("Page.captureScreenshot", format="png", captureBeyondViewport=False)
        with open(path, "wb") as handle:
            handle.write(base64.b64decode(data["data"]))
        return path

    def key(self, key, code, key_code, text=None, modifiers=0):
        base = {"key": key, "code": code, "windowsVirtualKeyCode": key_code,
                "nativeVirtualKeyCode": key_code, "modifiers": modifiers}
        self.call("Input.dispatchKeyEvent", type="keyDown", **base,
                  **({"text": text, "unmodifiedText": text} if text else {}))
        self.call("Input.dispatchKeyEvent", type="keyUp", **base)

    def press_enter(self):
        self.key("Enter", "Enter", 13, "\r")

    def press_tab(self):
        self.key("Tab", "Tab", 9)

    def type_text(self, text):
        self.call("Input.insertText", text=text)

    def click_selector(self, selector):
        box = self.json(f"""(() => {{
          const node = document.querySelector({json.dumps(selector)});
          if (!node) return null;
          node.scrollIntoView({{block: "center"}});
          const box = node.getBoundingClientRect();
          return JSON.stringify({{x: box.left + box.width / 2, y: box.top + box.height / 2}});
        }})()""")
        if not box:
            raise RuntimeError("no such element: " + selector)
        for kind in ("mousePressed", "mouseReleased"):
            self.call("Input.dispatchMouseEvent", type=kind, x=box["x"], y=box["y"],
                      button="left", clickCount=1)
        time.sleep(0.3)


class Chrome:
    def __init__(self, port):
        self.port = port
        self.profile = tempfile.mkdtemp(prefix="ui05r1-chrome-")
        self.process = subprocess.Popen([
            CHROME, "--headless=new", f"--remote-debugging-port={port}",
            f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
            "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
            "--disable-lcd-text", "--font-render-hinting=none", "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.tabs = []

    def connect(self, timeout=40):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=3) as response:
                    pages = [t for t in json.load(response) if t.get("type") == "page"]
                if pages:
                    tab = Tab(self.port, pages[0]["webSocketDebuggerUrl"])
                    self.tabs.append(tab)
                    return tab
            except Exception:
                time.sleep(0.4)
        raise RuntimeError("devtools endpoint unavailable")

    def new_tab(self, url="about:blank"):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/json/new?{urllib.parse.quote(url, safe='')}", method="PUT")
        with urllib.request.urlopen(request, timeout=15) as response:
            target = json.load(response)
        tab = Tab(self.port, target["webSocketDebuggerUrl"])
        self.tabs.append(tab)
        return tab

    def close(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.process.kill()
        shutil.rmtree(self.profile, ignore_errors=True)


def login(port, username, password=None):
    """走真实登录表单，返回会话 cookie 名与值。"""
    base = f"http://127.0.0.1:{port}"
    password = password or PASSWORD
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    page = opener.open(base + "/login/", timeout=20).read().decode()
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page).group(1)
    data = urllib.parse.urlencode({
        "csrfmiddlewaretoken": token, "username": username, "password": password,
    }).encode()
    opener.open(urllib.request.Request(base + "/login/", data=data,
                                       headers={"Referer": base + "/login/"}), timeout=20).read()
    for cookie in jar:
        if "session" in cookie.name:
            return cookie.name, cookie.value
    raise RuntimeError("login failed: " + username)


def set_session(tab, name, value, host="127.0.0.1"):
    tab.call("Network.setCookie", name=name, value=value, domain=host, path="/", httpOnly=True)


def http_get(port, path, session=None):
    base = f"http://127.0.0.1:{port}"
    request = urllib.request.Request(base + path)
    if session:
        request.add_header("Cookie", f"{session[0]}={session[1]}")
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.status, response.read().decode()


def post_json(port, path, payload, session, headers=None):
    base = f"http://127.0.0.1:{port}"
    data = urllib.parse.urlencode(payload).encode()
    request = urllib.request.Request(base + path, data=data)
    request.add_header("Cookie", f"{session[0]}={session[1]}")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.status, response.read().decode()
