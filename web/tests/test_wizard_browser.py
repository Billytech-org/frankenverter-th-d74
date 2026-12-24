#!/usr/bin/env python3
"""Drive the install wizard (docs/WIZARD.md, W3) through every step in headless Chromium.

    web/tests/test_wizard_browser.py [--url http://127.0.0.1:8787/index.html] [--shots DIR] [--work DIR]

Needs `web/serve.py` running (it sends the page's strict CSP) and web/payload/ filled. Chromium is /usr/bin/chromium.
Everything is synthetic: the backups are tests/fakeradio.py d74() files (N0CALL, DMR 3112345, NXDN 1234), the
firmware is web/tests/make_fixture.py's synthetic updater, the radio is test_radio_browser.py's mock navigator.serial
answering from tests/fakeradio.py. Nothing real is read, and no file a run writes is kept unless --work names a place.

Checked:
  1 step 1's in-page checks (call-sign shape, id ranges, the NXDN id that is a DMR id cut short, fvfav's limits,
    eight favourites at most) and the RadioID check (a file that says the id is someone else's blocks step 6);
  2 "Fill from my radio" fills step 1 over the W2 read path, sending reads only;
  3 THE BACKUP GATE: with four waivers and a firmware file the Patch button stays off with no backup, with a file
    of the wrong size, with a wrong header, after a good backup is replaced by a bad one; on only with a checked one;
    and it stays off with a backup but without the waivers or the firmware;
  4 step 6's settings file: downloaded through the browser, decoded on the host with the radio-side decoders to
    exactly the entered values, byte diff against the backup inside the written fields only;
  5 step 8's sheet carries the ids and the offset warning;
  6 no request leaves the origin, every request is a GET without a body, nothing is stored (cookies, local and
    session storage, IndexedDB), no console errors;
  7 a browser without WebSerial: "Fill from my radio" is off and says why, the settings file still works.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import fakeradio  # noqa: E402
import frankcfg  # noqa: E402
import fvd74  # noqa: E402
import fvfav  # noqa: E402
import fvmenu  # noqa: E402
import fvread  # noqa: E402
from test_radio_browser import MOCK, replies  # noqa: E402

CHROMIUM = "/usr/bin/chromium"
CALL, DMR, NXDN = "N0CALL", 3112345, 1234                          # synthetic, never real ids
FAVS = [("DMR", "3100", "USA"), ("YSF", "2", ""), ("P25", "10200", "NA"), ("NXDN", "65000", "WW")]
fails, checks = [], [0]


def check(cond, what):
    checks[0] += 1
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        fails.append(what)


def poll(page, cond, timeout=180_000, step=200):
    """Wait for a Python predicate on the page. The page's CSP forbids eval, so wait_for_function cannot be used."""
    for _ in range(int(timeout / step)):
        if cond():
            return True
        page.wait_for_timeout(step)
    return cond()


def go_enabled(page):
    return not page.locator("#go").is_disabled()


def set_waivers(page, on):
    for b in ("w1", "w2", "w3", "w4"):
        el = page.locator("#" + b)
        if el.is_checked() != on:
            el.click()


def pick_backup(page, path):
    page.set_input_files("#b-file", path)
    poll(page, lambda: page.locator("#b-report").is_visible() or page.locator("#b-error").is_visible())
    page.wait_for_timeout(100)


def fill_details(page, favs=FAVS):
    page.fill("#d-call", CALL)
    page.fill("#d-memo", "")
    page.fill("#d-dmr", str(DMR))
    page.fill("#d-p25", "")
    page.fill("#d-nxdn", str(NXDN))
    page.select_option("#d-slot", "2")
    page.fill("#d-cc", "1")
    page.select_option("#d-entry", "")
    while page.locator("#d-favs tr").count():
        page.locator("#d-favs tr button.x").first.click()
    for i, (m, v, l) in enumerate(favs):
        page.click("#d-fav-add")
        row = page.locator("#d-favs tr").nth(i)
        row.locator("select").select_option(m)
        row.locator("input.fv").fill(v)
        row.locator("input.fl").fill(l)
    page.wait_for_timeout(100)


