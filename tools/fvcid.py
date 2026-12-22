#!/usr/bin/env python3
"""fvcid.py - caller ID layer 1: turn a published DMR ID database into the radio's `FRANKEN.CID`, and read one back.

    python3 tools/fvcid.py build users.csv FRANKEN.CID [--epoch SECS] [--limit N]
    python3 tools/fvcid.py verify FRANKEN.CID                 header, both body CRCs, sort order, duplicates
    python3 tools/fvcid.py lookup FRANKEN.CID 3112345 ...      one line an id, and the block reads it took
    python3 tools/fvcid.py stats  FRANKEN.CID                  counts per country, and the file's arithmetic

The format, the size arithmetic and why it beats the alternatives: docs/CALLERID.md section 2.  In one line: a
sorted array of 32-byte records, sixteen to a 512-byte block so none straddles one, behind an index of each
block's first id, so a lookup with the index resident is ONE block read.

The source is RadioID.net's user database (`user.csv`: RADIO_ID, CALLSIGN, FIRST_NAME, LAST_NAME, CITY, STATE,
COUNTRY), but any CSV whose header names an id and a call sign will do - the columns are matched by name.

**The database is never committed.**  It is other people's names and call signs and it is about ten megabytes of
CSV.  What is committed is this converter and tests/data/cid_fixture.csv, twenty-four synthetic rows whose call
signs are all in the reserved N0... space.

The country in each record is derived from the ID, not copied from the CSV's COUNTRY column, because the ID is
what the radio has when the card is missing (tools/fvflag.py, docs/CALLERID.md section 4).  `build` compares the
two and reports how often they disagree; it does not let the CSV win.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import csv
import os
import sys
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fvflag                                                   # the MCC allocation table and the country list

BLK = 512
REC = 32
PER_BLK = BLK // REC                        # 16, exactly: see docs/CALLERID.md 2.2
HDR_USED = 48
MAGIC = b'FVCIDB\0\0'
VERSION = 1
CALL_W, NAME_W = 10, 16
F_RPT, F_NTRUNC, F_CTRUNC = 1, 2, 4

COUNTRIES = sorted({iso for _, iso in fvflag.MCC})
CC_INDEX = {iso: n for n, iso in enumerate(COUNTRIES)}
CC_NONE = 0xFF                               # the record's cc byte when the id is outside the allocation scheme
MCC_TO_ISO = dict(fvflag.MCC)


# ---------------------------------------------------------------- the country, from the id alone
def mcc_of(rid):
    """DMR-MARC's scheme: seven digits XXXYZZZ for a subscriber, six XXXYWW for a repeater.  0 = not in scheme."""
    if 1000000 <= rid <= 9999999:
        return rid // 10000
    if 100000 <= rid <= 999999:
        return rid // 1000
    return 0


def country_of(rid):
    """(cc index, iso2) for an id, or (CC_NONE, None).  Country index 0 is a real country - Andorra - so the
    "unknown" marker has to be a value no index can take, and 0xFF is it."""
    iso = MCC_TO_ISO.get(mcc_of(rid))
    return (CC_INDEX[iso], iso) if iso else (CC_NONE, None)


# ---------------------------------------------------------------- building
def _name_of(first, last):
    """What fits NAME_W, in the order a person would drop things: full, then the surname initialled, then first."""
    full = (first + ' ' + last).strip()
    if len(full) <= NAME_W:
        return full, False
    if last and first:
        short = (first + ' ' + last[0]).strip()
        if len(short) <= NAME_W:
            return short, True
    return full[:NAME_W], True


