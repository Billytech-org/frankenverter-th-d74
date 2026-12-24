#!/usr/bin/env python3
"""Drive the wizard's step 7 (channels import, docs/CHANNELS_IMPORT.md) in headless Chromium.

    web/tests/test_channels_browser.py [--url http://127.0.0.1:8787/index.html]

Needs `web/serve.py` running and web/payload/ + web/vendor/ filled, like test_wizard_browser.py. Uses the made-up
sample files in web/tests/channels/ and a synthetic backup (tests/fakeradio.py). No radio port is opened.
Checks: the three Anytone files are recognised; rows show the Frank route; analogue rows are off until asked for;
moving a row reorders the channel numbers; the .d74 comes back, keeps its length, and holds the channels.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import tempfile

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "py"))
from test_wizard_browser import CHROMIUM, check, pick_backup, poll  # noqa: E402
import fakeradio  # noqa: E402
import fvchan  # noqa: E402

SAMPLES = os.path.join(HERE, "channels")


def rows(page):
    return [[td.inner_text() for td in tr.locator("td").all()] for tr in page.locator("#c-rows tr").all()]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", default="http://127.0.0.1:8787/index.html")
    a = ap.parse_args()
    work = tempfile.mkdtemp(prefix="fvchan-")
    backup = os.path.join(work, "prefrank.d74")
    with open(backup, "wb") as fh:
        fh.write(fakeradio.d74("prefrank"))
    files = [os.path.join(SAMPLES, n) for n in ("Channel.CSV", "TalkGroups.CSV", "Zone.CSV")]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROMIUM, headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = browser.new_context(accept_downloads=True).new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(a.url, wait_until="load")
        print("[1] files")
        page.set_input_files("#c-files", files)
        poll(page, lambda: page.locator("#c-rows tr").count() > 0)
        rep = page.locator("#c-report").inner_text()
        check("Anytone channels" in rep and "Anytone talk groups" in rep and "Anytone zones" in rep, "three files recognised")
        r = rows(page)
        check(len(r) == 7, f"7 rows ({len(r)})")
        check(r[0][6] == "TG91 / DMR1C1", f"route of row 1: {r[0][6]!r}")
        check(any("cross-band" in x[9] for x in r), "cross-band row refused with a note")
        fm = page.locator("#c-rows tr").nth(3).locator("input[type=checkbox]")
        check(r[3][5] in ("FM", "NFM") and not fm.is_checked() and not fm.is_disabled(), "analogue row imported, unticked")
        check(r[0][1] == "500", f"first channel is 500, the Frank block ({r[0][1]!r})")
        check("500-999" in page.locator("#c-block").inner_text() and "never touched" in page.locator("#c-block").inner_text(),
              "page says what happens to channels 500-999")
        gn = page.locator("#c-gnames tr")
        check(gn.count() >= 1 and "Group Name" in page.locator("#st-7").inner_text(),
              f"group names table: {gn.count()} used groups")
        g0 = int(gn.nth(0).locator("td").nth(0).inner_text())
        gn.nth(0).locator("input").fill("Edited näme 1234")
        gn.nth(0).locator("input").dispatch_event("change")
        poll(page, lambda: page.locator("#c-gnames tr").nth(0).locator("input").input_value() == "Edited name 1234")
        check("cannot show" in page.locator("#c-gnames tr").nth(0).inner_text(), "a character the radio cannot show: mapped, warned")
        check("coming" in page.locator("#c-usb-note").inner_text() and page.locator("#st-7 button:has-text('Write over USB')").count() == 0,
              "no channel Write over USB, one-line 'coming' note")
        fm.check()
        poll(page, lambda: rows(page)[3][1] != "")
        check(rows(page)[3][1] != "", "ticking the FM row gives it a number")
        fm.uncheck()
        poll(page, lambda: rows(page)[3][1] == "")
        first = r[0][1]
        print("[2] order")
        page.locator("#c-rows tr").nth(0).locator("button[aria-label='move down']").click()
        poll(page, lambda: rows(page)[0][2] != r[0][2])
        r2 = rows(page)
        check(r2[1][2] == r[0][2] and r2[0][1] == first, "row moved down, numbers follow the order")
        print("[3] .d74")
        check(page.locator("#c-make").is_disabled(), "Make waits for a backup")
        pick_backup(page, backup)
        poll(page, lambda: not page.locator("#c-make").is_disabled())
        with page.expect_download() as dl:
            page.click("#c-make")
            poll(page, lambda: page.locator("#c-done").is_visible())
            page.click("#c-dl")
        out = open(dl.value.path(), "rb").read()
        base = open(backup, "rb").read()
        check(len(out) == len(base), "same length as the backup")
        H = fvchan.HEADER_LEN
        span = lambda b, n: b[H + fvchan.record_offset(n):H + fvchan.record_offset(n) + fvchan.RECORD_LEN] + \
            b[H + fvchan.flag_offset(n):H + fvchan.flag_offset(n) + fvchan.FLAG_LEN]
        placed = [n for n in range(fvchan.CHANNEL_COUNT) if span(out, n) != span(base, n)]
        check(placed == [500, 501, 502], f"three channels written at 500-502, nothing else ({placed})")
        got = {fvchan.read_channel(out, n)["name"]: fvchan.read_channel(out, n) for n in placed}
        check(got["N0PFXX Parrot"]["ur"] == "P9990" and got["N0PFXX Parrot"]["rpt2"] == "FRANK  G", "Parrot route in the file")
        check(fvchan.read_group_name(out, g0) == "Edited name 1234", f"group {g0}'s edited name in the file "
              f"({fvchan.read_group_name(out, g0)!r})")
        others = [g for g in range(32) if g != g0 and g not in [int(page.locator("#c-gnames tr").nth(i).locator("td").nth(0)
                  .inner_text()) for i in range(page.locator("#c-gnames tr").count())]]
        gs = lambda b, g: b[0x14900 + 16 * g:0x14910 + 16 * g]
        check(all(gs(out, g) == gs(base, g) for g in others), "other group name slots (and Weather) unchanged")
        check(not errors, f"no page errors {errors}")
        browser.close()
    print("ALL CHANNELS CHECKS PASS")


if __name__ == "__main__":
    main()