def errors(page):
    return [x.strip() for x in page.locator("#d-errors li.bad").all_inner_texts()]


def make_file(page, where, label):
    page.click("#f-make")
    poll(page, lambda: page.locator("#f-done").is_visible() or page.locator("#f-error").is_visible())
    if page.locator("#f-error").is_visible():
        check(False, f"{label}: settings file refused: {page.locator('#f-err-msg').inner_text()}")
        return None, None
    with page.expect_download() as d:
        page.click("#f-dl")
    dl = d.value
    path = os.path.join(where, f"{label}-{dl.suggested_filename}")
    dl.save_as(path)
    with open(path, "rb") as f:
        return f.read(), dl.suggested_filename


def allowed(old, entry):
    """File offsets the edit may touch (tests/test_fvd74.py's rule): the fields, the blocks' check / derived bytes,
    whole blocks that were blank or bad, and the favourites block."""
    H, s = fvd74.HDR, old[fvd74.HDR:]
    r = lambda a, n: set(range(a, a + n))                                         # noqa: E731
    a = r(fvmenu.MYCALL_SEL, 1) | r(fvmenu.MYCALL_OFF + 12 * entry, 12) | r(fvfav.OFF, fvfav.LEN)
    V1, EXT = fvmenu.FRANK_V1, fvmenu.FRANK_EXT
    p = frankcfg.parse(s[V1:V1 + 16])
    a |= (r(V1 + 3, 2) | r(V1 + 8, 4) | r(V1 + 15, 1)) if p and p["check_ok"] else r(V1, 16)
    a |= (r(EXT + 1, 2) | r(EXT + 8, 4) | r(EXT + 16, 2) | r(EXT + 79, 1)) if frankcfg.ext_ok(s[EXT:EXT + 80]) \
        else r(EXT, 80)
    return {H + x for x in a}


def verify_file(new, old, label, nxdn=NXDN, favs=FAVS):
    s = new[fvd74.HDR:]
    sel, ents = fvmenu.mycall_decode(s[fvmenu.MYCALL_SEL:fvmenu.MYCALL_SEL + 73])
    v1 = frankcfg.parse(s[fvmenu.FRANK_V1:fvmenu.FRANK_V1 + 16])
    ext = s[fvmenu.FRANK_EXT:fvmenu.FRANK_EXT + 80]
    e = frankcfg.parse_ext(ext)
    got = (ents[sel][0], v1["id"], v1["slot"], v1["rx"], v1["tx"], v1["check_ok"], frankcfg.ext_ok(ext),
           e["p25_id"], e["nxdn_id"], e["cc"],
           [(f.mode, f.dest(), f.label) for f in fvfav.decode(s[fvfav.OFF:fvfav.OFF + fvfav.LEN])])
    want = (CALL, DMR, 2, True, True, True, True, 0, nxdn, 1, list(favs))
    print(f"       decoded: {got}")
    check(got == want, f"{label}: the downloaded file decodes to exactly the entered values")
    diff = {i for i in range(len(old)) if old[i] != new[i]}
    extra = sorted(diff - allowed(old, sel))
    check(len(new) == len(old) and not extra and old[:fvd74.HDR] == new[:fvd74.HDR],
          f"{label}: {len(diff)} bytes differ from the backup, all inside the written fields {extra[:4]}")


