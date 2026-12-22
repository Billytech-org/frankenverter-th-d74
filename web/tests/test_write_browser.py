#!/usr/bin/env python3
"""Drive the wizard's step 6 (write over USB) and step 8 (check) in headless Chromium against a mock radio that
holds a store and answers FK P with compare-and-swap (docs/WIZARD.md, W4).

    web/tests/test_write_browser.py [--url http://127.0.0.1:8787/index.html] [--shots DIR]

Needs `web/serve.py` running and web/payload/ filled (web/tools/sync-payload.sh). Chromium is /usr/bin/chromium.
navigator.serial is replaced (add_init_script) by a mock SerialPort over a byte store with the semantics of
tests/fakeradio.py FakePort (arm/patch/fv_cat.c): FK G reads 32 bytes; FK P<off><cc><nn> writes nn only if the byte
is cc ('0'), else answers 'C' and touches nothing; a byte the store will not take answers 'E'; replies can be lost;
a second writer can change a byte after the k-th FK P. The page runs the real worker, Pyodide, tools/fvwrite.py.

Checked: the plan is shown old -> new and nothing is written before the confirmation (Cancel writes nothing, the
confirm button is off until the box is ticked); the write sends exactly the FK P lines the native tools/fvwrite.py
sends for the same store, and leaves the mock store byte-identical to the native result (only planned bytes moved);
step 8 shows every row PASS; a second press says there is nothing to write and sends no FK P; lost replies; a
second writer mid-write (REFUSED, stops, the radio's state and the Menu 800 / 810 recovery shown); a change between
plan and write (nothing written); the write gate (web/writeguard.js) refusing transmit / key / unplanned writes in
the browser, and a plan outside the store map refused before the port is opened; no request leaves the origin.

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
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import fakeradio  # noqa: E402
import fkcat  # noqa: E402
import fvread  # noqa: E402
import fvwrite  # noqa: E402
from test_fvread import WRITES  # noqa: E402
from test_wizard_browser import fill_details, poll  # noqa: E402

CHROMIUM = "/usr/bin/chromium"
TOP = 0x1000                                      # the mock holds the store below this; above reads as zeros
FAVS = [("DMR", "3100", "USA")]
RAW = {"call": "N0CALL", "memo": None, "entry": None, "dmr_id": "3112345", "p25_id": None, "nxdn_id": "1234",
       "slot": 2, "cc": "1", "favourites": [{"mode": "DMR", "value": "3100", "label": "USA"}]}
fails, checks = [], [0]


def check(cond, what):
    checks[0] += 1
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        fails.append(what)


MOCK = r"""
(() => {
  window.__FV_SENT = [];
  window.__FV_LOG = [];
  // store: hex of 0..TOP; drop: lose every n-th FK P reply; fail: offsets answering E; tamper: [k, off, val]
  window.__FV_RADIO = { store: null, drop: 0, fail: [], tamper: [], puts: 0 };
  const enc = (s) => new Uint8Array([...s].map((c) => c.charCodeAt(0)));
  const hx = (n, w) => n.toString(16).toUpperCase().padStart(w, "0");
  function answer(line) {
    const R = window.__FV_RADIO, S = R.store;
    if (line === "ID") return "ID TH-D74";
    if (line === "FK") return "%HELLO%";
    let m = /^FK G([0-9A-F]{5})$/.exec(line);
    if (m) {
      const off = parseInt(m[1], 16);
      if (off + 32 > 0x50000) return "?";
      let s = "";
      for (let i = off; i < off + 32; i++) s += hx(i < S.length ? S[i] : 0, 2);
      return "FK G" + m[1] + s;
    }
    m = /^FK P([0-9A-F]{5})([0-9A-F]{2})([0-9A-F]{2})$/.exec(line);
    if (m) {
      const off = parseInt(m[1], 16), cc = parseInt(m[2], 16), nn = parseInt(m[3], 16);
      if (off >= S.length) return "?";
      R.puts++;
      let st;
      if (S[off] !== cc) st = "C";
      else if (R.fail.includes(off)) st = "E";
      else { S[off] = nn; st = "0"; }
      for (const [k, o, v] of R.tamper) if (R.puts === k) S[o] = v;
      if (R.drop && R.puts % R.drop === 0) return null;
      return "FK P" + m[1] + hx(S[off], 2) + st + "01";
    }
    return "?";
  }
  function makePort() {
    let ctrl = null, buf = "";
    const port = {
      getInfo: () => ({ usbVendorId: 0x2166, usbProductId: 0x600b }),
      async open(o) {
        window.__FV_LOG.push("open " + JSON.stringify(o));
        port.readable = new ReadableStream({ start(c) { ctrl = c; } });
        port.writable = new WritableStream({
          write(chunk) {
            buf += String.fromCharCode(...chunk);
            let i;
            while ((i = buf.indexOf("\r")) >= 0) {
              const line = buf.slice(0, i);
              buf = buf.slice(i + 1);
              window.__FV_SENT.push(line);
              const r = answer(line);
              if (r === null) continue;
              const a = r + "\r", cut = Math.max(1, a.length >> 1);
              setTimeout(() => { try { ctrl.enqueue(enc(a.slice(0, cut))); } catch (e) {} }, 2);
              setTimeout(() => { try { ctrl.enqueue(enc(a.slice(cut))); } catch (e) {} }, 5);
            }
          },
        });
      },
      async close() { window.__FV_LOG.push("close"); },
      async setSignals(s) { window.__FV_LOG.push("signals " + JSON.stringify(s)); },
    };
    return port;
  }
  const serial = { async requestPort() { return makePort(); }, async getPorts() { return [makePort()]; } };
  Object.defineProperty(Navigator.prototype, "serial", { configurable: true, get() { return serial; } });
  window.__FV_SET = (hex) => {
    const b = new Uint8Array(hex.length / 2);
    for (let i = 0; i < b.length; i++) b[i] = parseInt(hex.substr(2 * i, 2), 16);
    Object.assign(window.__FV_RADIO, { store: b, drop: 0, fail: [], tamper: [], puts: 0 });
    window.__FV_SENT.length = 0;
    window.__FV_LOG.length = 0;
  };
  window.__FV_GET = () => Array.from(window.__FV_RADIO.store, (x) => x.toString(16).padStart(2, "0")).join("");
})();
""".replace("%HELLO%", fakeradio.FK_HELLO)


def blank_store():
    """After a full reset and the restore of a pre-Frank backup: 610 blank, Frank's blocks never saved."""
    p = fakeradio.FakePort("probe")
    p.store[0x2B0:0x2B0 + 73] = bytes(73)
    p.store[0xF00:0x1000] = b"\xff" * 0x100
    return p


