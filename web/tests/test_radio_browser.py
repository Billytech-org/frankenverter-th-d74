#!/usr/bin/env python3
"""Drive the page's "Your radio now" panel (docs/WIZARD.md, W2) in headless Chromium against a mock radio.

    web/tests/test_radio_browser.py [--url http://127.0.0.1:8787/index.html] [--shots DIR]

Needs `web/serve.py` running (it sends the page's strict CSP) and web/payload/tools/ filled
(web/tools/sync-payload.sh). Chromium is /usr/bin/chromium: Playwright's own browsers are not installed here.

navigator.serial is replaced, before the page's own scripts run (add_init_script, which the CSP permits), by a
mock SerialPort that answers from tests/fakeradio.py - the real 2026-12-21 probe transcript with the synthetic
N0CALL / 3112345. The page itself is not changed for the test: it runs the real radio-worker.js, the real Pyodide
and tools/fvread.py verbatim, and talks to the mock exactly as it would to the radio.

Checked: every panel value for two radios (the probe's, and one with every row filled); stock firmware (Frank not
installed); a silent radio (timeouts); a busy port; no port chosen; the link lost mid-read; a browser with no
WebSerial; every command that reached the mock was an allowed read and none was a write; readonly.js refuses the
writes inside the browser; the port is opened at 9600 and closed afterwards; and no request leaves the origin.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import json
import os
import sys
import urllib.parse

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import fakeradio  # noqa: E402
import fkcat  # noqa: E402
import fvread  # noqa: E402
from test_fvread import WRITES, READS  # noqa: E402

CHROMIUM = "/usr/bin/chromium"
fails, checks = [], [0]


def check(cond, what):
    checks[0] += 1
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        fails.append(what)


def replies(kind):
    """{command: reply} for every command the native read path sends to this radio."""
    port = fakeradio.FakePort(kind)
    try:
        fvread.read_radio(fkcat.Radio(port))
    except fvread.ReadError:
        pass
    return fakeradio.transcript(kind, sorted(set(port.lines) | {"ID", "FK"}))


MOCK = r"""
(() => {
  window.__FV_MOCK = { mode: "answer", replies: {} };
  window.__FV_SENT = [];
  window.__FV_LOG = [];
  if (window.__FV_NO_SERIAL) {
    try { delete Navigator.prototype.serial; } catch (e) {}
    return;
  }
  const enc = (s) => new Uint8Array([...s].map((c) => c.charCodeAt(0)));
  function makePort() {
    let ctrl = null, buf = "";
    const port = {
      getInfo: () => ({ usbVendorId: 0x2166, usbProductId: 0x600b }),
      async open(o) {
        const cfg = window.__FV_MOCK;
        window.__FV_LOG.push("open " + JSON.stringify(o));
        if (cfg.mode === "busy") throw new DOMException("Failed to open serial port.", "NetworkError");
        port.readable = new ReadableStream({ start(c) { ctrl = c; } });
        port.writable = new WritableStream({
          write(chunk) {
            buf += String.fromCharCode(...chunk);
            let i;
            while ((i = buf.indexOf("\r")) >= 0) {
              const line = buf.slice(0, i);
              buf = buf.slice(i + 1);
              window.__FV_SENT.push(line);
              if (cfg.mode === "silent") continue;
              if (cfg.mode === "lost" && window.__FV_SENT.length > 4) {
                ctrl.error(new DOMException("The device has been lost.", "NetworkError"));
                return;
              }
              const a = (line in cfg.replies ? cfg.replies[line] : "?") + "\r";
              const cut = Math.max(1, a.length >> 1);          // two USB packets, like the radio's
              setTimeout(() => { try { ctrl.enqueue(enc(a.slice(0, cut))); } catch (e) {} }, 3);
              setTimeout(() => { try { ctrl.enqueue(enc(a.slice(cut))); } catch (e) {} }, 8);
            }
          },
        });
      },
      async close() { window.__FV_LOG.push("close"); },
      async setSignals(s) { window.__FV_LOG.push("signals " + JSON.stringify(s)); },
    };
    return port;
  }
  const serial = {
    async requestPort() {
      if (window.__FV_MOCK.mode === "cancel") throw new DOMException("No port selected by the user.", "NotFoundError");
      if (window.__FV_MOCK.mode === "granted") { window.__FV_LOG.push("prompted"); throw new DOMException("prompted although a port was granted", "NotAllowedError"); }
      return makePort();
    },
    async getPorts() { return window.__FV_MOCK && window.__FV_MOCK.mode === "granted" ? [makePort()] : []; },
  };
  Object.defineProperty(Navigator.prototype, "serial", { configurable: true, get() { return serial; } });
})();
"""


def run(page, mode, reps, timeout=150_000):
    page.evaluate("(c) => { window.__FV_MOCK = c; window.__FV_SENT.length = 0; window.__FV_LOG.length = 0; }",
                  {"mode": mode, "replies": reps})
    page.click("#rp-connect")
    page.wait_for_selector("#rp-values:visible, #rp-error:visible", timeout=timeout)
    # the button comes back when the port is closed again
    for _ in range(100):
        if not page.locator("#rp-connect").is_disabled():
            break
        page.wait_for_timeout(100)
    return page.evaluate("() => ({ sent: window.__FV_SENT.slice(), log: window.__FV_LOG.slice() })")


def values(page):
    ids = ["model", "frank", "610", "dmr", "p25", "nxdn", "slot", "rx", "tx", "blocks", "fav-note", "sent"]
    v = {k: page.locator("#rp-" + k).inner_text().strip() for k in ids}
    v["favs"] = [x.strip() for x in page.locator("#rp-favs li").all_inner_texts()]
    return v


def error(page):
    return page.locator("#rp-err-title").inner_text(), page.locator("#rp-err-msg").inner_text()


def only_reads(mock, label):
    sent = mock["sent"]
    bad = [c for c in sent if not fvread.allowed(c)]
    check(sent and not bad, f"{label}: {len(sent)} command(s) reached the radio, all allowed reads {bad[:3]}")
    check(not any(c.startswith("FK P") for c in sent), f"{label}: no store write (FK P) was sent")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", default="http://127.0.0.1:8787/index.html")
    ap.add_argument("--shots", help="directory for screenshots")
    a = ap.parse_args()
    if a.shots:
        os.makedirs(a.shots, exist_ok=True)
    shot_n = [0]

    def shot(page, name):
        if a.shots:
            shot_n[0] += 1
            p = os.path.join(a.shots, f"radio-{shot_n[0]:02d}-{name}.png")
            page.locator("#s-radio").screenshot(path=p)
            print(f"       screenshot {p}")

    reps = {k: replies(k) for k in ("probe", "full", "stock")}
    origin = "{0.scheme}://{0.netloc}/".format(urllib.parse.urlsplit(a.url))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROMIUM, headless=True,
                                     args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = browser.new_context()
        ctx.add_init_script(script=MOCK)
        page = ctx.new_page()
        requests, console = [], []
        page.on("request", lambda r: requests.append((r.method, r.url, bool(r.post_data))))
        page.on("console", lambda m: console.append(f"{m.type}: {m.text}"))
        page.on("worker", lambda w: w.on("console", lambda m: console.append(f"worker {m.type}: {m.text}")))
        try:
            print("[1] load")
            page.goto(a.url, wait_until="load")
            check(page.locator("#rp-connect").is_enabled(), "Connect is enabled when WebSerial exists")
            check(page.locator("#go").is_visible(), "the patcher is still on the page")

            print("\n[2] the probe's radio (synthetic ids)")
            m = run(page, "answer", reps["probe"])
            check(page.locator("#rp-values").is_visible(), "values shown, no error")
            v = values(page)
            for k, x in v.items():
                print(f"       {k:<9} {x}")
            check(v["model"] == "TH-D74", "model TH-D74")
            check(v["frank"].startswith("installed") and "96 status words" in v["frank"] and "running" in v["frank"],
                  "Frank installed, 96 words, module running")
            check(v["610"] == "entry 1 of 6: N0CALL", "Menu 610 entry 1, N0CALL, no memo")
            check(v["dmr"] == "3112345", "DMR id 3112345")
            check(v["p25"] == "uses the DMR id (3112345)", "P25 id falls back to the DMR id")
            check(v["nxdn"] == "uses the DMR id's low 16 bits (%d)" % (3112345 & 0xFFFF), "NXDN id falls back")
            check(v["slot"] == "2", "timeslot 2")
            check((v["rx"], v["tx"]) == ("on", "on"), "Frank receive on, transmit on")
            check(v["fav-note"] == "none saved" and v["favs"] == [], "no favourites saved")
            check(v["blocks"] == "valid / extension never saved", "v1 valid, extension never saved")
            only_reads(m, "probe")
            check(v["sent"].split(", ") == m["sent"], "the page lists exactly the commands the radio received")
            check('open {"baudRate":9600}' in m["log"], "port opened at 9600 baud")
            check('signals {"dataTerminalReady":true}' in m["log"], "DTR asserted (the CDC endpoint needs it)")
            check(m["log"][-1] == "close", "port closed after the read")
            check("Nothing was written" in page.locator("#rp-state").inner_text(), "the page says nothing was written")
            shot(page, "probe")

            print("\n[2b] a port already granted (picked before, or by policy) is used without the chooser")
            m = run(page, "granted", reps["full"])
            check(page.locator("#rp-values").is_visible(), "granted port: values shown")
            check("prompted" not in m["log"], "granted port: no chooser")

            print("\n[3] every row filled")
            m = run(page, "answer", reps["full"])
            v = values(page)
            for k, x in v.items():
                print(f"       {k:<9} {x}")
            check(v["610"] == "entry 2 of 6: N0CALL /D74", "Menu 610 entry 2 with memo")
            check(v["dmr"] == "3112345" and v["p25"] == "uses the DMR id (3112345)", "DMR id, P25 falls back")
            check(v["nxdn"] == "12345", "NXDN id 12345")
            check(v["slot"] == "1", "timeslot 1")
            check((v["rx"], v["tx"]) == ("on", "off"), "Frank receive on, transmit off (Menu 654)")
            check(v["favs"] == ["*BM 3100 USA", "*YSF21", "*M17 M17-USA"], "three favourites, as the radio draws them")
            check(v["fav-note"] == "3 saved", "favourites counted")
            check(v["blocks"] == "valid / extension valid", "both blocks valid")
            only_reads(m, "full")
            shot(page, "full")

            print("\n[4] stock firmware")
            m = run(page, "answer", reps["stock"])
            t, msg = error(page)
            print(f"       {t}: {msg}")
            check(t == "Frank not installed" and "stock Kenwood firmware" in msg, "says Frank not installed")
            check(not page.locator("#rp-values").is_visible(), "no values shown")
            only_reads(m, "stock")
            shot(page, "stock")

            print("\n[5] a silent radio")
            m = run(page, "silent", {})
            t, msg = error(page)
            print(f"       {t}: {msg}")
            check(t == "No answer from the radio" and "switched on" in msg, "timeouts become 'no answer'")
            only_reads(m, "silent")
            check(m["log"][-1] == "close", "port closed after the timeouts")

            print("\n[6] the port is busy")
            run(page, "busy", {})
            t, msg = error(page)
            print(f"       {t}: {msg}")
            check(t == "The port is busy" and "MCP-D74" in msg, "says the port is busy and what to close")
            shot(page, "busy")

            print("\n[7] no port chosen")
            run(page, "cancel", {})
            t, msg = error(page)
            check(t == "No port chosen", "says no port was chosen")

            print("\n[8] the link drops mid-read")
            m = run(page, "lost", reps["full"])
            t, msg = error(page)
            print(f"       {t}: {msg}")
            check(t == "Connection lost" and "Traceback" not in msg, "says the connection was lost, plainly")

            print("\n[9] and recovers: a good read after all of that")
            run(page, "answer", reps["full"])
            check(values(page)["nxdn"] == "12345", "the next read works")

            print("\n[10] the read-only gate inside the browser (web/readonly.js)")
            res = page.evaluate("""async ([w, r]) => {
                const m = await import(new URL("readonly.js", document.baseURI).href);
                const refused = [];
                for (const c of w) { try { m.assertReadOnly(c + "\\r"); } catch (e) { refused.push(c); } }
                let unterminated = false;
                try { m.assertReadOnly("FK"); } catch (e) { unterminated = true; }
                return { blocked: w.filter((c) => !m.allowed(c)), refused, passed: r.filter((c) => m.allowed(c)),
                         unterminated };
            }""", [WRITES, READS])
            check(res["blocked"] == WRITES, f"allowed() blocks all {len(WRITES)} write / key / transmit commands")
            check(res["refused"] == WRITES, "assertReadOnly() throws on every one of them")
            check(res["passed"] == READS, f"and passes the {len(READS)} reads")
            check(res["unterminated"], "an unterminated command is refused")

            print("\n[11] no upload, no console errors")
            for meth, url, body in requests:
                print(f"       {meth:<5} {url[:100]}")
            check(all(u.startswith(origin) for _, u, _ in requests), "no request left the origin")
            check(all(mt == "GET" and not b for mt, _, b in requests), "every request is a GET without a body")
            errs = [c for c in console if c.startswith("error") or c.startswith("worker error")]
            check(not errs, f"no console errors {errs[:2]}")

            print("\n[12] a browser without WebSerial")
            ctx2 = browser.new_context()
            ctx2.add_init_script(script="window.__FV_NO_SERIAL = true;" + MOCK)
            p2 = ctx2.new_page()
            p2.goto(a.url, wait_until="load")
            p2.wait_for_selector("#rp-error:visible", timeout=10_000)
            t, msg = error(p2)
            print(f"       {t}: {msg}")
            check(p2.evaluate("() => 'serial' in navigator") is False, "navigator.serial really is gone")
            check(t == "This browser cannot talk to the radio" and "Chrome or Edge" in msg, "says use Chrome or Edge")
            check(p2.locator("#rp-connect").is_disabled(), "Connect is disabled")
            check(p2.locator("#file").count() == 1, "the patcher is still there")
            shot(p2, "no-webserial")
            ctx2.close()
        finally:
            if console:
                print("\nconsole:")
                for c in console[-20:]:
                    print("  " + c)
            browser.close()
    print(f"\n{checks[0] - len(fails)}/{checks[0]} checks passed")
    if fails:
        print("FAILED:\n  " + "\n  ".join(fails))
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
