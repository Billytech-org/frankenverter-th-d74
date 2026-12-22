#!/usr/bin/env python3
"""cdp_radio_check.py - drive the web page's read-only "Your radio now" panel in a Chrome started with
--remote-debugging-port, and report what it shows. Runs on the bench laptop (stdlib only: no websocket package
there), started by tools/bench/radio_panel_check.ps1, which also grants the page the radio by policy.

    python cdp_radio_check.py PORT OUT_DIR

Prints one JSON object: state (values | error | timeout), every panel field, the commands sent, and writes
OUT_DIR/panel.png. It only clicks Connect; the panel itself is read-only (web/readonly.js, tools/fvread.py).
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""
import base64, json, os, socket, struct, sys, time, urllib.request


class WS:
    def __init__(self, url):
        host, rest = url[len("ws://"):].split("/", 1)
        h, p = host.split(":")
        self.s = socket.create_connection((h, int(p)), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /{rest} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.s.recv(4096)
        if b" 101 " not in buf.split(b"\r\n")[0]:
            raise RuntimeError("websocket upgrade refused: %r" % buf[:80])
        self.rest = buf.split(b"\r\n\r\n", 1)[1]
        self.n = 0

    def _read(self, k):
        while len(self.rest) < k:
            d = self.s.recv(65536)
            if not d:
                raise RuntimeError("websocket closed")
            self.rest += d
        out, self.rest = self.rest[:k], self.rest[k:]
        return out

    def send(self, obj):
        data = json.dumps(obj).encode()
        hdr = bytes([0x81])
        n = len(data)
        hdr += bytes([0x80 | n]) if n < 126 else (bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536
                                                  else bytes([0x80 | 127]) + struct.pack(">Q", n))
        mask = os.urandom(4)
        self.s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self):
        msg = b""
        while True:
            b0, b1 = self._read(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            msg += self._read(n)
            if b0 & 0x80:
                return json.loads(msg)

    def call(self, method, **params):
        self.n += 1
        self.send({"id": self.n, "method": method, "params": params})
        while True:
            r = self.recv()
            if r.get("id") == self.n:
                if "error" in r:
                    raise RuntimeError(f"{method}: {r['error']}")
                return r.get("result", {})


def js(ws, expr, gesture=False):
    r = ws.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True, userGesture=gesture)
    if "exceptionDetails" in r:
        raise RuntimeError("page script failed: %s" % r["exceptionDetails"].get("text"))
    return r["result"].get("value")


READ = """(() => {
  const g = (id) => { const e = document.getElementById(id); return e ? e.innerText.trim() : null; };
  const vis = (id) => { const e = document.getElementById(id); return !!e && !e.hidden && e.offsetParent !== null; };
  const ids = ["model","frank","610","dmr","p25","nxdn","slot","rx","tx","blocks","fav-note","sent","state"];
  const v = {}; for (const k of ids) v[k] = g("rp-" + k);
  v.favs = [...document.querySelectorAll("#rp-favs li")].map(x => x.innerText.trim());
  return { values: vis("rp-values"), error: vis("rp-error"), error_text: g("rp-error"),
           connect_enabled: !!document.getElementById("rp-connect") && !document.getElementById("rp-connect").disabled,
           serial: "serial" in navigator, v };
})()"""


def main():
    port, out = int(sys.argv[1]), sys.argv[2]
    os.makedirs(out, exist_ok=True)
    t0 = time.time()
    while True:
        try:
            tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5))
            page = [t for t in tabs if t.get("type") == "page" and "8787" in t.get("url", "")]
            if page:
                break
        except OSError:
            pass
        if time.time() - t0 > 60:
            sys.exit(json.dumps({"state": "no-chrome"}))
        time.sleep(1)
    ws = WS(page[0]["webSocketDebuggerUrl"])
    ws.call("Runtime.enable")
    ws.call("Emulation.setDeviceMetricsOverride", width=1100, height=1600, deviceScaleFactor=1, mobile=False)
    for _ in range(120):                                  # page and its scripts loaded, Connect enabled
        st = js(ws, READ)
        if st and st["connect_enabled"]:
            break
        time.sleep(0.5)
    js(ws, "document.getElementById('rp-connect').scrollIntoView(); document.getElementById('rp-connect').click(); true",
       gesture=True)
    state = "timeout"
    for _ in range(360):                                  # Pyodide start + the reads: give it 3 minutes
        st = js(ws, READ)
        if st["values"]:
            state = "values"; break
        if st["error"]:
            state = "error"; break
        time.sleep(0.5)
    js(ws, "(document.getElementById('rp-values') || document.getElementById('rp-error') || document.body).scrollIntoView(); true")
    time.sleep(0.5)
    png = ws.call("Page.captureScreenshot", format="png")["data"]
    open(os.path.join(out, "panel.png"), "wb").write(base64.b64decode(png))
    print(json.dumps({"state": state, **st}, indent=1))


if __name__ == "__main__":
    main()