def native(port, raw=RAW):
    """The native tools/fvwrite.py run on a copy: (FK P lines, final store)."""
    p2 = fakeradio.FakePort("probe")
    p2.store[:] = port.store
    pl = fvwrite.plan(fkcat.Radio(p2), raw)
    fvwrite.execute(fkcat.Radio(p2), pl)
    return [x for x in p2.lines if x.startswith("FK P")], bytes(p2.store[:TOP]), pl


def mock(page):
    return page.evaluate("() => ({ sent: window.__FV_SENT.slice(), log: window.__FV_LOG.slice() })")


def set_store(page, b):
    page.evaluate("(h) => window.__FV_SET(h)", bytes(b[:TOP]).hex())


def get_store(page):
    return bytes.fromhex(page.evaluate("() => window.__FV_GET()"))


def plan(page):
    page.click("#u-write")
    poll(page, lambda: page.locator("#u-plan").is_visible() or page.locator("#u-error").is_visible()
         or "Nothing to write" in page.locator("#u-state").inner_text()
         or "nothing was written" in page.locator("#u-state").inner_text())
    page.wait_for_timeout(100)


def confirm(page):
    page.check("#u-ok")
    page.click("#u-confirm")
    poll(page, lambda: page.locator("#u-done").is_visible() or page.locator("#u-error").is_visible(), timeout=300_000)
    for _ in range(100):
        if not page.locator("#u-write").is_disabled():
            break
        page.wait_for_timeout(100)


