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


if __name__ == '__main__':
    unittest.main()