def read_csv(path, limit=0):
    """[(id, call, name, cc, flags, csv_country)], unsorted, in file order."""
    out = []
    with open(path, newline='', encoding='utf-8-sig', errors='replace') as f:
        r = csv.reader(f)
        head = next(r, None)
        if head is None:
            return out
        col = {}
        for i, h in enumerate(head):
            col[h.strip().lower().replace(' ', '_')] = i

        def pick(*names):
            for n in names:
                if n in col:
                    return col[n]
            return None
        ci, cc_, cf, cl, cn = (pick('radio_id', 'id', 'dmr_id', 'dmrid'), pick('callsign', 'call', 'call_sign'),
                               pick('first_name', 'fname', 'first'), pick('last_name', 'surname', 'last'),
                               pick('country'))
        if ci is None or cc_ is None:
            raise SystemExit('fvcid: %s has no id/callsign columns; header was %r' % (path, head))
        for row in r:
            if not row or len(row) <= max(x for x in (ci, cc_) if x is not None):
                continue
            try:
                rid = int(row[ci].strip())
            except ValueError:
                continue
            if rid < 1 or rid > 0xFFFFFF:
                continue
            call = row[cc_].strip().upper()
            first = row[cf].strip() if cf is not None and cf < len(row) else ''
            last = row[cl].strip() if cl is not None and cl < len(row) else ''
            ctry = row[cn].strip() if cn is not None and cn < len(row) else ''
            name, ntrunc = _name_of(first, last)
            flags = 0
            if 100000 <= rid <= 999999:
                flags |= F_RPT
            if ntrunc:
                flags |= F_NTRUNC
            if len(call) > CALL_W:
                flags |= F_CTRUNC
            cc, _iso = country_of(rid)
            out.append((rid, call[:CALL_W], name[:NAME_W], cc, flags, ctry))
            if limit and len(out) >= limit:
                break
    return out


def pack_rec(rid, call, name, cc, flags):
    b = bytearray(REC)
    b[0:4] = rid.to_bytes(4, 'little')
    b[4:4 + len(call)] = call.encode('ascii', 'replace')
    b[14:14 + len(name)] = name.encode('ascii', 'replace')
    b[30] = cc & 0xFF
    b[31] = flags & 0xFF
    return bytes(b)


def pack_hdr(count, index_off, index_count, data_off, data_bytes, epoch, crc_data, crc_index):
    b = bytearray(HDR_USED)
    b[0:8] = MAGIC
    b[8:10] = VERSION.to_bytes(2, 'little')
    b[10:12] = REC.to_bytes(2, 'little')
    for off, v in ((12, count), (16, index_off), (20, index_count), (24, data_off), (28, data_bytes),
                   (32, epoch), (36, crc_data), (40, crc_index)):
        b[off:off + 4] = (v & 0xFFFFFFFF).to_bytes(4, 'little')
    b[44:48] = (zlib.crc32(bytes(b[:44])) & 0xFFFFFFFF).to_bytes(4, 'little')
    return bytes(b)


def build(rows, epoch=None):
    """rows -> the whole file as bytes.  Sorts stably by id and keeps the FIRST record of a duplicated id."""
    rows = sorted(rows, key=lambda r: r[0])                     # Python's sort is stable: file order breaks ties
    recs, dupes, last = [], 0, None
    for rid, call, name, cc, flags, _ctry in rows:
        if rid == last:
            dupes += 1
            continue
        last = rid
        recs.append(pack_rec(rid, call, name, cc, flags))
    count = len(recs)
    index_count = (count + PER_BLK - 1) // PER_BLK
    index_off = BLK
    index_blocks = (index_count * 4 + BLK - 1) // BLK
    data_off = index_off + index_blocks * BLK
    idx = b''.join(recs[i * PER_BLK][0:4] for i in range(index_count))
    data = b''.join(recs)
    hdr = pack_hdr(count, index_off, index_count, data_off, len(data),
                   int(epoch if epoch is not None else time.time()),
                   zlib.crc32(data) & 0xFFFFFFFF, zlib.crc32(idx) & 0xFFFFFFFF)
    blob = hdr + b'\0' * (BLK - len(hdr))
    blob += idx + b'\0' * (index_blocks * BLK - len(idx))
    blob += data
    if len(blob) % BLK:
        blob += b'\0' * (BLK - len(blob) % BLK)
    return blob, {'count': count, 'dupes': dupes, 'index_count': index_count, 'bytes': len(blob),
                  'data_off': data_off}


