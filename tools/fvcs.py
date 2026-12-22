#!/usr/bin/env python3
"""fvcs.py - caller ID layer 3, step (d): the DMR id -> call sign table carried in the ARM patch image.

    python3 tools/fvcs.py CSV OUT.h       write the C header arm/patch/fv_csign.c includes (armbuild does this)
    python3 tools/fvcs.py --report CSV    what the table covers and what it costs
    python3 tools/fvcs.py --lookup CSV ID...   the reference lookup, one line an id
    python3 tools/fvcs.py --dump CSV OUT  every (id, call sign) the table holds, one "id CALL" a line (cs_test)

This is route 3 of docs/CALLERID.md section 3: no card read, a bounded subset of the identity database rides in
the patch image. The source is RadioID.net's published user database (`user.csv`: RADIO_ID, CALLSIGN, ...;
columns matched by name). **It is never committed**: it is other people's call signs. `tools/mkupdaters.sh`
builds from `build/cid/raw/user.csv` (gitignored; each user downloads their own copy from RadioID.net, see README), and every other build - the host
tests, the emulator gates - from `tests/data/cs_fixture.csv`, whose call signs are all synthetic N0... ones.

COVERAGE. Every id in the US DMR-MARC MCCs 310-317, i.e. 3,100,000 <= id < 3,180,000 (docs/CALLERID.md section 4:
310-316 plus the invented 317). A call sign is kept when it is 3 to 6 characters of A-Z / 0-9 - the shape of every
issued US amateur call sign; the handful of longer ones in the source are typing errors (KI5IIIC) and are left out,
so those ids show their number as before. A duplicated id keeps its FIRST record (tools/fvcid.py's rule).

FORMAT (all of it file bytes in .rodata; docs/CALLERID.md section 6.1 has the arithmetic):

    fv_cs_dir[FV_CS_PAGES + 1]  uint32   page p = ids BASE + 250p .. BASE + 250p + 249: first record index
    fv_cs_lo[FV_CS_N]           uint8    (id - BASE) % 250, ascending within a page
    fv_cs_call[FV_CS_N][4]      uint8    the call sign: base-37 (0 = end, '0'-'9' = 1-10, 'A'-'Z' = 11-36,
                                         first character least significant), written as four base-255 digits

A lookup is one division, a scan of one page's low bytes (avg 60, at most 250) and six divisions by 37.

WHY THESE NUMBERS AND NOT ROUND ONES. tools/armbuild.py refuses an image with any aligned word that points into
ARM local RAM, directly or shifted left by 1-8 bits - in every case a run of sixteen 1-bits - and any 16-bit
window of a word contains one whole byte. So a table with NO 0xFF byte can never trip the lint, whatever its
alignment: the page is 250 ids (low bytes 0..249) and the call sign is written in base 255 (digits 0..254).
37^6 = 2,565,726,409 < 255^4 = 4,228,250,625, so six characters fit in four bytes. The directory's entries are
below 2^17 and cannot form such a word either. tests/test_fvcs.py runs the lint on the generated table.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import csv
import hashlib
import os
import re
import sys

BASE = 3100000                       # MCC 310, state digit 0, subscriber 000
END = 3180000                        # one past MCC 317's last id
PAGE = 250                           # ids per directory page: low bytes 0..249, never 0xFF
PAGES = (END - BASE) // PAGE         # 320
CALL_MAX = 6
ALPHA = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
CALL_RE = re.compile(r'[A-Z0-9]{3,6}\Z')

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..'))
FIXTURE = os.path.join(ROOT, 'tests', 'data', 'cs_fixture.csv')
REAL = os.path.join(ROOT, 'build', 'cid', 'raw', 'user.csv')


def encode_call(call):
    """'N0CALL' -> four bytes, none of them 0xFF."""
    v = 0
    for ch in reversed(call):
        v = v * 37 + 1 + ALPHA.index(ch)
    out = []
    for _ in range(4):
        out.append(v % 255)
        v //= 255
    assert v == 0
    return bytes(out)


def decode_call(b):
    v = b[0] + 255 * (b[1] + 255 * (b[2] + 255 * b[3]))
    s = ''
    for _ in range(CALL_MAX):
        d = v % 37
        v //= 37
        if d == 0:
            break
        s += ALPHA[d - 1]
    return s


def read_rows(path):
    """[(id, CALL)] in file order, every row with a numeric id (the call sign upper-cased and stripped)."""
    out = []
    with open(path, newline='', encoding='utf-8-sig', errors='replace') as f:
        r = csv.reader(f)
        head = next(r, None) or []
        col = {h.strip().lower().replace(' ', '_'): i for i, h in enumerate(head)}
        ci = next((col[n] for n in ('radio_id', 'id', 'dmr_id', 'dmrid') if n in col), None)
        cc = next((col[n] for n in ('callsign', 'call', 'call_sign') if n in col), None)
        if ci is None or cc is None:
            raise SystemExit('fvcs: %s has no id/callsign columns; header was %r' % (path, head))
        for row in r:
            if len(row) <= max(ci, cc):
                continue
            try:
                rid = int(row[ci].strip())
            except ValueError:
                continue
            out.append((rid, row[cc].strip().upper()))
    return out


def build(rows):
    """rows -> the table and its statistics."""
    keep, seen = {}, set()
    st = {'rows': len(rows), 'out_of_range': 0, 'dupes': 0, 'bad_call': 0, 'bad_calls': []}
    for rid, call in rows:
        if not BASE <= rid < END:
            st['out_of_range'] += 1
            continue
        if rid in seen:
            st['dupes'] += 1
            continue
        seen.add(rid)
        if not CALL_RE.match(call):
            st['bad_call'] += 1
            st['bad_calls'].append((rid, call))
            continue
        keep[rid] = call
    ids = sorted(keep)
    dir_, lo, calls = [], bytearray(), bytearray()
    k = 0
    for p in range(PAGES + 1):
        while k < len(ids) and ids[k] < BASE + PAGE * p:
            k += 1
        dir_.append(k)
    for rid in ids:
        lo.append((rid - BASE) % PAGE)
        calls += encode_call(keep[rid])
    st['count'] = len(ids)
    st['bytes'] = 4 * len(dir_) + len(lo) + len(calls)
    return {'dir': dir_, 'lo': bytes(lo), 'call': bytes(calls), 'ids': ids, 'calls': keep, 'stats': st}


def lookup(t, rid):
    """The reference lookup (what fv_cs_lookup does): the call sign, or None."""
    if not BASE <= rid < END:
        return None
    p, low = divmod(rid - BASE, PAGE)
    for i in range(t['dir'][p], t['dir'][p + 1]):
        if t['lo'][i] == low:
            return decode_call(t['call'][4 * i:4 * i + 4])
        if t['lo'][i] > low:
            break
    return None


EMPTY = 'none'                       # FV_CS_CSV=none: an EMPTY table (no call signs; every caller shows a number)


def source():
    """The CSV a build uses: $FV_CS_CSV, else the fixture. mkupdaters.sh sets FV_CS_CSV to the user's own RadioID
    download, or to EMPTY when it is built with --no-callsigns; `make web-payload` sets it to EMPTY, because a
    distributed payload carries no RadioID data. No RadioID data ships with this project."""
    return os.environ.get('FV_CS_CSV') or FIXTURE


def _hexrows(data, per=24):
    return ',\n'.join('    ' + ','.join('0x%02X' % b for b in data[i:i + per]) for i in range(0, len(data), per))


def header(path):
    if path == EMPTY:
        digest, rows = hashlib.sha256(b'').hexdigest(), []
    else:
        with open(path, 'rb') as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        rows = read_rows(path)
    t = build(rows)
    st = t['stats']
    o = ['/* fv_cs_data.h - GENERATED by tools/fvcs.py, do not edit. The DMR id -> call sign table (caller ID',
         ' * layer 3 step d, docs/CALLERID.md section 6.1). Source: %s' % (
             'none (empty table)' if path == EMPTY else os.path.basename(path)),
         ' * sha256 %s' % digest,
         ' * %d call signs for ids %d..%d, %d bytes. */' % (st['count'], BASE, END - 1, st['bytes']),
         '#define FV_CS_BASE  %du' % BASE, '#define FV_CS_END   %du' % END, '#define FV_CS_PAGE  %du' % PAGE,
         '#define FV_CS_PAGES %du' % PAGES, '#define FV_CS_N     %du' % st['count'],
         '#define FV_CS_SHA8  0x%sU' % digest[:8].upper(),
         'static const uint32_t fv_cs_dir[%d] = {' % (PAGES + 1),
         ',\n'.join('    ' + ','.join('%du' % v for v in t['dir'][i:i + 12]) for i in range(0, PAGES + 1, 12)),
         '};']
    if st['count']:
        o += ['static const uint8_t fv_cs_lo[%d] = {' % st['count'], _hexrows(t['lo']), '};',
              'static const uint8_t fv_cs_call[%d] = {' % (4 * st['count']), _hexrows(t['call']), '};']
    else:                                       # an empty source still builds: every id shows its number
        o += ['static const uint8_t fv_cs_lo[1] = { 0 };', 'static const uint8_t fv_cs_call[4] = { 0 };']
    return '\n'.join(o) + '\n', t, digest


def report(path):
    t = build(read_rows(path))
    st = t['stats']
    print('fvcs: %s: %d rows, %d outside %d..%d, %d duplicate ids dropped, %d call signs not 3-6 of A-Z/0-9 '
          'dropped %s' % (path, st['rows'], st['out_of_range'], BASE, END - 1, st['dupes'], st['bad_call'],
                          [c for _, c in st['bad_calls'][:8]]))
    print('fvcs: %d call signs, %d bytes (directory %d, low bytes %d, call signs %d)'
          % (st['count'], st['bytes'], 4 * (PAGES + 1), len(t['lo']), len(t['call'])))
    for mcc in range(310, 318):
        n = sum(1 for i in t['ids'] if i // 10000 == mcc)
        print('  MCC %d: %d' % (mcc, n))
    return t


def main(a):
    if len(a) == 2 and a[0] == '--report':
        report(a[1])
    elif len(a) == 3 and a[0] == '--dump':
        t = build(read_rows(a[1]))
        with open(a[2], 'w') as f:
            for i in t['ids']:
                f.write('%d %s\n' % (i, t['calls'][i]))
    elif len(a) >= 3 and a[0] == '--lookup':
        t = build(read_rows(a[1]))
        for x in a[2:]:
            print(x, lookup(t, int(x)) or '-')
    elif len(a) == 2:
        text, t, _ = header(a[0])
        with open(a[1], 'w') as f:
            f.write(text)
        print('fvcs: %d call signs, %d bytes -> %s' % (t['stats']['count'], t['stats']['bytes'], a[1]))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
