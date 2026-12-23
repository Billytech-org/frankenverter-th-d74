"""tools/fvcs.py - the DMR id -> call sign table the ARM patch carries (caller ID layer 3 step d).

The C side (arm/patch/fv_csign.c, src/fv_csb.h) is tests/cs_test.c; this file holds the generator to its rules:
the encoding round-trips, the table never holds a 0xFF byte (so armbuild's local-RAM lint cannot fire on it, at
any alignment), the fixture's edge rows come out as documented, and the reference lookup agrees with the table on
every record. The same checks run on the real download when build/cid/raw/user.csv is present.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import itertools
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
import armbuild  # noqa: E402
import fvcs  # noqa: E402


def table_bytes(t):
    d = b''.join(v.to_bytes(4, 'little') for v in t['dir'])
    return d, t['lo'], t['call']


class Encoding(unittest.TestCase):
    def test_round_trip_every_length_and_the_extremes(self):
        calls = ['000', 'ZZZ', '0000', 'ZZZZ', 'N0CALL', 'ZZZZZZ', '000000', 'W1AW', 'N0AAA9', 'A0A', 'K9W']
        for n in range(3, 7):
            calls += [''.join(c) for c in itertools.islice(itertools.product('0Z9A', repeat=n), 200)]
        for c in calls:
            b = fvcs.encode_call(c)
            self.assertEqual(len(b), 4, c)
            self.assertNotIn(0xFF, b, c)
            self.assertEqual(fvcs.decode_call(b), c, c)

    def test_six_characters_fit_four_base_255_digits(self):
        self.assertLess(37 ** 6, 255 ** 4)
        self.assertEqual(fvcs.decode_call(fvcs.encode_call('ZZZZZZ')), 'ZZZZZZ')

    def test_page_low_bytes_never_reach_0xff(self):
        self.assertLessEqual(fvcs.PAGE, 255)
        self.assertEqual((fvcs.END - fvcs.BASE) % fvcs.PAGE, 0)


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = fvcs.build(fvcs.read_rows(fvcs.FIXTURE))

    def test_edge_rows(self):
        t = self.t
        self.assertEqual(fvcs.lookup(t, 3112345), 'N0CALL')          # the first of a duplicated id wins
        self.assertEqual(fvcs.lookup(t, 3100000), 'N0AAA')           # the first id of the range
        self.assertEqual(fvcs.lookup(t, 3179999), 'N0END')           # the last
        self.assertEqual(fvcs.lookup(t, 3100249), 'N0PGA')           # either side of a page boundary
        self.assertEqual(fvcs.lookup(t, 3100250), 'N0PGB')
        self.assertEqual(fvcs.lookup(t, 3100001), 'N0B')             # three characters
        self.assertEqual(fvcs.lookup(t, 3100500), 'N0LOWR')          # upper-cased
        for rid in (3180000, 3099999, 3101001, 3101002, 3101003, 2340001, 3300001, 3112346, 0, 2 ** 24):
            self.assertIsNone(fvcs.lookup(t, rid), rid)               # out of range, 7 chars, '/', empty, absent
        st = t['stats']
        self.assertEqual((st['count'], st['dupes'], st['bad_call']), (12, 1, 3))

    def test_directory_is_monotonic_and_complete(self):
        d = self.t['dir']
        self.assertEqual(len(d), fvcs.PAGES + 1)
        self.assertEqual(d[0], 0)
        self.assertEqual(d[-1], self.t['stats']['count'])
        self.assertTrue(all(a <= b for a, b in zip(d, d[1:])))

    def test_no_local_ram_word_at_any_alignment(self):
        for part in table_bytes(self.t):
            for k in range(4):
                self.assertEqual(armbuild.local_ram_words(b'\0' * k + part + b'\0' * 4), [])

    def test_header_carries_the_counts(self):
        text, t, sha = fvcs.header(fvcs.FIXTURE)
        self.assertIn('#define FV_CS_N     12u', text)
        self.assertIn('#define FV_CS_BASE  3100000u', text)
        self.assertIn(sha, text)

    def test_empty_table_builds_and_finds_nobody(self):
        """FV_CS_CSV=none (mkupdaters.sh --no-callsigns, make web-payload): a valid header with no call signs, so
        every id shows its number. This is what a build without the user's own RadioID download, and every
        distributed payload, carries."""
        text, t, _ = fvcs.header(fvcs.EMPTY)
        self.assertIn('#define FV_CS_N     0u', text)
        self.assertIn('none (empty table)', text)
        self.assertEqual(t['dir'], [0] * (fvcs.PAGES + 1))
        for rid in (3100000, 3112345, 3179999):
            self.assertIsNone(fvcs.lookup(t, rid))

    def test_source_is_the_fixture_unless_named(self):
        old = os.environ.pop('FV_CS_CSV', None)
        try:
            self.assertEqual(fvcs.source(), fvcs.FIXTURE)
            os.environ['FV_CS_CSV'] = '/x/user.csv'
            self.assertEqual(fvcs.source(), '/x/user.csv')
        finally:
            os.environ.pop('FV_CS_CSV', None)
            if old is not None:
                os.environ['FV_CS_CSV'] = old


@unittest.skipUnless(os.path.exists(fvcs.REAL), 'no build/cid/raw/user.csv: the real table is not checked')
class Real(unittest.TestCase):
    """The user's own RadioID table (never distributed): every record decodes to its source call sign, nothing trips the lint, and it fits the
    budget the plan set (~700 KB of the ARM patch region)."""
    @classmethod
    def setUpClass(cls):
        cls.rows = fvcs.read_rows(fvcs.REAL)
        cls.t = fvcs.build(cls.rows)

    def test_every_record(self):
        t, first = self.t, {}
        for rid, call in self.rows:
            if fvcs.BASE <= rid < fvcs.END and rid not in first:
                first[rid] = call
        for rid, call in first.items():
            want = call if fvcs.CALL_RE.match(call) else None
            self.assertEqual(fvcs.lookup(t, rid), want, rid)
        self.assertEqual(t['stats']['count'], sum(1 for c in first.values() if fvcs.CALL_RE.match(c)))

    def test_lint_and_size(self):
        self.assertNotIn(0xFF, self.t['lo'])
        self.assertNotIn(0xFF, self.t['call'])
        for part in table_bytes(self.t):
            for k in range(4):
                self.assertEqual(armbuild.local_ram_words(b'\0' * k + part + b'\0' * 4), [])
        self.assertLess(self.t['stats']['bytes'], 700 * 1024)


def nx_bytes(t):
    return table_bytes(t) + (t['cc'],)


class NxdnFixture(unittest.TestCase):
    """The NXDN unit id -> call sign + country table (docs/CALLERID.md section 6.2), from the synthetic fixture."""
    @classmethod
    def setUpClass(cls):
        cls.t = fvcs.build_nx(fvcs.read_rows(fvcs.NX_FIXTURE, country=True))

    def test_edge_rows(self):
        t = self.t
        self.assertEqual(fvcs.lookup(t, 12346), 'N0NXA')             # the first of a duplicated id wins
        self.assertEqual(fvcs.lookup(t, 1), 'N0ONE')
        self.assertEqual(fvcs.lookup(t, 249), 'N0PGA')               # either side of a page boundary
        self.assertEqual(fvcs.lookup(t, 250), 'N0PGB')
        self.assertEqual(fvcs.lookup(t, 500), 'N0LOWR')
        self.assertEqual(fvcs.lookup(t, 65499), 'N0PGZ')             # either side of the last page's start
        self.assertEqual(fvcs.lookup(t, 65500), 'N0LPG')
        self.assertEqual(fvcs.lookup(t, 65535), 'N0END')             # the last id of the 16-bit space
        for rid in (0, 12345, 1001, 1002, 1003, 65536, 65749, 2 ** 24, 3112345):
            self.assertIsNone(fvcs.lookup(t, rid), rid)               # absent, 7 chars, '/', empty, out of range
        st = t['stats']
        self.assertEqual((st['count'], st['dupes'], st['bad_call'], st['out_of_range']), (13, 1, 3, 1))

    def test_countries(self):
        cc = sorted({c for _, c in fvcs.fvflag.MCC})
        num = lambda iso: 1 + cc.index(iso)
        t = self.t
        self.assertEqual(fvcs.country(t, 12346), num('US'))
        self.assertEqual(fvcs.country(t, 12347), num('DE'))
        self.assertEqual(fvcs.country(t, 12348), num('GB'))
        self.assertEqual(fvcs.country(t, 30000), num('PR'))
        self.assertEqual(fvcs.country(t, 12349), 0)                   # 'Atlantis': in the table, no country
        self.assertEqual(fvcs.lookup(t, 12349), 'N0NXD')
        self.assertEqual(fvcs.country(t, 12345), 0)                   # not in the table
        self.assertEqual(t['stats']['no_country'], 1)
        self.assertLess(max(t['cc']), 0xFF)
        self.assertLessEqual(len(cc) + 1, 0xFE)

    def test_every_radioid_name_maps_to_a_country_of_the_table(self):
        for name in fvcs.fvflag.RADIOID_COUNTRY:
            self.assertGreater(fvcs.fvflag.country_number(name), 0, name)

    def test_directory(self):
        d = self.t['dir']
        self.assertEqual(len(d), fvcs.NX_PAGES + 1)
        self.assertEqual((d[0], d[-1]), (0, self.t['stats']['count']))
        self.assertTrue(all(a <= b for a, b in zip(d, d[1:])))
        self.assertGreaterEqual(fvcs.NX_PAGES * fvcs.PAGE, fvcs.NX_END)

    def test_no_local_ram_word_at_any_alignment(self):
        for part in nx_bytes(self.t):
            for k in range(4):
                self.assertEqual(armbuild.local_ram_words(b'\0' * k + part + b'\0' * 4), [])
        for part in nx_bytes(self.t)[1:]:
            self.assertNotIn(0xFF, part)

    def test_header_and_empty(self):
        text, t, sha = fvcs.nx_header(fvcs.NX_FIXTURE)
        self.assertIn('#define FV_NX_N     13u', text)
        self.assertIn('#define FV_NX_PAGES 263u', text)
        self.assertIn('fv_nx_cc[13]', text)
        self.assertIn(sha, text)
        text, t, _ = fvcs.nx_header(fvcs.EMPTY)
        self.assertIn('#define FV_NX_N     0u', text)
        self.assertEqual(t['dir'], [0] * (fvcs.NX_PAGES + 1))
        self.assertIsNone(fvcs.lookup(t, 12346))

    def test_source_is_the_fixture_unless_named(self):
        old = os.environ.pop('FV_NXDN_CSV', None)
        try:
            self.assertEqual(fvcs.nx_source(), fvcs.NX_FIXTURE)
            os.environ['FV_NXDN_CSV'] = 'none'
            self.assertEqual(fvcs.nx_source(), fvcs.EMPTY)
        finally:
            os.environ.pop('FV_NXDN_CSV', None)
            if old is not None:
                os.environ['FV_NXDN_CSV'] = old

    def test_fixture_is_synthetic(self):
        for row in fvcs.read_rows(fvcs.NX_FIXTURE):
            self.assertTrue(row[1] == '' or row[1].startswith('N0'), row)


@unittest.skipUnless(os.path.exists(fvcs.NX_REAL), 'no build/cid/raw/nxdn.csv: the real NXDN table is not checked')
class NxdnReal(unittest.TestCase):
    """The user's own RadioID nxdn.csv: every record decodes, the lint holds, and it costs what section 6.2 says."""
    @classmethod
    def setUpClass(cls):
        cls.rows = fvcs.read_rows(fvcs.NX_REAL, country=True)
        cls.t = fvcs.build_nx(cls.rows)

    def test_every_record(self):
        first = {}
        for rid, call, ctry in self.rows:
            if 0 <= rid < 65536 and rid not in first:
                first[rid] = (call, ctry)
        for rid, (call, ctry) in first.items():
            ok = bool(fvcs.CALL_RE.match(call))
            self.assertEqual(fvcs.lookup(self.t, rid), call if ok else None, rid)
            if ok:
                self.assertEqual(fvcs.country(self.t, rid), fvcs.fvflag.country_number(ctry), rid)

    def test_lint_and_size(self):
        for part in nx_bytes(self.t)[1:]:
            self.assertNotIn(0xFF, part)
        for part in nx_bytes(self.t):
            for k in range(4):
                self.assertEqual(armbuild.local_ram_words(b'\0' * k + part + b'\0' * 4), [])
        self.assertLess(self.t['stats']['bytes'], 256 * 1024)


if __name__ == '__main__':
    unittest.main()
