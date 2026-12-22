"""The transmit deviation scale reaches the radio.

FV_TX_FS_PER_KHZ (src/fv_engine.h) is the measured full-scale-per-kHz of the transmit path, and fv_tx_f32 uses
it only when cfg.tx_fs_per_khz is 0. The DSP module's own config set that field *positionally* to the old
0.0436f, so the measured constant had no effect on the radio and a grep for the field's name found nothing
(docs/LESSONS.md, 2026-12-11). These tests read the struct's field order out of the header and check every
positional initialiser in the tree against it.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HDR = os.path.join(ROOT, "src", "fv_engine.h")


def field_order():
    """The names of struct fv_config's fields, in declaration order."""
    s = open(HDR).read()
    body = s[s.index("struct fv_config {") + len("struct fv_config {"):]
    body = body[:body.index("\n};")]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    names = []
    for line in body.split(";"):
        line = line.strip()
        if not line:
            continue
        decl = line.split(None, 1)
        if len(decl) < 2:
            continue
        for n in decl[1].split(","):
            n = n.strip().lstrip("*").split("[")[0].strip()
            # a second type word (unsigned int x, const char *y) leaves a type token at the front
            if n and not n.isdigit():
                names.append(n.split()[-1].lstrip("*"))
    return names


def initialisers():
    """Every `struct fv_config ... = { ... }` in the tree, as (path, line, [tokens]).

    The brace is matched across lines. It used to be a single-line regex (`\\{([^}]*)\\}`), and since every real
    initialiser in this tree is a multi-line designated one, it matched NOTHING: the guard below found an empty
    list and the suite failed on its own premise check rather than on a real override. Found 2026-12-15.
    """
    out = []
    start = re.compile(r"struct fv_config\s+\w+\s*=\s*\{")
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in ("build", "third_party", ".git")]
        for f in filenames:
            if not f.endswith((".c", ".h")):
                continue
            p = os.path.join(dirpath, f)
            text = open(p, errors="replace").read()
            for m in start.finditer(text):
                i = text.index("{", m.start())
                depth, j = 0, i
                while j < len(text):                        # brace-match, so nested { } in the body is fine
                    if text[j] == "{":
                        depth += 1
                    elif text[j] == "}":
                        depth -= 1
                        if depth == 0:
                            break
                    j += 1
                body = text[i + 1:j]
                toks, buf, d = [], "", 0
                for ch in body:                             # split on top-level commas only
                    if ch in "{[(":
                        d += 1
                    elif ch in "}])":
                        d -= 1
                    if ch == "," and d == 0:
                        toks.append(buf.strip()); buf = ""
                    else:
                        buf += ch
                if buf.strip():
                    toks.append(buf.strip())
                line = text.count("\n", 0, m.start()) + 1
                out.append((os.path.relpath(p, ROOT), line, [t for t in toks if t]))
    return out


def scale_of(toks, k):
    """The tx_fs_per_khz an initialiser sets, or None if it leaves it at the default.

    Handles designated initialisers (`.tx_fs_per_khz = x`) as well as positional ones. The old code indexed
    positionally only, so a designated `.id = 3112345` would have been read as the scale.
    """
    if any(t.startswith(".") for t in toks):                 # designated: look the field up by name
        for t in toks:
            field, _, value = t.partition("=")
            if field.strip() == ".tx_fs_per_khz":
                return value.strip()
        return None
    return toks[k] if len(toks) > k else None


def test_fs_per_khz_field_is_ninth():
    """If the field order changes, the index this test checks has to change with it."""
    assert field_order()[:10] == ["default_mode", "id", "call", "tg", "cc", "nac", "ran", "can",
                                  "tx_fs_per_khz", "tx_invert"], field_order()[:10]


def test_no_initialiser_overrides_the_measured_scale():
    """0 means "use FV_TX_FS_PER_KHZ". Anything else is a per-radio override and must not be committed."""
    names = field_order()
    k = names.index("tx_fs_per_khz")
    found = initialisers()
    assert found, "no struct fv_config initialiser found - has the declaration changed?"
    for path, line, toks in found:
        v = scale_of(toks, k)
        if v is None:
            continue                                        # field left out: the default applies
        assert float(v.rstrip("f")) == 0.0, (f"{path}:{line} sets tx_fs_per_khz = {v}; the radio would transmit "
                                             f"at that scale instead of the measured FV_TX_FS_PER_KHZ")


