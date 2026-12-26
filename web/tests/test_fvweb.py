#!/usr/bin/env python3
"""Tests for the web patcher's chain, under native CPython, against synthetic fixtures only.

    python3 -m pytest web/tests/test_fvweb.py -v        (or run this file directly)

No Kenwood firmware is read, written or needed: `make_fixture.py` builds a TH-D74-shaped updater that
satisfies the real check formulas and the real ARM manifest. Every test here is about **what the tools
refuse and what they say when they refuse it**, because a silent or vague failure is the thing that
bricks a radio.

The fixtures are built once per session and reused; a full build is a few seconds.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(WEB, "py"))

import fvweb  # noqa: E402

PAYLOAD = os.path.join(WEB, "payload")
TOOLS = os.path.join(PAYLOAD, "tools")

pytestmark = pytest.mark.skipif(
    not os.path.isfile(os.path.join(PAYLOAD, "patch.json")),
    reason="web/payload/ is empty; run web/tools/sync-payload.sh")


@pytest.fixture(scope="session")
def work():
    d = tempfile.mkdtemp(prefix="fvweb-test-")
    fvweb.setup(TOOLS, PAYLOAD, os.path.join(d, "work"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


_cache = {}


def fixture(work, *flags):
    key = flags
    if key not in _cache:
        name = ("good" if not flags else "-".join(os.path.basename(os.path.dirname(f)) + "-manifest" if os.sep in f else f for f in flags).replace("--", ""))
        path = os.path.join(work, f"{name}.exe")
        r = subprocess.run([sys.executable, os.path.join(HERE, "make_fixture.py"), path] + list(flags),
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        with open(path, "rb") as f:
            _cache[key] = f.read()
    return _cache[key]


def refusal(work, *flags):
    with pytest.raises(fvweb.Refused) as e:
        fvweb.patch(fixture(work, *flags))
    return e.value


# ------------------------------------------------------------------------------- it works at all

def test_patches_a_good_fixture(work):
    r = fvweb.patch(fixture(work))
    assert r["ok"] and len(r["exe"]) > 1_000_000
    assert r["version"].startswith("V1.")
    assert r["sha256"] == hashlib.sha256(r["exe"]).hexdigest()


def test_is_reproducible(work):
    a = fvweb.patch(fixture(work))
    b = fvweb.patch(fixture(work))
    assert a["sha256"] == b["sha256"], "two runs on the same input must give the same bytes"


def test_rx_only_differs_from_full(work):
    full = fvweb.patch(fixture(work))
    rx = fvweb.patch(fixture(work), rx_only=True)
    assert rx["sha256"] != full["sha256"]
    assert "transmit stubs stock" in rx["log"]
    assert "transmit stubs FRANK" in full["log"]


def test_output_is_the_same_length_as_the_input(work):
    """Kenwood's own updater is overwritten in place: every line keeps its length."""
    src = fixture(work)
    assert len(fvweb.patch(src)["exe"]) == len(src)


def test_work_directory_keeps_no_firmware(work):
    fvweb.patch(fixture(work))
    left = sorted(os.listdir(fvweb.WORK))
    assert "stock.exe" not in left and "fw.bin" not in left and "seg2.stock.bin" not in left
    fvweb.js_cleanup()
    assert os.listdir(fvweb.WORK) == []


# ---------------------------------------------------------------------- it refuses, and says why

def test_not_an_updater_at_all(work):
    e = refusal(work, "--break", "noresource")
    assert "not a TH-D74 firmware updater" in e.message
    assert "TH-D74_Vxxx_e.exe" in e.hint        # tells them what to look for instead


def test_empty_file(work):
    with pytest.raises(fvweb.Refused) as e:
        fvweb.patch(b"")
    assert "not a TH-D74 firmware updater" in e.value.message


def test_a_png_is_not_an_updater(work):
    with pytest.raises(fvweb.Refused) as e:
        fvweb.patch(b"\x89PNG\r\n\x1a\n" + b"\x00" * 4096)
    assert "not a TH-D74 firmware updater" in e.value.message


