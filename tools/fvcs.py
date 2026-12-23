#!/usr/bin/env python3
"""fvcs.py - caller ID layer 3, step (d): the id -> call sign tables carried in the ARM patch image, DMR/P25 and NXDN.

    python3 tools/fvcs.py CSV OUT.h [NXDN_CSV]  write the C header arm/patch/fv_csign.c includes (armbuild does
                                                this); NXDN_CSV defaults to the NXDN fixture, 'none' = empty
    python3 tools/fvcs.py --report CSV          what the DMR table covers and what it costs
    python3 tools/fvcs.py --report-nx CSV       the same for the NXDN table
    python3 tools/fvcs.py --lookup CSV ID...    the reference lookup, one line an id
    python3 tools/fvcs.py --dump CSV OUT        every (id, call sign) the DMR table holds, one "id CALL" a line (cs_test)
    python3 tools/fvcs.py --dump-nx CSV OUT     every (id, call sign, country number) of the NXDN table (cs_test)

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

THE NXDN TABLE (added 2026-12-22; docs/CALLERID.md section 6.2). NXDN unit ids are 16-bit and are a SEPARATE
registry: RadioID publishes them as `nxdn.csv` (same columns as user.csv), and NXDN 12345 is not DMR 12345. The
user's own download comes in through $FV_NXDN_CSV (tools/mkupdaters.sh: build/cid/raw/nxdn.csv), every other build
uses the synthetic tests/data/nxdn_fixture.csv, and FV_NXDN_CSV=none gives an empty table. Same page format, over
ids 0..65535 (263 pages of 250; the last page's ids above 65535 are never looked up), plus one byte a record:

    fv_nx_dir[FV_NX_PAGES + 1]  uint32   as fv_cs_dir
    fv_nx_lo[FV_NX_N]           uint8    as fv_cs_lo
    fv_nx_call[FV_NX_N][4]      uint8    as fv_cs_call
    fv_nx_cc[FV_NX_N]           uint8    the country: 1 + the index into fv_flag_data.h's fv_cc_iso (the sorted ISO
                                         codes of tools/fvflag.py MCC), from RadioID's COUNTRY column through
                                         fvflag.RADIOID_COUNTRY; 0 = none. At most 225: never 0xFF.

The country is a byte per record because, unlike a DMR id, an NXDN id says nothing about where it was issued:
the flag comes from the registry or not at all. 20,833 records cost 6 bytes each, about 126 KB.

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

NX_BASE = 0                          # NXDN unit ids: the whole 16-bit space
NX_END = 65536
NX_PAGES = (NX_END - NX_BASE + PAGE - 1) // PAGE   # 263; the last page also spans 65536..65749, never looked up

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
import fvflag  # noqa: E402  (the country numbering the NXDN table shares with fv_flag_data.h)
FIXTURE = os.path.join(ROOT, 'tests', 'data', 'cs_fixture.csv')
REAL = os.path.join(ROOT, 'build', 'cid', 'raw', 'user.csv')
NX_FIXTURE = os.path.join(ROOT, 'tests', 'data', 'nxdn_fixture.csv')
NX_REAL = os.path.join(ROOT, 'build', 'cid', 'raw', 'nxdn.csv')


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


def read_rows(path, country=False):
    """[(id, CALL)] in file order, every row with a numeric id (the call sign upper-cased and stripped);
    country=True: [(id, CALL, COUNTRY)], COUNTRY '' when the file has no such column."""
    out = []
    with open(path, newline='', encoding='utf-8-sig', errors='replace') as f:
        r = csv.reader(f)
        head = next(r, None) or []
        col = {h.strip().lower().replace(' ', '_'): i for i, h in enumerate(head)}
        ci = next((col[n] for n in ('radio_id', 'id', 'dmr_id', 'dmrid') if n in col), None)
        cc = next((col[n] for n in ('callsign', 'call', 'call_sign') if n in col), None)
        cn = col.get('country')
        if ci is None or cc is None:
            raise SystemExit('fvcs: %s has no id/callsign columns; header was %r' % (path, head))
        for row in r:
            if len(row) <= max(ci, cc):
                continue
            try:
                rid = int(row[ci].strip())
            except ValueError:
                continue
            if country:
                out.append((rid, row[cc].strip().upper(), row[cn].strip() if cn is not None and cn < len(row) else ''))
            else:
                out.append((rid, row[cc].strip().upper()))
    return out


def build(rows, base=BASE, end=END, pages=PAGES):
    """rows -> the table and its statistics. Rows of three (id, CALL, COUNTRY) also give a country number a
    record, 'cc' (tools/fvflag.py country_number; the NXDN table)."""
    keep, seen, ccs = {}, set(), {}
    st = {'rows': len(rows), 'out_of_range': 0, 'dupes': 0, 'bad_call': 0, 'bad_calls': [], 'no_country': 0,
          'no_countries': {}}
    for row in rows:
        rid, call = row[0], row[1]
        if not base <= rid < end:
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
        if len(row) > 2:
            ccs[rid] = fvflag.country_number(row[2])
            if not ccs[rid]:
                st['no_country'] += 1
                st['no_countries'][row[2]] = st['no_countries'].get(row[2], 0) + 1
    ids = sorted(keep)
    dir_, lo, calls, cc = [], bytearray(), bytearray(), bytearray()
    k = 0
    for p in range(pages + 1):
        while k < len(ids) and ids[k] < base + PAGE * p:
            k += 1
        dir_.append(k)
    for rid in ids:
        lo.append((rid - base) % PAGE)
        calls += encode_call(keep[rid])
        if rid in ccs:
            cc.append(ccs[rid])
    st['count'] = len(ids)
    st['bytes'] = 4 * len(dir_) + len(lo) + len(calls) + len(cc)
    return {'dir': dir_, 'lo': bytes(lo), 'call': bytes(calls), 'cc': bytes(cc), 'ids': ids, 'calls': keep,
            'ccs': ccs, 'base': base, 'end': end, 'stats': st}


def build_nx(rows):
    """The NXDN table: rows of (id, CALL, COUNTRY) over the 16-bit id space."""
    return build(rows, NX_BASE, NX_END, NX_PAGES)


def find(t, rid):
    """The record index of rid in table t, or None (what fv_cs_find does)."""
    if not t['base'] <= rid < t['end']:
        return None
    p, low = divmod(rid - t['base'], PAGE)
    for i in range(t['dir'][p], t['dir'][p + 1]):
        if t['lo'][i] == low:
            return i
        if t['lo'][i] > low:
            break
    return None


def lookup(t, rid):
    """The reference lookup (what fv_cs_lookup / fv_nx_lookup do): the call sign, or None."""
    i = find(t, rid)
    return None if i is None else decode_call(t['call'][4 * i:4 * i + 4])


def country(t, rid):
    """The NXDN table's country number for rid (fv_nx_country): 1 + fv_cc_iso index, 0 = none or not found."""
    i = find(t, rid)
    return 0 if i is None or not t['cc'] else t['cc'][i]