# ---------------------------------------------------------------------------- the mode index itself
# Everything above checks that a constant reaches the radio. These check that it reaches the right *mode*.
# tools/modlevel.py held the DV_MODE_* order in a hand-written tuple with M17 and YSF swapped, so a measured
# YSF deviation was written into M17's row of fv_dev_khz, the image transmitted exactly as before, and the
# measurement that was supposed to catch exactly this kind of mistake agreed with it - because it was built from
# the same wrong tuple (docs/LESSONS.md, 2026-12-12).

TXH = os.path.join(ROOT, "franken", "dv_tx.h")


def enum_modes():
    """DV_MODE_* in declaration order, from the enum itself."""
    m = re.search(r"enum \{ (DV_MODE_NONE[^}]*)\}", open(TXH).read()).group(1)
    return [e.strip().split(" =")[0].replace("DV_MODE_", "") for e in m.split(",")]


def test_the_tools_take_the_mode_order_from_the_enum():
    import sys
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import modlevel
    assert list(modlevel.MODES) == enum_modes()
    assert modlevel.MODES.index("YSF") == 4 and modlevel.MODES.index("M17") == 5


def test_the_plus_three_level_is_one_table():
    """The +3 sample level per mode was written twice - fv_engine's fv_a3 and dv_mod_init's own a3 - and a copy
    that drifts puts every deviation out by its ratio. There is now one table, dv_mod_a3 in franken/dv_tx.h, and
    fv_tx_f32 reads it through FV_A3(); this test is what keeps the copy from coming back."""
    h, t = open(HDR).read(), open(TXH).read()
    assert "fv_a3[7]" not in h, "fv_engine.h has its own copy of the +3 level table again"
    assert re.search(r"FV_A3\(m\)[^\n]*dv_mod_a3", h), "FV_A3 no longer reads dv_mod_a3"
    assert "fv_dev_khz[m] * fs / FV_A3(m)" in h, "fv_tx_f32 no longer divides by the modulator's own level"
    rows = [int(v) for v in re.search(r"dv_mod_a3\[7\] = \{([^}]*)\}", t).group(1).split(",")]
    assert len(rows) == 7 and rows[0] == 0 and rows[6] == 0, f"dv_mod_a3 is {rows}"
    assert all(v > 0 for v in rows[1:6]), f"dv_mod_a3 has a zero where a C4FM mode belongs: {rows}"
    assert "const int16_t *a3 = dv_mod_a3;" in t, "dv_mod_init no longer uses the shared table"


def test_every_deviation_row_names_its_mode():
    """The array is indexed by an enum whose middle two entries are easy to transpose, so each row carries its
    index and mode name in a comment. This test is what keeps that true."""
    h = open(HDR).read()
    body = re.search(r"fv_dev_khz\[7\] = \{(.*?)\};", h, re.S).group(1)
    rows = [l for l in body.splitlines() if l.strip()]
    assert len(rows) == 7, f"expected one labelled row per mode, got {len(rows)}"
    for i, (row, name) in enumerate(zip(rows, enum_modes())):
        c = re.search(r"/\*\s*(\d)\s+(\w+)", row)
        assert c, f"row {i} has no '/* <index> <MODE>' label: {row.strip()}"
        assert int(c.group(1)) == i and c.group(2) == name, \
            f"row {i} is labelled '{c.group(1)} {c.group(2)}', want '{i} {name}'"


def test_ysf_deviation_is_the_measured_one():
    """2026-12-12: an FT2D the hotspot decodes measures +-2.992 kHz outer; Frank asked for 1.8 and put 2.385 on
    the air. If this row ever reads 1.8 again, the measurement was lost in a merge."""
    h = open(HDR).read()
    body = re.search(r"fv_dev_khz\[7\] = \{(.*?)\};", h, re.S).group(1)
    ysf = [l for l in body.splitlines() if re.search(r"/\*\s*4\s+YSF", l)][0]
    assert abs(float(re.match(r"\s*([0-9.]+)f", ysf).group(1)) - 3.0) < 0.01, ysf.strip()