def test_wrong_version_names_both_versions(work):
    e = refusal(work, "--break", "otherver")
    assert "CA / CB differ" in e.message                 # the tool's own words
    assert "V1.10.000" in e.hint and "V1.11.000" in e.hint
    assert "no download" in e.hint
    assert "refuses rather than guessing" in e.hint


def test_right_sums_wrong_version_text(work):
    e = refusal(work, "--break", "version")
    assert "version text" in e.message and "V1.10.000" in e.message


def test_a_changed_patch_site(work):
    e = refusal(work, "--break", "sites")
    assert e.stage == "armpatch" and "stock bytes differ" in e.message
    assert "0x" in e.message                              # it names the address


def test_code_space_not_free(work):
    e = refusal(work, "--break", "codespace")
    assert "not 0xFF" in e.message


def test_dsp_module_window_not_zero(work):
    e = refusal(work, "--break", "nonzero")
    assert e.stage == "fvseg" and "non-zero stock bytes" in e.message


def test_a_segment_below_flash_0x200000(work):
    e = refusal(work, "--break", "lowseg")
    assert "below flash 0x200000" in e.message


def test_no_dsp_segment(work):
    e = refusal(work, "--break", "nodsp")
    assert "no segment at 0x60E00000" in e.message and "DSP" in e.message


@pytest.mark.parametrize("what,says", [
    ("fc", "stock FC is not CB(FIRMWARE) + CA(IMAGE) + CA(DSP)"),
    ("chk", "stock check-byte record is not FC"),
    ("dspsum", "stock DSP CB/CA is not the word sum"),
    ("fwsum", "stock FIRMWARE CA / CB do not follow the word-sum rule"),
])
def test_check_formulas_are_enforced_on_the_input(work, what, says):
    """A file whose own checksums do not follow V1.11's rules is refused, not guessed at."""
    assert says in refusal(work, "--break", what).message


def test_a_refusal_carries_no_download(work):
    e = refusal(work, "--break", "otherver")
    assert e.as_dict()["ok"] is False
    assert os.listdir(fvweb.WORK) == [] or "TH-D74_FRANK.exe" not in os.listdir(fvweb.WORK)


# --------------------------------------------------------------------------------- the record

SKY = os.path.join(PAYLOAD, "sky", "patch.json")
sky_only = pytest.mark.skipif(not os.path.isfile(SKY), reason="no payload/sky/: build it with make web-payload")


@sky_only
def test_sky_option_builds_the_sky_variant(work):
    """The option takes payload/sky/; the standard build is untouched by it and both say what they are."""
    exe = fixture(work, "--manifest", SKY)
    a, b = fvweb.patch(exe), fvweb.patch(exe, sky=True)
    assert a["sha256"] != b["sha256"] and len(a["exe"]) == len(b["exe"]) == len(exe)
    assert "Sky Command                 : not included" in a["log"]
    assert "Sky Command                 : included (experimental" in b["log"]
    text = {k: open(os.path.join(os.path.dirname(p), "patch.bin"), "rb").read()
            for k, p in (("std", os.path.join(PAYLOAD, "patch.json")), ("sky", SKY))}
    assert b"Push [0] to start" in text["sky"] and b"Push [0] to start" not in text["std"]


@sky_only
def test_sky_checks_its_own_sites(work):
    """The Sky patch has more sites than the standard one, and each is checked: a fixture made for the standard
    manifest lacks them and is refused, with no download."""
    with pytest.raises(fvweb.Refused) as e:
        fvweb.patch(fixture(work), sky=True)
    assert e.value.stage == "armpatch"


def test_sky_and_receive_only_are_refused_together(work):
    with pytest.raises(fvweb.Refused) as e:
        fvweb.patch(fixture(work), rx_only=True, sky=True)
    assert "cannot be combined" in e.value.message