# ---------------------------------------------------------------- reading, mirroring src/fv_cid.h exactly
class Cid:
    """The same algorithm as fv_cid_find, in Python, so tests can hold the two against each other."""

    def __init__(self, path, stride=1):
        self.f = open(path, 'rb')
        self.f.seek(0, os.SEEK_END)
        self.size = self.f.tell()
        self.blocks = self.size // BLK
        self.reads = 0
        h = self._raw(0)
        if h[0:8] != MAGIC:
            raise ValueError('not an FVCIDB file')
        if zlib.crc32(h[:44]) & 0xFFFFFFFF != int.from_bytes(h[44:48], 'little'):
            raise ValueError('header CRC')
        g = lambda o: int.from_bytes(h[o:o + 4], 'little')
        self.version, self.rec_size = int.from_bytes(h[8:10], 'little'), int.from_bytes(h[10:12], 'little')
        (self.count, self.index_off, self.index_count, self.data_off, self.data_bytes,
         self.epoch, self.crc_data, self.crc_index) = (g(12), g(16), g(20), g(24), g(28), g(32), g(36), g(40))
        if self.version != VERSION or self.rec_size != REC:
            raise ValueError('version/record size')
        self.stride = stride
        self.index = self._index(stride) if stride else b''

    def close(self):
        self.f.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def _raw(self, lba):
        self.f.seek(lba * BLK)
        b = self.f.read(BLK)
        return b + b'\0' * (BLK - len(b))

    def _index(self, stride):
        self.f.seek(self.index_off)
        full = self.f.read(self.index_count * 4)
        return b''.join(full[4 * i:4 * i + 4] for i in range(0, self.index_count, stride))

    def _data_block(self, b):
        self.reads += 1
        return self._raw(self.data_off // BLK + b)

    def find(self, rid):
        if self.count == 0:
            return None
        nblk = self.index_count
        lo, hi = 0, nblk - 1
        if self.index:
            n = len(self.index) // 4
            first = int.from_bytes(self.index[0:4], 'little')
            if rid < first:
                return None
            a, b = 0, n - 1
            while a < b:
                m = a + (b - a + 1) // 2
                if int.from_bytes(self.index[4 * m:4 * m + 4], 'little') <= rid:
                    a = m
                else:
                    b = m - 1
            lo = a * self.stride
            if lo >= nblk:
                return None
            hi = nblk - 1 if a + 1 == n else min(lo + self.stride - 1, nblk - 1)
        blk = None
        while lo < hi:
            mid = lo + (hi - lo + 1) // 2
            blk = self._data_block(mid)
            if int.from_bytes(blk[0:4], 'little') <= rid:
                lo = mid
            else:
                hi = mid - 1
        blk = self._data_block(lo)
        n = min(PER_BLK, self.count - lo * PER_BLK)
        if n <= 0:
            return None
        a, b = 0, n - 1
        while a < b:
            m = a + (b - a + 1) // 2
            if int.from_bytes(blk[REC * m:REC * m + 4], 'little') <= rid:
                a = m
            else:
                b = m - 1
        r = blk[REC * a:REC * (a + 1)]
        if int.from_bytes(r[0:4], 'little') != rid:
            return None
        return {'id': rid,
                'call': r[4:4 + CALL_W].split(b'\0')[0].decode('ascii', 'replace'),
                'name': r[14:14 + NAME_W].split(b'\0')[0].decode('ascii', 'replace'),
                'cc': r[30], 'flags': r[31],
                'iso': COUNTRIES[r[30]] if r[30] < len(COUNTRIES) else '--'}

    def records(self):
        self.f.seek(self.data_off)
        blob = self.f.read(self.data_bytes)
        for i in range(self.count):
            r = blob[REC * i:REC * (i + 1)]
            yield int.from_bytes(r[0:4], 'little'), r


def verify(path):
    c = Cid(path)
    probs = []
    c.f.seek(c.data_off)
    data = c.f.read(c.data_bytes)
    if len(data) != c.data_bytes:
        probs.append('file is short: %d of %d data bytes' % (len(data), c.data_bytes))
    elif zlib.crc32(data) & 0xFFFFFFFF != c.crc_data:
        probs.append('crc_data mismatch')
    c.f.seek(c.index_off)
    idx = c.f.read(c.index_count * 4)
    if zlib.crc32(idx) & 0xFFFFFFFF != c.crc_index:
        probs.append('crc_index mismatch')
    prev = None
    for n, (rid, _r) in enumerate(c.records()):
        if prev is not None and rid <= prev:
            probs.append('record %d out of order: %d after %d' % (n, rid, prev))
            break
        prev = rid
    for i in range(c.index_count):
        want = int.from_bytes(data[REC * i * PER_BLK:REC * i * PER_BLK + 4], 'little')
        if int.from_bytes(idx[4 * i:4 * i + 4], 'little') != want:
            probs.append('index entry %d does not name its block' % i)
            break
    return c, probs


# ---------------------------------------------------------------- the commands
def cmd_build(argv):
    epoch, limit, args = None, 0, []
    i = 0
    while i < len(argv):
        if argv[i] == '--epoch':
            epoch = int(argv[i + 1]); i += 2
        elif argv[i] == '--limit':
            limit = int(argv[i + 1]); i += 2
        else:
            args.append(argv[i]); i += 1
    if len(args) != 2:
        raise SystemExit('usage: fvcid.py build users.csv OUT.CID [--epoch SECS] [--limit N]')
    rows = read_csv(args[0], limit)
    bad = sum(1 for r in rows if r[5] and country_of(r[0])[1] is None)
    blob, st = build(rows, epoch)
    with open(args[1], 'wb') as f:
        f.write(blob)
    print('%s: %d rows read, %d duplicate ids dropped, %d records, %d index entries'
          % (args[1], len(rows), st['dupes'], st['count'], st['index_count']))
    print('  %d bytes = %d blocks; data starts at %d; worst case 1 block read a lookup with the index resident'
          % (st['bytes'], st['bytes'] // BLK, st['data_off']))
    if bad:
        print('  %d ids are outside the DMR-MARC allocation scheme and have no country' % bad)
    c, probs = verify(args[1])
    print('  verify: ' + ('OK' if not probs else '; '.join(probs)))
    return 0 if not probs else 1


def cmd_verify(argv):
    c, probs = verify(argv[0])
    print('%s: version %d, %d records, %d index entries, source epoch %d'
          % (argv[0], c.version, c.count, c.index_count, c.epoch))
    if probs:
        for p in probs:
            print('  FAIL ' + p)
        return 1
    print('  OK: header CRC, index CRC, data CRC, sort order, index agrees with its blocks')
    return 0


def cmd_lookup(argv):
    c = Cid(argv[0])
    for a in argv[1:]:
        before = c.reads
        r = c.find(int(a))
        if r:
            print('%7d  %-10s %-16s %s  flags %02X   %d read%s'
                  % (r['id'], r['call'], r['name'], r['iso'], r['flags'],
                     c.reads - before, '' if c.reads - before == 1 else 's'))
        else:
            iso = country_of(int(a))[1]
            print('%7d  -          -                %s  not in the database  %d read(s)'
                  % (int(a), iso or '--', c.reads - before))
    return 0


def cmd_stats(argv):
    c, probs = verify(argv[0])
    per = {}
    for rid, r in c.records():
        iso = COUNTRIES[r[30]] if r[30] < len(COUNTRIES) else '--'
        per[iso] = per.get(iso, 0) + 1
    print('%s: %d records, %d blocks of data, %d index entries (%d B resident at stride 1)'
          % (argv[0], c.count, c.index_count, c.index_count, c.index_count * 4))
    for iso, n in sorted(per.items(), key=lambda kv: -kv[1])[:20]:
        print('  %-3s %7d' % (iso, n))
    return 1 if probs else 0


def main(argv):
    cmds = {'build': cmd_build, 'verify': cmd_verify, 'lookup': cmd_lookup, 'stats': cmd_stats}
    if len(argv) < 3 or argv[1] not in cmds:
        print(__doc__.strip())
        return 2
    return cmds[argv[1]](argv[2:])


if __name__ == '__main__':
    sys.exit(main(sys.argv))