EMPTY = 'none'                       # FV_CS_CSV=none: an EMPTY table (no call signs; every caller shows a number)


def source():
    """The CSV a build uses: $FV_CS_CSV, else the fixture. mkupdaters.sh sets FV_CS_CSV to the user's own RadioID
    download, or to EMPTY when it is built with --no-callsigns; `make web-payload` sets it to EMPTY, because a
    distributed payload carries no RadioID data. No RadioID data ships with this project."""
    return os.environ.get('FV_CS_CSV') or FIXTURE


def nx_source():
    """The NXDN CSV a build uses: $FV_NXDN_CSV, else the NXDN fixture (EMPTY = an empty table)."""
    return os.environ.get('FV_NXDN_CSV') or NX_FIXTURE


def _digest(path):
    if path == EMPTY:
        return hashlib.sha256(b'').hexdigest()
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def _hexrows(data, per=24):
    return ',\n'.join('    ' + ','.join('0x%02X' % b for b in data[i:i + per]) for i in range(0, len(data), per))


def header(path):
    digest = _digest(path)
    rows = [] if path == EMPTY else read_rows(path)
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


def nx_header(path):
    """The NXDN half of fv_cs_data.h (appended to header()'s text)."""
    digest = _digest(path)
    rows = [] if path == EMPTY else read_rows(path, country=True)
    t = build_nx(rows)
    st = t['stats']
    o = ['/* The NXDN unit id -> call sign + country table (docs/CALLERID.md section 6.2). Source: %s' % (
             'none (empty table)' if path == EMPTY else os.path.basename(path)),
         ' * sha256 %s' % digest,
         ' * %d call signs for NXDN ids %d..%d, %d bytes. */' % (st['count'], NX_BASE, NX_END - 1, st['bytes']),
         '#define FV_NX_BASE  %du' % NX_BASE, '#define FV_NX_END   %du' % NX_END,
         '#define FV_NX_PAGES %du' % NX_PAGES, '#define FV_NX_N     %du' % st['count'],
         '#define FV_NX_SHA8  0x%sU' % digest[:8].upper(),
         'static const uint32_t fv_nx_dir[%d] = {' % (NX_PAGES + 1),
         ',\n'.join('    ' + ','.join('%du' % v for v in t['dir'][i:i + 12]) for i in range(0, NX_PAGES + 1, 12)),
         '};']
    if st['count']:
        o += ['static const uint8_t fv_nx_lo[%d] = {' % st['count'], _hexrows(t['lo']), '};',
              'static const uint8_t fv_nx_call[%d] = {' % (4 * st['count']), _hexrows(t['call']), '};',
              'static const uint8_t fv_nx_cc[%d] = {' % st['count'], _hexrows(t['cc']), '};']
    else:
        o += ['static const uint8_t fv_nx_lo[1] = { 0 };', 'static const uint8_t fv_nx_call[4] = { 0 };',
              'static const uint8_t fv_nx_cc[1] = { 0 };']
    return '\n'.join(o) + '\n', t, digest