def puts(m):
    return [c for c in m["sent"] if c.startswith("FK P")]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", default="http://127.0.0.1:8787/index.html")
    ap.add_argument("--shots", help="directory for screenshots")
    a = ap.parse_args()
    if a.shots:
        os.makedirs(a.shots, exist_ok=True)

    def shot(page, name, sel):
        if a.shots:
            for scheme in ("light", "dark"):
                page.emulate_media(color_scheme=scheme)
                page.locator(sel).screenshot(path=os.path.join(a.shots, f"wizard_{scheme}_{name}.png"))
            page.emulate_media(color_scheme="light")

    origin = "{0.scheme}://{0.netloc}/".format(urllib.parse.urlsplit(a.url))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROMIUM, headless=True,
                                     args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = browser.new_context(viewport={"width": 1000, "height": 900})
        ctx.add_init_script(script=MOCK)
        page = ctx.new_page()
        requests, console = [], []
        page.on("request", lambda q: requests.append((q.method, q.url, bool(q.post_data))))
        page.on("console", lambda m: console.append(f"{m.type}: {m.text}"))
        page.on("pageerror", lambda e: console.append(f"error: {e}"))
        try:
            print("[1] load, step 1")
            page.goto(a.url, wait_until="load")
            check(page.locator("#u-write").is_disabled(), "Write over USB is off until step 1 is complete")
            fill_details(page, favs=FAVS)
            check(page.locator("#u-write").is_enabled(), "Write over USB is on with step 1 complete (no backup needed)")

            print("\n[2] plan: read only, every change old -> new, nothing written before the confirmation")
            fake = blank_store()
            set_store(page, fake.store)
            want_puts, want_store, host_plan = native(fake)
            plan(page)
            m = mock(page)
            check(page.locator("#u-plan").is_visible(), "the plan is shown")
            check(not puts(m) and all(fvread.allowed(c) for c in m["sent"]), f"planning sent {len(m['sent'])} reads, no write")
            rows = [[c.strip() for c in r] for r in
                    page.eval_on_selector_all("#u-rows tr", "rs => rs.map(r => [...r.cells].map(c => c.textContent))")]
            for r in rows:
                print("       %-30s %-14s -> %s" % (r[0], r[1], r[3]))
            got = {r[0]: (r[1], r[3]) for r in rows}
            check(got.get("Menu 610 entry 1 call sign") == ("(blank)", "N0CALL"), "610 entry 1: (blank) -> N0CALL")
            check(got.get("DMR id (650)") == ("not set", "3112345"), "DMR id: not set -> 3112345")
            check(got.get("NXDN id (670)") == ("none", "1234"), "NXDN id: none -> 1234")
            check(got.get("Favourites") == ("none", "*BM 3100 USA"), "favourites: none -> one")
            check(got.get("Frank settings block") == ("never saved", "valid"), "Frank block: never saved -> valid")
            check(len(rows) == len(host_plan["changes"]), f"{len(rows)} rows, as the native plan")
            check(page.locator("#u-confirm").is_disabled(), "the confirm button is off until the box is ticked")
            check(get_store(page) == bytes(fake.store[:TOP]), "the store is untouched")
            shot(page, "6_usb_plan", "#st-6")
            page.click("#u-cancel")
            page.wait_for_timeout(100)
            check(page.locator("#u-plan").is_hidden() and "Nothing was written" in page.locator("#u-state").inner_text(),
                  "Cancel drops the plan and says nothing was written")
            check(not puts(mock(page)) and get_store(page) == bytes(fake.store[:TOP]), "Cancel wrote nothing")

            print("\n[3] the write")
            set_store(page, fake.store)
            plan(page)
            confirm(page)
            m = mock(page)
            check(page.locator("#u-done").is_visible(), "the write finished: " + page.locator("#u-done-msg").inner_text())
            check(puts(m) == want_puts, f"exactly the native tool's {len(want_puts)} FK P lines, in its order")
            final = get_store(page)
            diff = [i for i in range(TOP) if final[i] != fake.store[i]]
            check(final == want_store, "the store ends byte-identical to the native write")
            check(set(diff) <= set(host_plan["offsets"]), f"{len(diff)} bytes moved, all in the plan")
            check(m["log"].count("close") >= 2 and m["log"][-1] == "close", "the port is closed after each session")
            check("written" in page.locator("#nav-6").inner_text(), "the step list marks step 6 written")
            shot(page, "6_usb_done", "#st-6")

            print("\n[4] step 8: pass / fail against step 1")
            n_w = len(puts(mock(page)))
            page.click("#rp-connect")
            poll(page, lambda: page.locator("#rp-values").is_visible() or page.locator("#rp-error").is_visible())
            page.wait_for_timeout(100)
            cr = page.eval_on_selector_all("#rp-check-rows tr", "rs => rs.map(r => [...r.cells].map(c => c.textContent))")
            for r in cr:
                print("       %-5s %-34s %-16s %s" % tuple(r))
            check(len(cr) >= 9 and all(r[0] == "PASS" for r in cr), f"step 8: {len(cr)} rows, all PASS")
            check("All" in page.locator("#rp-check-sum").inner_text(), "step 8 says all pass")
            check(len(puts(mock(page))) == n_w, "step 8 sent no write")
            shot(page, "8_check_pass", "#s-radio")

            print("\n[5] again: nothing to write")
            n0 = len(puts(mock(page)))
            plan(page)
            check("Nothing to write" in page.locator("#u-state").inner_text(), "the page says nothing to write")
            check(page.locator("#u-plan").is_hidden() and len(puts(mock(page))) == n0, "and sends no FK P")

            print("\n[6] step 8 shows FAIL when the radio differs")
            st = bytearray(get_store(page))
            st[0xFF4] = 1                                       # timeslot 1 (and the check now fails: block bad)
            set_store(page, st)
            page.click("#rp-connect")
            poll(page, lambda: "FAIL" in page.locator("#rp-check-sum").inner_text()
                 or page.locator("#rp-error").is_visible())
            check("FAIL" in page.locator("#rp-check-sum").inner_text(), "step 8 reports FAIL rows")

            print("\n[7] lost replies (every third FK P answer)")
            set_store(page, fake.store)
            page.evaluate("() => { window.__FV_RADIO.drop = 3; }")
            plan(page)
            confirm(page)
            check(page.locator("#u-done").is_visible(), "finished despite lost replies")
            check(get_store(page) == want_store, "the store is the native result")

            print("\n[8] a second writer mid-write")
            set_store(page, fake.store)
            target = host_plan["steps"][10][0]
            plan(page)
            page.evaluate("(t) => { window.__FV_RADIO.tamper = [[5, t, 0x5A]]; }", target)
            confirm(page)
            m = mock(page)
            check(page.locator("#u-error").is_visible(), "the write stopped")
            msg = page.locator("#u-err-msg").inner_text()
            print("       " + msg)
            check("REFUSED" in msg and "0x%05X" % target in msg, "names the refusal and the offset")
            check(len(puts(m)) == 11, "nothing sent after the refusal")
            check(get_store(page)[target] == 0x5A, "the other writer's byte was not overwritten")
            rec = page.locator("#u-err-recover").inner_text()
            check("Menu 800" in rec and "Menu 810" in rec, "recovery: Menu 800 backup + Menu 810")
            check(page.locator("#u-err-state li").count() >= 3, "the radio's state now is listed")
            shot(page, "6_usb_refused", "#st-6")

            print("\n[9] the radio changed between plan and write")
            set_store(page, fake.store)
            plan(page)
            page.evaluate("() => { window.__FV_RADIO.store[0xF50] ^= 1; }")
            confirm(page)
            check(page.locator("#u-error").is_visible() and "Nothing was written" in page.locator("#u-err-msg").inner_text(),
                  "changed after the plan: stopped, nothing written")
            check(not puts(mock(page)), "no FK P sent")

            print("\n[10] the write gate inside the browser (web/writeguard.js)")
            res = page.evaluate("""async (cmds) => {
                const g = (await import(new URL("writeguard.js", document.baseURI).href)).writeGuard([[0x2b0, 1], [0xff2, 255]]);
                const out = {};
                for (const c of cmds) { try { g(c + "\\r"); out[c] = "sent"; } catch (e) { out[c] = "refused"; } }
                return out;
            }""", WRITES + ["FK P00FF5FF02", "FK P002B00001", "FK P00FF2FFFF", "FK G00FF0"])
            want = {c: "refused" for c in WRITES}
            want.update({"FK P00FF5FF02": "refused", "FK P002B00001": "sent", "FK P00FF2FFFF": "sent", "FK G00FF0": "sent"})
            check(res == want, f"{sum(v == 'refused' for v in res.values())} refused, only planned FK P and reads pass")
            page.evaluate("() => { window.__FV_LOG.length = 0; window.__FV_SENT.length = 0; }")
            r = page.evaluate("""async () => (await import(new URL("radio.js", document.baseURI).href)).writePlan(
                { steps: [[0x0ff2, 255], [0x3000, 0]], snapshot: {}, raw: {} }, () => {})""")
            m = mock(page)
            check(not r["ok"] and r["kind"] == "refused" and not m["log"] and not m["sent"],
                  "a plan outside the store map is refused before the port is opened")

            print("\n[11] requests and errors")
            off = [u for _, u, _ in requests if not u.startswith(origin)]
            check(not off, "no request leaves the origin")
            check(all(meth == "GET" and not body for meth, _, body in requests), "every request is a GET without a body")
            errs = [c for c in console if c.startswith("error")]
            check(not errs, f"no console errors {errs[:2]}")
        finally:
            browser.close()
    print(f"\n{checks[0] - len(fails)}/{checks[0]} checks passed")
    if fails:
        print("FAILED:\n  " + "\n  ".join(fails))
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
