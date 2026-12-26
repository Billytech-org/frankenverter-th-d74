#!/usr/bin/env python3
"""Drive the web patcher in a real browser, headlessly, and check that it does what the page claims.

    web/tests/test_browser.py [--stock FILE] [--keep DIR] [--shots DIR] [--timeout 900]

Needs a server: `web/serve.py` on port 8787, or pass `--url`. Playwright's own browsers are not
installed in this container, so Chromium is taken from /usr/bin/chromium.

What it checks, in one session:

1. the payload loads and the page reports the firmware version it is built for;
2. **the gate**: the Patch button stays disabled through every one of the sixteen combinations of four
   waivers with a file chosen, and only the sixteenth - all four - enables it. Unticking any one disables
   it again. Since the wizard (docs/WIZARD.md, W3) there is a further gate, a checked backup: all four waivers
   and a file are first shown NOT to be enough without one, then a synthetic backup is picked
   (tests/fakeradio.py d74()) and everything above runs as before. test_wizard_browser.py proves that gate in
   full;
3. **no upload**: every network request the page makes is recorded, and none may be a POST, none may
   leave the origin, and none may carry a body;
4. a synthetic updater with the wrong firmware version is refused, with the version named;
5. a synthetic updater that is good patches end to end, and the bytes the browser offers for download
   are byte-identical to the same chain run under native CPython;
6. with `--stock`, the same against the real Kenwood updater. That file is read off disk by the
   browser's own file picker; it is never served and never leaves the machine.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import hashlib
import itertools
import json
import os
import subprocess
import sys
import urllib.parse
import tempfile

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(os.path.dirname(WEB), "tests"))
import fakeradio  # noqa: E402  (synthetic .d74 backups)
CHROMIUM = "/usr/bin/chromium"
BOXES = ["w1", "w2", "w3", "w4"]


class Fail(Exception):
    pass


def check(cond, what):
    print(("  ok   " if cond else "  FAIL ") + what)
    if not cond:
        raise Fail(what)


def native(stock, out, work, rx_only=False, sky=False):
    """The same chain under native CPython, for the browser's output to be compared against."""
    cmd = [sys.executable, os.path.join(WEB, "py", "fvweb.py"), "--work", work, stock, out]
    if rx_only:
        cmd.insert(2, "--rx-only")
    if sky:
        cmd.insert(2, "--sky")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise Fail(f"the native reference run failed: {r.stdout}\n{r.returncode}")
    with open(out, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def fixture(path, *flags):
    cmd = [sys.executable, os.path.join(HERE, "make_fixture.py"), path] + list(flags)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise Fail(f"make_fixture {flags}: {r.stdout}{r.stderr}")
    return path


class Page:
    def __init__(self, page, shots):
        self.page, self.shots, self.n = page, shots, 0
        self.requests = []
        page.on("request", lambda r: self.requests.append(
            {"url": r.url, "method": r.method, "body": bool(r.post_data)}))
        page.on("console", lambda m: self.console.append(f"{m.type}: {m.text}"))
        self.console = []

    def shot(self, name):
        if not self.shots:
            return
        self.n += 1
        p = os.path.join(self.shots, f"{self.n:02d}-{name}.png")
        self.page.screenshot(path=p, full_page=True)
        print(f"       screenshot {p}")

    def set(self, boxes):
        for b in BOXES:
            el = self.page.locator("#" + b)
            if el.is_checked() != (b in boxes):
                el.click()

    def enabled(self):
        return not self.page.locator("#go").is_disabled()


def pick_backup(p):
    """The wizard's backup gate: a backup checked in step 2. A synthetic one, never a real radio's."""
    path = os.path.join(p.tmp, "backup.d74")
    with open(path, "wb") as f:
        f.write(fakeradio.d74("prefrank"))
    p.page.set_input_files("#b-file", path)
    for _ in range(900):                    # polled: the page's CSP forbids wait_for_function's eval
        if p.page.locator("#b-report").is_visible() or p.page.locator("#b-error").is_visible():
            break
        p.page.wait_for_timeout(200)
    check(p.page.locator("#b-report").is_visible(), "a synthetic backup is checked in step 2")


def run_gate(p):
    print("\n[2] the waiver gate")
    p.page.set_input_files("#file", fixture(os.path.join(p.tmp, "gate.exe")))
    p.set(BOXES)
    p.page.wait_for_timeout(200)
    check(not p.enabled(), "four waivers and a file but no backup -> button disabled (the backup gate)")
    pick_backup(p)
    combos = [c for n in range(len(BOXES) + 1) for c in itertools.combinations(BOXES, n)]
    check(len(combos) == 16, "sixteen waiver combinations to try")
    for c in combos:
        p.set(c)
        p.page.wait_for_timeout(60)
        want = len(c) == len(BOXES)
        check(p.enabled() == want,
              f"waivers {','.join(c) or 'none':<11} -> button {'enabled' if want else 'disabled'}")
    p.shot("gate-all-four")
    for one in BOXES:                       # untick any one and it locks again
        p.set([b for b in BOXES if b != one])
        p.page.wait_for_timeout(60)
        check(not p.enabled(), f"untick {one} -> button disabled again")
    p.set(BOXES)
    # and with no file, four waivers are still not enough
    p.page.evaluate("document.getElementById('file').value = ''")
    p.page.dispatch_event("#file", "change")
    p.page.wait_for_timeout(100)
    check(not p.enabled(), "four waivers but no file -> button disabled")


def run_patch(p, stock, expect_sha, label, timeout):
    print(f"\n[{label}] patch {os.path.basename(stock)}")
    p.page.set_input_files("#file", stock)
    p.set(BOXES)
    p.page.wait_for_timeout(200)
    check(p.enabled(), "button enabled")
    p.page.click("#go")
    p.page.wait_for_selector("#done:visible, #error:visible", timeout=timeout * 1000)
    if p.page.locator("#error").is_visible():
        p.shot(f"{label}-refused")
        raise Fail("refused: " + p.page.locator("#err-msg").inner_text())
    print(f"       in-browser time: {p.page.locator('#elapsed').inner_text()}")
    for line in p.page.locator("#log").inner_text().splitlines():
        if "decoded" in line or "records" in line:
            print("       " + line)
    # Take the two downloads the way a user would, through the browser's own download machinery, and
    # hash the saved file. Reading the blob with fetch() would be blocked by the page's own CSP, which
    # is as it should be.
    exe_path = os.path.join(p.tmp, f"browser-{label}.exe")
    with p.page.expect_download() as d:
        p.page.click("#dl-exe")
    dl = d.value
    dl.save_as(exe_path)
    with open(exe_path, "rb") as f:
        data = f.read()
    print(f"       browser downloaded {dl.suggested_filename}, {len(data):,} bytes")
    check(hashlib.sha256(data).hexdigest() == expect_sha,
          f"downloaded file sha256 == native reference ({expect_sha[:16]}…)")

    rec_path = os.path.join(p.tmp, f"browser-{label}-record.txt")
    with p.page.expect_download() as d:
        p.page.click("#dl-log")
    d.value.save_as(rec_path)
    with open(rec_path) as f:
        text = f.read()
    check("Waivers accepted" in text, "build record has a waiver section")
    for n, title in (("1", "Licence and operating responsibility"),
                     ("2", "Damage, warranty and recovery"),
                     ("3", "Copyright and patents"),
                     ("4", "Your install is your responsibility")):
        check(title in text, f"build record names waiver {n} by its subject")
    check(text.count("[accepted 20") == 4, "build record carries four separate acceptance timestamps")
    check("Personal-Use Licence 1.0" in text, "build record names the licence accepted with waiver 4")
    check("not immunity" in text, "build record says a waiver is not immunity")
    check("never uploaded" in text, "build record states the firmware was never uploaded")
    check(expect_sha in text, "build record carries the output sha256")
    p.shot(f"{label}-done")
    return text


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", default="http://127.0.0.1:8787/index.html")
    ap.add_argument("--stock", help="a real Kenwood updater, read from disk by the browser; never served")
    ap.add_argument("--keep", help="directory for the fixtures and the reference outputs")
    ap.add_argument("--shots", help="directory for screenshots")
    ap.add_argument("--timeout", type=int, default=900)
    a = ap.parse_args()
    tmp = a.keep or tempfile.mkdtemp(prefix="fvweb-test-")
    os.makedirs(tmp, exist_ok=True)
    if a.shots:
        os.makedirs(a.shots, exist_ok=True)
    work = os.path.join(tmp, "work")
    os.makedirs(work, exist_ok=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROMIUM, headless=True,
                                     args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = browser.new_page(accept_downloads=True)
        p = Page(page, a.shots)
        p.tmp = tmp
        try:
            print("[1] load")
            page.goto(a.url, wait_until="load")
            # a function expression, not a bare one: the page's CSP forbids eval, and that is the point
            page.wait_for_function("() => document.getElementById('pv-python').textContent !== '…'",
                                   timeout=180_000)
            info = {k: page.locator("#" + k).inner_text() for k in
                    ("pv-python", "pv-firmware", "pv-patchbin", "pv-hook")}
            for k, v in info.items():
                print(f"       {k:<12} {v}")
            check("CPython" in info["pv-python"], "Pyodide reports a CPython version")
            check(info["pv-firmware"].startswith("V1."), "the page names the firmware it patches")
            check(len(info["pv-patchbin"]) == 64 and len(info["pv-hook"]) == 64,
                  "both payload hashes are published on the page")
            p.shot("loaded")

            run_gate(p)

            print("\n[3] a wrong-version updater")
            p.page.set_input_files("#file", fixture(os.path.join(tmp, "otherver.exe"),
                                                    "--break", "otherver"))
            p.set(BOXES)
            page.wait_for_timeout(200)
            page.click("#go")
            page.wait_for_selector("#done:visible, #error:visible", timeout=a.timeout * 1000)
            check(page.locator("#error").is_visible(), "refused, no download offered")
            msg = page.locator("#err-msg").inner_text()
            hint = page.locator("#err-hint").inner_text()
            print(f"       message: {msg}")
            print(f"       hint   : {hint}")
            check("CA / CB differ" in msg, "the message is the tool's own")
            check("V1.10.000" in hint and "V1.11.000" in hint,
                  "the page names the version supplied and the version required")
            check(not page.locator("#done").is_visible(), "no download section")
            p.shot("wrong-version")

            print("\n[4] a good synthetic updater, end to end")
            good = fixture(os.path.join(tmp, "good.exe"))
            ref = native(good, os.path.join(tmp, "good-native.exe"), work)
            run_patch(p, good, ref, "4", a.timeout)

            print("\n[4b] the same, receive only")
            rxref = native(good, os.path.join(tmp, "good-native-rx.exe"), work, rx_only=True)
            check(rxref != ref, "receive-only is a different build from the full one")
            page.locator("#rxonly").click()
            text = run_patch(p, good, rxref, "4b", a.timeout)
            check("receive only" in text, "build record says which build it is")
            page.locator("#rxonly").click()

            print("\n[4c] the same with Sky Command")
            check(not page.locator("#sky").is_checked() and not page.locator("#sky").is_disabled(),
                  "the Sky Command option is there and is OFF by default")
            check(not page.locator("#sky-info").is_visible(), "its explanation is folded away")
            page.locator("#rxonly").click()
            page.locator("#sky").click()
            check(not page.locator("#rxonly").is_checked(), "choosing Sky Command clears receive-only")
            info = page.locator("#sky-info").inner_text()
            check("not been on a real radio" in info and "auxiliary station" in info, "the page says how far it is tested, and the rule")
            skyfix = fixture(os.path.join(tmp, "good-sky.exe"), "--manifest", os.path.join(WEB, "payload", "sky", "patch.json"))
            skyref = native(skyfix, os.path.join(tmp, "good-native-sky.exe"), work, sky=True)
            text = run_patch(p, skyfix, skyref, "4c", a.timeout)
            check("included (experimental" in text, "build record says Sky Command is in")
            p.shot("sky")
            page.locator("#rxonly").click()
            check(not page.locator("#sky").is_checked(), "choosing receive-only clears Sky Command")
            page.locator("#rxonly").click()

            if a.stock:
                print("\n[5-sky] the real Kenwood updater with Sky Command")
                page.locator("#sky").click()
                ref = native(a.stock, os.path.join(tmp, "stock-native-sky.exe"), work, sky=True)
                run_patch(p, a.stock, ref, "5s", a.timeout)
                page.locator("#sky").click()
                print("\n[5] the real Kenwood updater (read off disk by the browser, never served)")
                ref = native(a.stock, os.path.join(tmp, "stock-native.exe"), work)
                run_patch(p, a.stock, ref, "5", a.timeout)

            print("\n[6] no upload: every request the page made")
            u = urllib.parse.urlsplit(a.url)
            origin = f"{u.scheme}://{u.netloc}/"         # the page's own origin, whatever --url says
            outside, posts, bodies = [], [], []
            for r in p.requests:
                if not r["url"].startswith(origin) and not r["url"].startswith("blob:"):
                    outside.append(r)
                if r["method"] != "GET":
                    posts.append(r)
                if r["body"]:
                    bodies.append(r)
            for r in p.requests:
                print(f"       {r['method']:<5} {r['url'][:100]}")
            check(not outside, f"no request left the origin ({len(outside)} would have)")
            check(not posts, f"no request used a method other than GET ({len(posts)})")
            check(not bodies, f"no request carried a body ({len(bodies)})")
            errs = [c for c in p.console if c.startswith("error")]
            check(not errs, f"no console errors ({errs[:2]})")
        finally:
            if p.console:
                print("\nconsole:")
                for c in p.console[-25:]:
                    print("  " + c)
            browser.close()
    print("\nALL CHECKS PASSED")
    print(f"artifacts in {tmp}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as e:
        print(f"\nFAILED: {e}")
        sys.exit(1)