def report_nx(path):
    t = build_nx(read_rows(path, country=True))
    st = t['stats']
    print('fvcs: %s: %d rows, %d outside %d..%d, %d duplicate ids dropped, %d call signs not 3-6 of A-Z/0-9 '
          'dropped %s' % (path, st['rows'], st['out_of_range'], NX_BASE, NX_END - 1, st['dupes'], st['bad_call'],
                          [c for _, c in st['bad_calls'][:8]]))
    print('fvcs: %d NXDN call signs, %d bytes (directory %d, low bytes %d, call signs %d, countries %d)'
          % (st['count'], st['bytes'], 4 * (NX_PAGES + 1), len(t['lo']), len(t['call']), len(t['cc'])))
    print('fvcs: %d records with no country (no flag): %s' % (st['no_country'], st['no_countries']))
    return t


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
    elif len(a) == 2 and a[0] == '--report-nx':
        report_nx(a[1])
    elif len(a) == 3 and a[0] == '--dump-nx':
        t = build_nx(read_rows(a[1], country=True))
        with open(a[2], 'w') as f:
            for i in t['ids']:
                f.write('%d %s %d\n' % (i, t['calls'][i], t['ccs'][i]))
    elif len(a) == 3 and a[0] == '--dump':
        t = build(read_rows(a[1]))
        with open(a[2], 'w') as f:
            for i in t['ids']:
                f.write('%d %s\n' % (i, t['calls'][i]))
    elif len(a) >= 3 and a[0] == '--lookup':
        t = build(read_rows(a[1]))
        for x in a[2:]:
            print(x, lookup(t, int(x)) or '-')
    elif len(a) in (2, 3) and not a[0].startswith('--'):
        text, t, _ = header(a[0])
        nx_text, nt, _ = nx_header(a[2] if len(a) == 3 else NX_FIXTURE)
        with open(a[1], 'w') as f:
            f.write(text + nx_text)
        print('fvcs: %d call signs, %d bytes; NXDN %d call signs, %d bytes -> %s' % (
            t['stats']['count'], t['stats']['bytes'], nt['stats']['count'], nt['stats']['bytes'], a[1]))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