def shoot(page, shots, name, sel):
    if not shots:
        return
    p = os.path.join(shots, f"wizard_{name}.png")
    page.locator(sel).screenshot(path=p)
    print(f"       screenshot {p}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", default="http://127.0.0.1:8787/index.html")
    ap.add_argument("--shots", help="directory for the step screenshots (light and dark)")
    ap.add_argument("--work", help="directory for the synthetic files (default: a temporary one, deleted)")
    a = ap.parse_args()
    work = a.work or tempfile.mkdtemp(prefix="fvwiz-test-")
    os.makedirs(work, exist_ok=True)
    if a.shots:
        os.makedirs(a.shots, exist_ok=True)
    f = {}
    for k in ("prefrank", "full", "foreign"):
        f[k] = os.path.join(work, f"{k}.d74")
        with open(f[k], "wb") as fh:
            fh.write(fakeradio.d74(k))
    good = fakeradio.d74("prefrank")
    with open(os.path.join(work, "short.d74"), "wb") as fh:
        fh.write(good[:-1])
    with open(os.path.join(work, "header.d74"), "wb") as fh:
        fh.write(b"TH-D75" + good[6:])
    with open(os.path.join(work, "notes.txt"), "wb") as fh:
        fh.write(b"not a backup\n")
    fw = os.path.join(work, "updater.exe")
    r = subprocess.run([sys.executable, os.path.join(HERE, "make_fixture.py"), fw], capture_output=True, text=True)
    if r.returncode:
        print("make_fixture failed: " + r.stdout + r.stderr)
        return 1
    ok_csv = os.path.join(work, "user.csv")
    with open(ok_csv, "w") as fh:
        fh.write("RADIO_ID,CALLSIGN,FIRST_NAME,LAST_NAME,CITY,STATE,COUNTRY\n"
                 f"{DMR},{CALL},Test,Fixture,Nowhere,,United States\n3112346,N0CALX,Other,Fixture,,,United States\n")
    nx_csv = os.path.join(work, "NXDN.csv")
    with open(nx_csv, "w") as fh:
        fh.write(f"RADIO_ID,CALLSIGN,FIRST_NAME\n{NXDN},{CALL},Test\n")
    bad_csv = os.path.join(work, "DMRIds.dat")
    with open(bad_csv, "w") as fh:
        fh.write(f"{DMR}\tN0CALX\tSomeone Else\n")

    reps = {k: replies(k) for k in ("full",)}
    origin = "{0.scheme}://{0.netloc}/".format(urllib.parse.urlsplit(a.url))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROMIUM, headless=True,
                                     args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = browser.new_context(accept_downloads=True, color_scheme="light", viewport={"width": 1000, "height": 900})
        ctx.add_init_script(script=MOCK)
        page = ctx.new_page()
        requests, console = [], []
        page.on("request", lambda q: requests.append((q.method, q.url, bool(q.post_data))))
        page.on("console", lambda m: console.append(f"{m.type}: {m.text}"))
        page.on("pageerror", lambda e: console.append(f"error: {e}"))
        page.on("worker", lambda w: w.on("console", lambda m: console.append(f"worker {m.type}: {m.text}")))
        try:
            print("[1] load")
            page.goto(a.url, wait_until="load")
            check(page.locator("nav#steps li").count() == 9, "the step list names nine steps")
            for s in ("st-1", "st-2", "st-3", "s-need", "s-waivers", "s-file", "s-run", "s-after", "st-4", "st-5",
                      "st-6", "st-7", "st-8", "s-radio"):
                check(page.locator("#" + s).count() == 1, f"section #{s} is on the page")
            check(page.locator("#go").is_disabled() and page.locator("#f-make").is_disabled(),
                  "Patch and Make my settings file are off at the start")
            poll(page, lambda: page.locator("#pv-python").inner_text() != "…")
            check("CPython" in page.locator("#pv-python").inner_text(), "the patch tools loaded")
            shoot(page, a.shots, "light_0_steps", "nav#steps")

            print("\n[2] step 1: the in-page checks")
            page.fill("#d-call", "")
            page.fill("#d-dmr", "")
            page.wait_for_timeout(100)
            e = errors(page)
            check(any("Call sign: needed" in x for x in e) and any("DMR id: needed" in x for x in e),
                  "empty: call sign and DMR id are asked for")
            check(page.locator("#d-ok").is_hidden(), "empty: not ready")
            fill_details(page)
            check(errors(page) == [] and page.locator("#d-ok").is_visible(), "the synthetic details are accepted")
            print(f"       {page.locator('#d-ok').inner_text()}")
            for field, value, says in (("#d-call", "N0CALL!", "only A-Z"), ("#d-call", "ABCDEF", "does not look like"),
                                       ("#d-dmr", "0", "1 to 16777215"),
                                       ("#d-dmr", "16777216", "1 to 16777215"), ("#d-p25", "99999999", "P25 id"),
                                       ("#d-nxdn", "65536", "1 to 65535"),
                                       ("#d-nxdn", str(DMR & 0xFFFF), "cut to 16 bits"), ("#d-cc", "16", "0 to 15"),
                                       ("#d-memo", "a\u00e9", "Memo")):
                old = page.locator(field).input_value()
                page.fill(field, value)
                page.wait_for_timeout(60)
                e = errors(page)
                check(any(says in x for x in e) and page.locator(field).evaluate("el => el.classList.contains('bad')"),
                      f"{field[1:]} = {value!r} is refused ({says})")
                page.fill(field, old)
            for field, value, n in (("#d-call", "N0CALLXYZ", 8), ("#d-memo", "TOOLONG", 4)):
                old = page.locator(field).input_value()
                page.fill(field, value)
                check(page.locator(field).input_value() == value[:n], f"{field[1:]} takes {n} characters at most")
                page.fill(field, old)
            row = page.locator("#d-favs tr").nth(1)
            for m, v, says in (("YSF", "100", "DG-ID from 0 to 99"), ("P25", "65536", "from 1 to 65535"),
                               ("M17", "M17!", "1-8 characters"), ("DMR", "0", "talkgroup from 1")):
                row.locator("select").select_option(m)
                row.locator("input.fv").fill(v)
                page.wait_for_timeout(60)
                check(any(says in x for x in errors(page)), f"favourite {m} {v!r} is refused ({says})")
            row.locator("select").select_option("YSF")
            row.locator("input.fv").fill("2")
            row.locator("input.fl").fill("ELEVENCHARS")
            page.wait_for_timeout(60)
            check(any("label is at most 10" in x for x in errors(page)), "an 11-character label is refused")
            row.locator("input.fl").fill("")
            page.locator("#d-favs tr").nth(2).locator("select").select_option("DMR")
            page.locator("#d-favs tr").nth(2).locator("input.fv").fill("3100")
            page.locator("#d-favs tr").nth(2).locator("input.fl").fill("USA")
            page.wait_for_timeout(60)
            check(any("repeats favourite 1" in x for x in errors(page)), "a repeated favourite is refused")
            fill_details(page)
            for i in range(4, 8):
                page.click("#d-fav-add")
                page.locator("#d-favs tr").nth(i).locator("input.fv").fill(str(91 + i))
            page.wait_for_timeout(60)
            check(page.locator("#d-favs tr").count() == 8 and page.locator("#d-fav-add").is_disabled(),
                  "eight favourites, and Add is off (fvfav's limit)")
            fill_details(page)
            page.fill("#d-nxdn", "")
            page.wait_for_timeout(60)
            check(errors(page) == [] and any("NXDN id: none given" in x for x in
                                             page.locator("#d-errors li").all_inner_texts()),
                  "no NXDN id: allowed, with the warning (never derived)")
            fill_details(page)
            shoot(page, a.shots, "light_1_details", "#st-1")

            print("\n[3] step 1: the RadioID check (idcheck.py's rule)")
            page.set_input_files("#d-radioid", [ok_csv, nx_csv])
            page.wait_for_timeout(300)
            ids = page.locator("#d-idcheck li.ok").all_inner_texts()
            print("       " + " | ".join(ids))
            check(len(ids) == 2 and "DMR 3112345 belongs to N0CALL" in ids[0] and "NXDN 1234 belongs to N0CALL" in ids[1],
                  "user.csv + NXDN.csv: both ids belong to N0CALL")
            check(errors(page) == [], "and step 1 stays ready")
            page.set_input_files("#d-radioid", [bad_csv])
            page.wait_for_timeout(300)
            check(any("belongs to N0CALX" in x for x in errors(page)) and page.locator("#d-ok").is_hidden(),
                  "a registry that gives the DMR id to someone else blocks step 1")
            shoot(page, a.shots, "light_1b_idcheck_bad", "#st-1")
            page.set_input_files("#d-radioid", [])
            page.wait_for_timeout(200)
            check(errors(page) == [], "removing the file clears it")

            print("\n[4] step 1: fill from my radio (the W2 read path, mock radio 'full')")
            page.evaluate("(c) => { window.__FV_MOCK = c; window.__FV_SENT.length = 0; window.__FV_LOG.length = 0; }",
                          {"mode": "answer", "replies": reps["full"]})
            page.click("#d-fill")
            poll(page, lambda: "Nothing was written" in page.locator("#d-fill-state").inner_text()
                 or ":" in page.locator("#d-fill-state").inner_text()[:40], timeout=150_000)
            print(f"       {page.locator('#d-fill-state').inner_text()}")
            vals = [page.locator(x).input_value() for x in ("#d-call", "#d-memo", "#d-entry", "#d-dmr", "#d-p25",
                                                            "#d-nxdn", "#d-slot")]
            favs = [(r.locator("select").input_value(), r.locator("input.fv").input_value(),
                     r.locator("input.fl").input_value()) for r in page.locator("#d-favs tr").all()]
            print(f"       {vals} {favs}")
            check(vals == ["N0CALL", "D74", "2", "3112345", "", "12345", "1"],
                  "filled: N0CALL /D74, entry 2, DMR 3112345, no P25 id, NXDN 12345 (its own), slot 1")
            check(favs == [("DMR", "3100", "USA"), ("YSF", "21", ""), ("M17", "M17-USA", "")], "filled: three favourites")
            sent = page.evaluate("() => window.__FV_SENT.slice()")
            check(sent and all(fvread.allowed(c) for c in sent) and not any(c.startswith("FK P") for c in sent),
                  f"fill sent {len(sent)} commands, all reads")
            check(page.locator("#rp-connect").is_enabled() and page.locator("#d-fill").is_enabled(),
                  "both read buttons are back on")
            fill_details(page)

            print("\n[5] THE BACKUP GATE (Patch needs four waivers, a firmware file AND a checked backup)")
            page.set_input_files("#file", fw)
            set_waivers(page, True)
            page.wait_for_timeout(150)
            check(not go_enabled(page), "four waivers + firmware, no backup -> Patch OFF")
            check("a checked backup of your radio" in page.locator("#gate-list").inner_text(),
                  "the gate line names the backup")
            for name, says in (("short.d74", "327,935 bytes"), ("header.d74", "does not start with TH-D74"),
                               ("notes.txt", "13 bytes"), ("foreign.d74", None)):
                pick_backup(page, os.path.join(work, name))
                if says:
                    msg = page.locator("#b-err-msg").inner_text()
                    check(page.locator("#b-error").is_visible() and says in msg, f"{name}: refused ({msg[:70]})")
                    check(not go_enabled(page), f"{name}: Patch OFF")
                else:
                    notes = " ".join(page.locator("#b-notes li").all_inner_texts())
                    check("in use by something else" in notes, f"{name}: picked, and the page says it cannot take "
                                                               "the settings")
            shoot(page, a.shots, "light_2b_backup_refused", "#st-2")
            pick_backup(page, f["prefrank"])
            check(page.locator("#b-report").is_visible() and page.locator("#b-error").is_hidden(), "prefrank: checked")
            check(go_enabled(page), "four waivers + firmware + checked backup -> Patch ON")
            check("before Frank was installed" in page.locator("#b-frank").inner_text(),
                  "the report says the backup has no Frank settings")
            check("N0CALX /OLD" in page.locator("#b-610").inner_text(), "the report shows Menu 610's entry in use")
            pick_backup(page, os.path.join(work, "short.d74"))
            check(not go_enabled(page), "a good backup replaced by a bad one -> Patch OFF again")
            page.set_input_files("#b-file", [])
            page.wait_for_timeout(200)
            check(not go_enabled(page), "backup removed -> Patch OFF")
            pick_backup(page, f["full"])
            check(go_enabled(page), "a checked backup again -> Patch ON")
            check("3 saved" in page.locator("#b-fav-note").inner_text() and "valid" in page.locator("#b-frank").inner_text(),
                  "the full backup's report: Frank blocks valid, three favourites")
            for one in ("w1", "w2", "w3", "w4"):
                page.locator("#" + one).click()
                page.wait_for_timeout(60)
                check(not go_enabled(page), f"backup + firmware, {one} unticked -> Patch OFF")
                page.locator("#" + one).click()
            page.evaluate("() => { const f = document.getElementById('file'); f.value = ''; "
                          "f.dispatchEvent(new Event('change')); }")
            page.wait_for_timeout(100)
            check(not go_enabled(page), "backup + four waivers, no firmware -> Patch OFF")
            page.set_input_files("#file", fw)
            page.wait_for_timeout(100)
            check(go_enabled(page), "four waivers + backup + firmware -> Patch ON")
            shoot(page, a.shots, "light_3_gate", "#s-run")
            set_waivers(page, False)
            pick_backup(page, f["prefrank"])
            shoot(page, a.shots, "light_2_backup", "#st-2")
            page.click("#b-use")
            page.wait_for_timeout(100)
            check(page.locator("#d-call").input_value() == CALL, "Fill step 1 from the backup keeps what is typed")

            print("\n[6] step 6: the settings file (fallback, every browser)")
            check(page.locator("#u-write").is_enabled(), "Write over USB is offered once step 1 is complete (W4)")
            check(page.locator("#f-make").is_enabled(), "Make my settings file is on (details + backup)")
            new, name = make_file(page, work, "prefrank")
            if new:
                print(f"       {name}: {page.locator('#f-summary').inner_text()}")
                check(re.fullmatch(r"\d{8}_\d{6}\.d74", name) is not None, f"named like the radio's own saves: {name}")
                verify_file(new, good, "prefrank")
                check(fvd74.inspect(new)["v1"] == "valid", "the new file passes step 2's own check")
                shown = page.locator("#f-back").inner_text()
                check("N0CALL" in shown and "3112345" in shown and "1234" in shown and "on / on" in shown,
                      "the page shows the values read back from the new file")
            shoot(page, a.shots, "light_6_file", "#st-6")
            page.fill("#d-nxdn", "4321")
            page.wait_for_timeout(100)
            check(page.locator("#f-done").is_hidden(), "changing step 1 withdraws the old file")
            page.fill("#d-nxdn", str(NXDN))
            pick_backup(page, f["full"])
            new, name = make_file(page, work, "full")
            if new:
                with open(f["full"], "rb") as fh:
                    verify_file(new, fh.read(), "full (Frank blocks already there)")

            print("\n[7] step 8: the hotspot sheet")
            sheet = page.locator("#h-sheet").inner_text()
            for want in ("[General] Callsign=N0CALL", "[General] Id=3112345", "[NXDN] Id=1234", "[DMR] ColorCode=1",
                         "P25 Startup Host\t10200", "NXDN Startup Host\t65000", "RXOffset=0", "for your radio",
                         "large offset"):
                check(want in sheet, f"the sheet carries {want!r}")
            check(str(DMR & 0xFFFF) not in sheet, "the sheet never shows the DMR id cut to 16 bits")
            check(page.locator("#h-print").is_enabled(), "Print this sheet is there")
            shoot(page, a.shots, "light_7_sheet", "#st-8")
            for s in ("st-4", "st-5"):
                shoot(page, a.shots, f"light_{s[-1]}_{'reset' if s == 'st-4' else 'restore'}", "#" + s)
            set_waivers(page, True)
            page.wait_for_timeout(100)
            shoot(page, a.shots, "light_3_waivers", "#s-waivers")

            print("\n[8] no upload, nothing stored, no console errors")
            for meth, url, body in requests:
                print(f"       {meth:<5} {url[:100]}")
            check(all(u.startswith(origin) or u.startswith("blob:") for _, u, _ in requests), "no request left the origin")
            check(all(m == "GET" and not b for m, _, b in requests), "every request is a GET without a body")
            stored = page.evaluate("""async () => ({ cookie: document.cookie, local: localStorage.length,
                session: sessionStorage.length, idb: indexedDB.databases ? (await indexedDB.databases()).length : 0 })""")
            check(stored == {"cookie": "", "local": 0, "session": 0, "idb": 0}, f"nothing stored in the browser {stored}")
            errs = [c for c in console if c.startswith("error") or c.startswith("worker error")]
            check(not errs, f"no console errors {errs[:2]}")
            ctx.close()

            if a.shots:
                print("\n[9] the same steps on a dark-scheme browser, for the screenshots")
                dctx = browser.new_context(accept_downloads=True, color_scheme="dark",
                                           viewport={"width": 1000, "height": 900})
                dctx.add_init_script(script=MOCK)
                dp = dctx.new_page()
                dp.goto(a.url, wait_until="load")
                fill_details(dp)
                shoot(dp, a.shots, "dark_0_steps", "nav#steps")
                shoot(dp, a.shots, "dark_1_details", "#st-1")
                pick_backup(dp, f["prefrank"])
                shoot(dp, a.shots, "dark_2_backup", "#st-2")
                poll(dp, lambda: dp.locator("#pv-python").inner_text() != "…")
                dp.set_input_files("#file", fw)
                set_waivers(dp, True)
                dp.wait_for_timeout(100)
                shoot(dp, a.shots, "dark_3_gate", "#s-run")
                shoot(dp, a.shots, "dark_3_waivers", "#s-waivers")
                shoot(dp, a.shots, "dark_4_reset", "#st-4")
                shoot(dp, a.shots, "dark_5_restore", "#st-5")
                make_file(dp, work, "dark")
                shoot(dp, a.shots, "dark_6_file", "#st-6")
                shoot(dp, a.shots, "dark_7_sheet", "#st-8")
                dctx.close()

            print("\n[10] a browser without WebSerial (Firefox, Safari): the file route still works")
            ctx2 = browser.new_context(accept_downloads=True)
            ctx2.add_init_script(script="window.__FV_NO_SERIAL = true;" + MOCK)
            p2 = ctx2.new_page()
            p2.goto(a.url, wait_until="load")
            check(p2.evaluate("() => 'serial' in navigator") is False, "navigator.serial really is gone")
            check(p2.locator("#d-fill").is_disabled() and "Chrome or Edge" in p2.locator("#d-fill-state").inner_text(),
                  "Fill from my radio is off and says why")
            fill_details(p2, favs=[])
            check(p2.locator("#u-write").is_disabled() and "WebSerial" in p2.locator("#u-gate").inner_text(),
                  "Write over USB is off without WebSerial and says why")
            pick_backup(p2, f["prefrank"])
            new, name = make_file(p2, work, "noserial")
            if new:
                verify_file(new, good, "no WebSerial", favs=[])
                check(new[fvd74.HDR + fvfav.OFF:fvd74.HDR + fvfav.OFF + fvfav.LEN] == b"\xff" * fvfav.LEN,
                      "no favourite rows: the backup's favourites block is left as it was")
            ctx2.close()
        finally:
            if console:
                print("\nconsole:")
                for c in console[-20:]:
                    print("  " + c)
            browser.close()
            if not a.work:
                shutil.rmtree(work, ignore_errors=True)
    print(f"\n{checks[0] - len(fails)}/{checks[0]} checks passed")
    if fails:
        print("FAILED:\n  " + "\n  ".join(fails))
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
