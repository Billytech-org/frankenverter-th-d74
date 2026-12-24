#!/usr/bin/env python3
"""Drive wizard step 7's "Write over USB" (channels 500-999 + group names, web/py/fvusbch.py -> tools/fvstore.py)
in headless Chromium against the mock SerialPort of test_write_browser.py (tests/fakeradio.py FakePort semantics:
FK G 32 bytes, FK P compare-and-swap, lost replies, a second writer).

    web/tests/test_usbch_browser.py [--url http://127.0.0.1:8787/index.html] [--shots DIR]

Checked: the plan is read-only (no FK P) and shows count and time; nothing is written before the box is ticked;
the write leaves the mock store byte-identical to the native fvusbch run on the same store (only planned bytes,
all inside 500-999 / groups 0-29); the page asks for a power cycle; lost replies are resent; Stop leaves a journal
and the same button carries on; Undo puts every byte back; the page's storeGuard refuses an out-of-whitelist
plan and stray commands in the browser; a byte changed by another writer stops the write before any FK P.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import json
import os
import sys
import tempfile

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "web", "py"))
import fvchan  # noqa: E402
import fvusbch  # noqa: E402
from test_fvusbch import empty_radio, req  # noqa: E402
from test_wizard_browser import poll  # noqa: E402
from test_write_browser import MOCK  # noqa: E402

CHROMIUM = "/usr/bin/chromium"
TOP = 0x15000                     # the mock holds channels, names and group names
SAMPLES = os.path.join(HERE, "channels")
fails, checks = [], [0]


def check(cond, what):
    checks[0] += 1
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        fails.append(what)


def set_store(page, b):
    page.evaluate("(h) => window.__FV_SET(h)", bytes(b[:TOP]).hex())


def get_store(page):
    return bytes.fromhex(page.evaluate("() => window.__FV_GET()"))


def sent(page):
    return page.evaluate("() => window.__FV_SENT.slice()")


def puts(page):
    return [c for c in sent(page) if c.startswith("FK P")]


def read_plan(page):
    page.click("#c-usb-read")
    poll(page, lambda: page.locator("#c-usb-plan").is_visible() or page.locator("#c-usb-err").is_visible(), 300_000)
    poll(page, lambda: not page.locator("#c-usb-read").is_disabled(), 20_000)


def run(page, sel):
    page.click(sel)
    poll(page, lambda: page.locator("#c-usb-stop").is_visible(), 10_000)
    poll(page, lambda: not page.locator("#c-usb-read").is_disabled(), 300_000)
    page.wait_for_timeout(100)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", default="http://127.0.0.1:8787/index.html")
    ap.add_argument("--shots", help="directory for screenshots")
    a = ap.parse_args()
    files = [os.path.join(SAMPLES, n) for n in ("Channel.CSV", "TalkGroups.CSV", "Zone.CSV")]
    radio = empty_radio()
    orig = bytes(radio.store[:TOP])
    tmp = tempfile.mkdtemp(prefix="fvusbch-")
    nat = json.loads(fvusbch.plan(radio, req(), out_path=os.path.join(tmp, "o.d74")))
    want = bytearray(orig)
    for o, _, b in nat["plan"]["writes"]:
        want[o] = b

    def shot(page, name):
        if a.shots:
            os.makedirs(a.shots, exist_ok=True)
            page.locator("#c-usb").screenshot(path=os.path.join(a.shots, f"wizard_light_usbch_{name}.png"))

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROMIUM, headless=True,
                                     args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = browser.new_context(accept_downloads=True, viewport={"width": 1100, "height": 900})
        ctx.add_init_script(MOCK)
        page = ctx.new_page()
        errors, foreign = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: foreign.append(r.url) if not r.url.startswith(a.url.rsplit("/", 1)[0])
                and not r.url.startswith("blob:") and not r.url.startswith("data:") else None)
        page.goto(a.url, wait_until="load")
        set_store(page, orig)
        page.set_input_files("#c-files", files)
        poll(page, lambda: page.locator("#c-rows tr").count() > 0)

        print("[1] plan: read only")
        shot(page, "start")
        read_plan(page)
        s = page.locator("#c-usb-sum").inner_text()
        check(page.locator("#c-usb-plan").is_visible(), "plan shown")
        check(not puts(page), "no FK P while planning")
        check(f"{nat['writes']} byte write" in s and "about" in s, f"count and time shown: {s!r}")
        check(page.locator("#c-usb-go").is_disabled(), "Write waits for the confirmation box")
        shot(page, "plan")

        print("[2] write with lost replies, then stop / resume")
        page.evaluate("() => { window.__FV_RADIO.drop = 9; }")
        page.check("#c-usb-ok")
        page.evaluate("() => { const b = document.getElementById('c-usb-stop');"
                      " const t = setInterval(() => { if (!b.hidden && document.getElementById('c-usb-bar').value > 0.3)"
                      " { b.click(); clearInterval(t); } }, 5); }")
        run(page, "#c-usb-go")
        msg = page.locator("#c-usb-msg").inner_text()
        check("stopped after" in msg, f"Stop: {msg[:90]!r}")
        part = get_store(page)
        moved = [i for i in range(TOP) if part[i] != orig[i]]
        check(moved and all(part[i] == want[i] for i in moved), f"stopped mid-way, {len(moved)} planned bytes written")
        check(not page.locator("#c-usb-undo").is_hidden(), "Undo offered after a stop")
        run(page, "#c-usb-go")
        msg = page.locator("#c-usb-msg").inner_text()
        check("read back" in msg and "off and on" in msg, f"done, power-cycle asked: {msg[:120]!r}")
        got = get_store(page)
        check(got == bytes(want), "mock store == native plan applied (only planned bytes moved)")
        ok = set()
        import fvstore
        ok = fvstore.allowed_offsets(range(500, 1000), range(30))
        check(all(int(c[4:9], 16) in ok for c in puts(page)), "every FK P inside 500-999 / groups 0-29")
        n = nat["changed"][0]
        rec = got[fvchan.record_offset(n):fvchan.record_offset(n) + 40]
        check(rec[fvchan.R_MODE] == fvchan.MODE_BYTE["DMR"] and rec[fvchan.R_RPT2:fvchan.R_RPT2 + 8] == b"FRANK  G",
              f"channel {n} is a DV channel with the Frank route")
        shot(page, "done")
        with page.expect_download() as dl:
            page.click("#c-usb-jl")
        j = json.load(open(dl.value.path()))
        check(any(" ? " in l for r in j["runs"] for l in r["lines"]) and "lost repl" in msg,
              "lost replies happened, were settled and are reported")
        check(len(j["runs"]) == 2 and j["plan"]["writes"] == nat["plan"]["writes"], "journal file: plan + both runs")

        print("[3] undo")
        run(page, "#c-usb-undo")
        check("Undone" in page.locator("#c-usb-msg").inner_text(), "Undo reported")
        check(get_store(page) == orig, "Undo: store back to the original, byte for byte")

        print("[4] refusals")
        res = page.evaluate("""async () => {
          const g = await import('./writeguard.js');
          const out = {};
          try { g.storeGuard([[0x2000 + 3 * 4, 0, 255]]); out.outside = false; } catch (e) { out.outside = /refused/.test(e.message); }
          try { g.storeGuard([[0x14800 + 30 * 16, 0, 65]]); out.weather = false; } catch (e) { out.weather = /refused/.test(e.message); }
          const gd = g.storeGuard([[0x2000 + 500 * 4, 255, 0]]);
          for (const l of ["FK A", "FK T1", "ME 500,1", "FK P0200CFF00"]) {
            try { gd(l + "\\r"); out[l] = false; } catch (e) { out[l] = true; }
          }
          return out;
        }""")
        check(all(res.values()), f"storeGuard refuses in the browser: {res}")
        set_store(page, orig)
        read_plan(page)
        o = nat["plan"]["writes"][0][0]
        page.evaluate("(o) => { window.__FV_RADIO.store[o] ^= 0x55; }", o)
        page.check("#c-usb-ok")
        page.click("#c-usb-go")
        poll(page, lambda: page.locator("#c-usb-err").is_visible(), 120_000)
        check("neither" in page.locator("#c-usb-err-m").inner_text() and not puts(page),
              "another writer: refused before any FK P")
        check(not errors, f"no page errors {errors}")
        check(not foreign, f"no request leaves the origin {foreign[:3]}")
        browser.close()
    print("%d checks, %d failed" % (checks[0], len(fails)))
    if fails:
        sys.exit(1)
    print("ALL USB CHANNEL CHECKS PASS")


if __name__ == "__main__":
    main()