@sky_only
def test_js_setup_reports_the_sky_payload():
    import json
    i = json.loads(fvweb.js_setup(TOOLS, PAYLOAD, fvweb.WORK))
    assert i["sky"]["patch_bin_sha256"] == hashlib.sha256(
        open(os.path.join(PAYLOAD, "sky", "patch.bin"), "rb").read()).hexdigest() != i["patch_bin_sha256"]


def test_build_record_has_the_waivers_and_the_hashes(work):
    waivers = ["  [accepted 2026-12-15T00:00:00.000Z]  1 - Licence and operating responsibility",
               "  [accepted 2026-12-15T00:00:01.000Z]  2 - Damage, warranty and recovery",
               "  [accepted 2026-12-15T00:00:02.000Z]  3 - Copyright and patents",
               "  [accepted 2026-12-15T00:00:03.000Z]  4 - Your install is your responsibility",
               "  Accepting a waiver reduces risk. It is not immunity."]
    r = fvweb.patch(fixture(work), waiver_log=waivers)
    rec = r["log"]
    assert "Waivers accepted" in rec
    assert rec.count("[accepted 2026-12-15T") == 4
    assert "4 - Your install is your responsibility" in rec
    assert "not immunity" in rec
    assert "never uploaded" in rec
    assert r["sha256"] in rec
    assert hashlib.sha256(fixture(work)).hexdigest() in rec     # what went in, as well as what came out
    assert "$ fvseg.py" in rec and "$ fvupdater.py" in rec      # the commands, so the run is repeatable
    assert "0x60200000" in rec and "0x60E00000" in rec          # the segment table it decoded


def test_build_record_without_waivers_does_not_claim_any(work):
    rec = fvweb.patch(fixture(work))["log"]
    assert "Waivers accepted" not in rec


# ------------------------------------------------------------- the payload is the tools, verbatim

def test_the_payload_tools_are_the_repo_tools():
    """If these ever differ, the page is not running the tested code and the whole argument collapses."""
    for f in ("fvupdater.py", "fvseg.py", "armpatch.py", "armfw.py", "fvlogo.py",
              "fkcat.py", "fvmenu.py", "frankcfg.py", "fvfav.py", "fvread.py", "fvd74.py", "fvwrite.py"):   # radio panel, wizard
        a = os.path.join(WEB, "..", "tools", f)
        b = os.path.join(TOOLS, f)
        with open(a, "rb") as fa, open(b, "rb") as fb:
            assert fa.read() == fb.read(), f"{f} in web/payload/ differs from tools/{f}"


def test_fvweb_adds_no_checks_of_its_own():
    """A crude guard on the one property that matters about this file: it must not grow checks.

    Every `raise Refused` here has to be either a tool's own refusal passed through (`_call`, `run_tool`)
    or one of the few places where nothing has run yet - and those are counted, so adding another is a
    deliberate act with a test to update.
    The eighth (2026-12-26): receive-only + Sky Command, two options of ours that contradict each other.
    """
    src = open(os.path.join(WEB, "py", "fvweb.py")).read()
    assert src.count("raise Refused(") == 8, \
        "fvweb.py grew or lost a refusal of its own; every one must be a passthrough or a documented gap"


# --------------------------------------------------------------------------------- the licence page

def test_the_licence_served_with_the_page_is_the_repo_licence():
    """Waiver 4 asks the user to accept web/LICENSE.txt; it must be the approved LICENSE, byte for byte."""
    with open(os.path.join(WEB, "LICENSE.txt"), "rb") as f:
        served = f.read()
    with open(os.path.join(os.path.dirname(WEB), "LICENSE"), "rb") as f:
        assert served == f.read()
    assert b"DRAFT" not in served
    with open(os.path.join(WEB, "index.html")) as f:
        page = f.read()
    assert 'href="LICENSE.txt"' in page and 'id="w4"' in page


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v", "--no-header"]))
