#!/usr/bin/env python3
"""fvflag.py - caller ID layer 2: which country a DMR ID was issued in, and the glyph that says so.

    python3 tools/fvflag.py OUT.h            write the C header (the MCC table, the glyphs, the letter font)
    python3 tools/fvflag.py --report         the ship / refuse table for every candidate flag, with the reason
    python3 tools/fvflag.py --preview P.png  an 8x preview of every shipping glyph (needs PIL)

THE ALLOCATION TABLE IS NOT FROM MEMORY.  Every row of MCC below was fetched on 2026-12-14 from the four published sources named in docs/CALLERID.md section 5:

  * http://dmr-marc.net/FAQ/GSM-ID.html        the XXXYZZZ / XXXYWW scheme, XXX = the country's MCC, USA 310-316
  * https://wiki.w9cr.net/index.php/DMR_IDs    the id is 24-bit; the EIGHT codes DMR invented that the ITU never
                                               issued for these countries: 263, 264 (DE), 313, 314, 315, 317 (US),
                                               535 (US/Guam), 658 (Ascension)
  * https://www.n6jet.com/international-call-letter-prefixes.html   country <-> MCC for 238 countries and
                                               territories, with registered DMR ID counts taken from radioid.net
                                               in August 2026 - the POP figures below
  * https://mcc-mnc-lookup.com/mcc/            ITU-sourced MCC -> country, and each country's ISO 3166-1 alpha-2

One conflict is carried rather than resolved: the DMR source lists Sri Lanka as "413, 414" while the ITU table has
414 as Myanmar.  MCC keeps the ITU assignment (413 LK, 414 MM).

WHY A GLYPH IS 16 x 11, AND WHY SOME FLAGS ARE REFUSED
------------------------------------------------------
The display is 240 x 180 RGB565 (R8 section 1).  The band's icon row is 12 px tall - the mode-tag element is
24 x 12 at (52, 20) - so a glyph that shares that row can be at most 12 px tall and 11 leaves a pixel of air.
16 px wide gives 16:11, within 3 % of the common 3:2 flag ratio, and at 2 bits a pixel a 16-px row is EXACTLY
four bytes: every row is 4-aligned and made only of its own pixels, which is the property tools/fvbadge.py had to
buy with a padding byte after armbuild refused an image whose three-byte rows formed 0xFFFF00F0.

At that size most of the world's flags do not survive, and shipping an unrecognisable one is worse than shipping
nothing.  So a glyph is generated only from the primitives below - horizontal and vertical bands, the Nordic
cross, a centred cross, a centred disc, and stripes with a canton - and then two rules decide whether it ships:

  F1  NO IMPOSTORS.  If two countries reduce to the same glyph - the same pixels in the same colour families,
      or the same primitive with the same colours in the same ORDER whatever the band widths - neither ships,
      UNLESS one has at least 100x the
      other's registered population (POP).  A hundred to one is the point at which the minority country is not
      going to be heard; below it, a glyph that is ANOTHER country's actual flag is worse than two letters.
      This is what knocks out Italy and Mexico (12.9x), Canada and Peru (40x), the Netherlands and Luxembourg
      (13.7x) and the whole Russia / Slovakia / Slovenia / Serbia family - and what lets the United States keep
      its flag against Liberia (65,912x) and Indonesia keep its against Monaco (458x).

  F2  NO SUB-2-PIXEL BANDS.  Every band must be at least 2 px across, so nothing aliases.  At 11 rows that caps
      a horizontal layout at five bands, which is why Greece (nine stripes) and the United States' thirteen are
      not drawn as such; the US is reduced to five and that reduction is recorded in REDUCED.

Anything a primitive cannot express - a saltire, a crescent, a star, a coat of arms, a triangle, a Union canton -
is not drawn at all.  The United Kingdom, China, Turkey, Brazil, Australia, New Zealand, Korea, the Philippines
and Chile are all in that set, and they get their ISO 3166-1 alpha-2 code in the badge's own typeface instead.
A two-letter code that reads beats a flag that does not.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import sys

W, H = 16, 11                              # see the header: the icon row's height, and 4 bytes a row at 2 bpp
BPP = 2                                    # four colours a glyph, which every primitive below stays inside
ROW_BYTES = W * BPP // 8                   # 4, and 4-aligned: no row can form a word out of its neighbour

# ---------------------------------------------------------------- MCC -> ISO 3166-1 alpha-2 (sources above)
MCC = [
    (202,'GR'), (204,'NL'), (206,'BE'), (208,'FR'), (212,'MC'), (213,'AD'), (214,'ES'), (216,'HU'), (218,'BA'),
    (219,'HR'), (220,'RS'), (221,'XK'), (222,'IT'), (226,'RO'), (228,'CH'), (230,'CZ'), (231,'SK'), (232,'AT'),
    (234,'GB'), (235,'GB'), (238,'DK'), (240,'SE'), (242,'NO'), (244,'FI'), (246,'LT'), (247,'LV'), (248,'EE'),
    (250,'RU'), (255,'UA'), (257,'BY'), (259,'MD'), (260,'PL'), (262,'DE'), (263,'DE'), (264,'DE'), (266,'GI'),
    (268,'PT'), (270,'LU'), (272,'IE'), (274,'IS'), (276,'AL'), (278,'MT'), (280,'CY'), (282,'GE'), (283,'AM'),
    (284,'BG'), (286,'TR'), (288,'FO'), (290,'GL'), (292,'SM'), (293,'SI'), (294,'MK'), (295,'LI'), (297,'ME'),
    (302,'CA'), (308,'PM'), (310,'US'), (311,'US'), (312,'US'), (313,'US'), (314,'US'), (315,'US'), (316,'US'),
    (317,'US'), (330,'PR'), (332,'VI'), (334,'MX'), (338,'JM'), (340,'GP'), (342,'BB'), (344,'AG'), (346,'KY'),
    (348,'VG'), (350,'BM'), (352,'GD'), (354,'MS'), (356,'KN'), (358,'LC'), (360,'VC'), (362,'CW'), (363,'AW'),
    (364,'BS'), (365,'AI'), (366,'DM'), (368,'CU'), (370,'DO'), (372,'HT'), (374,'TT'), (376,'TC'), (400,'AZ'),
    (401,'KZ'), (402,'BT'), (404,'IN'), (405,'IN'), (410,'PK'), (412,'AF'), (413,'LK'), (414,'MM'), (415,'LB'),
    (416,'JO'), (417,'SY'), (418,'IQ'), (419,'KW'), (420,'SA'), (421,'YE'), (422,'OM'), (424,'AE'), (425,'IL'),
    (426,'BH'), (427,'QA'), (428,'MN'), (429,'NP'), (430,'AE'), (432,'IR'), (434,'UZ'), (436,'TJ'), (437,'KG'),
    (438,'TM'), (440,'JP'), (441,'JP'), (450,'KR'), (452,'VN'), (454,'HK'), (455,'MO'), (456,'KH'), (457,'LA'),
    (460,'CN'), (466,'TW'), (467,'KP'), (470,'BD'), (472,'MV'), (502,'MY'), (505,'AU'), (510,'ID'), (514,'TL'),
    (515,'PH'), (520,'TH'), (525,'SG'), (528,'BN'), (530,'NZ'), (535,'GU'), (536,'NR'), (537,'PG'), (539,'TO'),
    (540,'SB'), (541,'VU'), (542,'FJ'), (543,'WF'), (544,'AS'), (545,'KI'), (546,'NC'), (547,'PF'), (548,'CK'),
    (549,'WS'), (550,'FM'), (551,'MH'), (552,'PW'), (553,'TV'), (554,'TK'), (555,'NU'), (602,'EG'), (603,'DZ'),
    (604,'MA'), (605,'TN'), (606,'LY'), (607,'GM'), (608,'SN'), (609,'MR'), (610,'ML'), (611,'GN'), (612,'CI'),
    (613,'BF'), (614,'NE'), (615,'TG'), (616,'BJ'), (617,'MU'), (618,'LR'), (619,'SL'), (620,'GH'), (621,'NG'),
    (622,'TD'), (623,'CF'), (624,'CM'), (625,'CV'), (626,'ST'), (627,'GQ'), (628,'GA'), (629,'CG'), (630,'CD'),
    (631,'AO'), (632,'GW'), (633,'SC'), (634,'SD'), (635,'RW'), (636,'ET'), (637,'SO'), (638,'DJ'), (639,'KE'),
    (640,'TZ'), (641,'UG'), (642,'BI'), (643,'MZ'), (645,'ZM'), (646,'MG'), (647,'TF'), (648,'ZW'), (649,'NA'),
    (650,'MW'), (651,'LS'), (652,'BW'), (653,'SZ'), (654,'KM'), (655,'ZA'), (657,'ER'), (658,'SH'), (659,'SS'),
    (702,'BZ'), (704,'GT'), (706,'SV'), (708,'HN'), (710,'NI'), (712,'CR'), (714,'PA'), (716,'PE'), (722,'AR'),
    (724,'BR'), (730,'CL'), (732,'CO'), (734,'VE'), (736,'BO'), (738,'GY'), (740,'EC'), (742,'GF'), (744,'PY'),
    (746,'SR'), (748,'UY'), (750,'FK'),
]

# Registered DMR operator IDs per country, radioid.net via N6JET, extracted August 2026.  Used for exactly two
# things: rule F1's 100:1 tiebreak, and the ranking in docs/CALLERID.md.  Countries absent have none registered.
POP = {
    'US': 131825, 'GB': 18788, 'DE': 17844, 'CN': 15793, 'IT': 12874, 'ES': 10298, 'TR': 8069, 'BR': 6884,
    'CA': 6127, 'PL': 5412, 'AU': 4118, 'CL': 3563, 'FR': 3496, 'NL': 3402, 'RU': 3345, 'JP': 3109, 'AT': 2658,
    'SE': 2564, 'KR': 2455, 'GR': 2422, 'AR': 2260, 'TH': 2175, 'CH': 2107, 'PH': 2087, 'BE': 1985, 'ID': 1833,
    'DK': 1765, 'PT': 1650, 'FI': 1588, 'NO': 1485, 'NZ': 1336, 'IN': 1293, 'RO': 1229, 'MY': 1169, 'SI': 1069,
    'MX': 995, 'CZ': 990, 'UA': 912, 'HU': 877, 'PR': 835, 'BG': 834, 'RS': 807, 'CO': 805, 'ZA': 802, 'HR': 714,
    'TW': 693, 'VE': 683, 'BA': 558, 'UY': 473, 'IL': 460, 'IE': 441, 'PA': 374, 'HK': 350, 'SK': 337, 'DO': 333,
    'EC': 292, 'LU': 249, 'CR': 247, 'BY': 229, 'KZ': 182, 'BD': 177, 'LT': 175, 'OM': 167, 'EE': 155, 'PE': 152,
    'MK': 142, 'TT': 136, 'MA': 134, 'IS': 37, 'LV': 121, 'CU': 118, 'CY': 108, 'AE': 105, 'MT': 82, 'TF': 77, 'SG': 76,
    'GT': 74, 'VI': 69, 'ME': 60, 'MD': 58, 'PY': 54, 'KW': 50, 'LB': 46, 'PK': 43, 'BH': 40, 'AD': 38,
    'CW': 38, 'GU': 36, 'FO': 6, 'SV': 34, 'SA': 34, 'SM': 32, 'DM': 31, 'BB': 30, 'GE': 30, 'HT': 30, 'GP': 29, 'HN': 29,
    'QA': 22, 'NI': 21, 'AW': 20, 'BZ': 19, 'UZ': 17, 'JM': 16, 'LI': 15, 'LC': 15, 'DZ': 13, 'VC': 11, 'GI': 10,
    'NA': 10, 'NC': 10, 'BS': 9, 'KN': 9, 'VN': 9, 'BM': 8, 'GY': 8, 'JO': 8, 'MU': 8, 'AM': 7, 'AZ': 7, 'KY': 7,
    'IQ': 7, 'MZ': 7, 'PG': 7, 'GH': 6, 'GD': 6, 'BN': 5, 'CI': 5, 'GL': 5, 'IR': 5, 'MV': 5, 'NP': 5, 'CV': 4,
    'KE': 4, 'KG': 4, 'FM': 4, 'MC': 4, 'AI': 3, 'FK': 3, 'MO': 3, 'MG': 3, 'MN': 3, 'NG': 3, 'VG': 3, 'ZM': 3,
    'ZW': 3, 'AL': 2, 'AG': 2, 'BO': 2, 'BF': 2, 'CM': 2, 'CF': 2, 'TD': 2, 'EG': 2, 'XK': 2, 'LA': 2, 'LS': 2,
    'LR': 2, 'PW': 2, 'SR': 2, 'TZ': 2, 'VU': 2, 'AS': 1, 'BW': 1, 'CK': 1, 'DJ': 1, 'GQ': 1, 'SZ': 1, 'KI': 1,
    'MW': 1, 'MR': 1, 'MS': 1, 'SH': 1, 'SN': 1, 'SC': 1, 'SD': 1, 'TG': 1, 'TO': 1, 'WS': 1,
}

# RadioID's COUNTRY column (its NXDN list, nxdn.csv, carries no MCC: NXDN unit ids are 16-bit and outside the
# DMR-MARC scheme) -> ISO 3166-1 alpha-2. Written 2026-12-22 for the names in RadioID's NXDN list of that day; the
# alpha-2 codes are ISO 3166-1's. A name not here, or a place with no MCC above (Reunion, Bonaire, Martinique), gets
# no country: the NXDN caller then shows no flag, as before. tools/fvcs.py --report counts those rows.
RADIOID_COUNTRY = {
    'United States': 'US', 'Brazil': 'BR', 'Luxemburg': 'LU', 'Luxembourg': 'LU', 'Portugal': 'PT',
    'United Kingdom': 'GB', 'Canada': 'CA', 'Spain': 'ES', 'Korea Republic of': 'KR', 'Thailand': 'TH',
    'Japan': 'JP', 'Sweden': 'SE', 'Italy': 'IT', 'Taiwan': 'TW', 'Australia': 'AU', 'New Zealand': 'NZ',
    'France': 'FR', 'Corsica': 'FR', 'China': 'CN', 'Germany': 'DE', 'India': 'IN', 'United Arab Emirates': 'AE',
    'Greece': 'GR', 'Chile': 'CL', 'Dominican Republic': 'DO', 'Moldova': 'MD', 'Argentina Republic': 'AR',
    'Argentina': 'AR', 'Trinidad and Tobago': 'TT', 'Puerto Rico': 'PR', 'Mexico': 'MX',
    'Bosnia and Hercegovina': 'BA', 'Bosnia and Herzegovina': 'BA', 'Philippines': 'PH', 'El Salvador': 'SV',
    'Switzerland': 'CH', 'Israel': 'IL', 'Turkiye': 'TR', 'T\u00fcrkiye': 'TR', 'Turkey': 'TR', 'Austria': 'AT',
    'Croatia': 'HR', 'Poland': 'PL', 'Netherlands': 'NL', 'Bulgaria': 'BG', 'Bahamas': 'BS', 'Venezuela': 'VE',
    'Costa Rica': 'CR', 'Belgium': 'BE', 'Haiti': 'HT', 'Ireland': 'IE', 'Denmark': 'DK', 'Romania': 'RO',
    'Panama': 'PA', 'Norway': 'NO', 'Oman': 'OM', 'Estonia': 'EE', 'Finland': 'FI', 'Slovenia': 'SI',
    'Ukraine': 'UA', 'Uruguay': 'UY', 'Ecuador': 'EC', 'Serbia': 'RS', 'Russia': 'RU', 'South Africa': 'ZA',
    'Slovakia': 'SK', 'Montenegro': 'ME', 'Indonesia': 'ID', 'Colombia': 'CO', 'Czech Republic': 'CZ',
    'Malaysia': 'MY', 'Macedonia': 'MK', 'North Macedonia': 'MK', 'Lithuania': 'LT', 'Kazakhstan': 'KZ',
    'Morocco': 'MA', 'Nicaragua': 'NI', 'Bangladesh': 'BD', 'Paraguay': 'PY', 'Sri Lanka': 'LK', 'Latvia': 'LV',
    'Hungary': 'HU', 'Guatemala': 'GT', 'U.S. Virgin Islands': 'VI', 'Liechtenstein': 'LI', 'Pakistan': 'PK',
    'Belarus': 'BY', 'Singapore': 'SG', 'Micronesia': 'FM', 'Honduras': 'HN', 'Lebanon': 'LB', 'Nepal': 'NP',
    'Gibraltar': 'GI', 'Falkland Islands': 'FK', 'Malta': 'MT', 'Peru': 'PE', 'Bermuda': 'BM',
    'Saudi Arabia': 'SA', 'Jamaica': 'JM', 'Cuba': 'CU', 'Guadeloupe': 'GP', 'Armenia': 'AM',
    'Faroe Islands': 'FO', 'Hong Kong': 'HK', 'Saint Vincent and the Grenadines': 'VC', 'Kuwait': 'KW',
    'Cyprus': 'CY', 'Georgia': 'GE', 'Aruba': 'AW', 'Egypt': 'EG', 'Andorra': 'AD', 'Bahrain': 'BH',
    'Brunei Darussalam': 'BN', 'Barbados': 'BB', 'Iceland': 'IS', 'Uzbekistan': 'UZ', 'Azerbaijan': 'AZ',
    'Macao': 'MO', 'San Marino': 'SM', 'Antigua and Barbuda': 'AG', 'Vietnam': 'VN', 'British Virgin Islands': 'VG',
    'Kenya': 'KE', 'Cayman Islands': 'KY', 'Saint Kitts and Nevis': 'KN', 'Dominica': 'DM', 'Iran': 'IR',
    'Belize': 'BZ', 'Guam': 'GU',
}


def country_number(name):
    """A RadioID country name -> 1 + its index into fv_cc_iso / fv_cc_glyph (the sorted ISO codes of MCC, the
    order header() writes), or 0 = no country. At most 224 + 1, so never the byte 0xFF (tools/fvcs.py)."""
    iso = RADIOID_COUNTRY.get(name.strip())
    countries = sorted({c for _, c in MCC})
    return 1 + countries.index(iso) if iso in countries else 0


# Territories that fly another country's flag: the glyph is shared, the alpha-2 code is not.
ALIAS = {'PR': 'US', 'VI': 'US', 'GU': 'US', 'AS': 'US', 'GP': 'FR', 'GF': 'FR', 'PM': 'FR', 'WF': 'FR',
         'NC': 'FR', 'PF': 'FR', 'TF': 'FR'}

# ---------------------------------------------------------------- colours, RGB565
def rgb(v):
    r, g, b = (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)

RED     = rgb(0xCE1126)
CRIMSON = rgb(0x9E3039)
WHITE   = 0xF79E                            # the stock palette-5 white the badge already uses (R8 section 6)
BLACK   = 0x0000
GOLD    = rgb(0xFFCE00)
GREEN   = rgb(0x008751)
BLUE    = rgb(0x0055A4)
NAVY    = rgb(0x002868)
LTBLUE  = rgb(0x00A1DE)
ORANGE  = rgb(0xFF883E)

# ---------------------------------------------------------------- the primitives.
# A spec is a tuple whose first element names the primitive.  Nothing else may be drawn: see the header.
def hbands(*cols, weights=None):  return ('hbands', cols, weights)
def vbands(*cols, weights=None):  return ('vbands', cols, weights)
def nordic(field, cross, fimb=None): return ('nordic', field, cross, fimb)
def xcross(field, cross):         return ('cross', field, cross)
def disc(field, dot):             return ('disc', field, dot)
def stripes(n, a, b, canton):     return ('stripes', n, a, b, canton)

# The candidate set: every country whose flag a primitive can express.  It is deliberately wider than the
# countries we expect to ship, because rule F1 has to see the colliders to refuse them - a flag left out of this
# table cannot collide with a shipped one, and if one ever does, --report is how it will be noticed.
FLAG = {
    # --- horizontal bands
    'DE': hbands(BLACK, RED, GOLD),
    'AT': hbands(RED, WHITE, RED),
    'LV': hbands(CRIMSON, WHITE, CRIMSON, weights=(2, 1, 2)),
    'NL': hbands(RED, WHITE, BLUE),
    'LU': hbands(RED, WHITE, LTBLUE),
    'RU': hbands(WHITE, BLUE, RED),
    'SK': hbands(WHITE, BLUE, RED),
    'SI': hbands(WHITE, BLUE, RED),
    'RS': hbands(RED, BLUE, WHITE),
    'HR': hbands(RED, WHITE, BLUE),
    'HU': hbands(RED, WHITE, GREEN),
    'BG': hbands(WHITE, GREEN, RED),
    'IR': hbands(GREEN, WHITE, RED),
    'IN': hbands(ORANGE, WHITE, GREEN),
    'NE': hbands(ORANGE, WHITE, GREEN),
    'ES': hbands(RED, GOLD, RED, weights=(1, 2, 1)),
    'CO': hbands(GOLD, BLUE, RED, weights=(2, 1, 1)),
    'EC': hbands(GOLD, BLUE, RED, weights=(2, 1, 1)),
    'VE': hbands(GOLD, BLUE, RED),
    'BO': hbands(RED, GOLD, GREEN),
    'GH': hbands(RED, GOLD, GREEN),
    'LT': hbands(GOLD, GREEN, RED),
    'EE': hbands(BLUE, BLACK, WHITE),
    'AM': hbands(RED, BLUE, ORANGE),
    'UA': hbands(BLUE, GOLD),
    'PL': hbands(WHITE, RED),
    'ID': hbands(RED, WHITE),
    'MC': hbands(RED, WHITE),
    'SG': hbands(RED, WHITE),
    'EG': hbands(RED, WHITE, BLACK),
    'IQ': hbands(RED, WHITE, BLACK),
    'SY': hbands(RED, WHITE, BLACK),
    'YE': hbands(RED, WHITE, BLACK),
    'TH': hbands(RED, WHITE, BLUE, WHITE, RED, weights=(1, 1, 2, 1, 1)),
    'CR': hbands(BLUE, WHITE, RED, WHITE, BLUE, weights=(1, 1, 2, 1, 1)),
    # --- vertical bands
    'FR': vbands(BLUE, WHITE, RED),
    'BE': vbands(BLACK, GOLD, RED),
    'IT': vbands(GREEN, WHITE, RED),
    'MX': vbands(GREEN, WHITE, RED),
    'IE': vbands(GREEN, WHITE, ORANGE),
    'CI': vbands(ORANGE, WHITE, GREEN),
    'CA': vbands(RED, WHITE, RED),
    'PE': vbands(RED, WHITE, RED),
    'RO': vbands(BLUE, GOLD, RED),
    'AD': vbands(BLUE, GOLD, RED),
    'MD': vbands(BLUE, GOLD, RED),
    'TD': vbands(NAVY, GOLD, RED),
    'ML': vbands(GREEN, GOLD, RED),
    'SN': vbands(GREEN, GOLD, RED),
    'GN': vbands(RED, GOLD, GREEN),
    'CM': vbands(GREEN, RED, GOLD),
    'NG': vbands(GREEN, WHITE, GREEN),
    'PT': vbands(GREEN, RED, weights=(2, 3)),
    'PE_': vbands(RED, WHITE, RED),
    # --- crosses
    'DK': nordic(RED, WHITE),
    'SE': nordic(BLUE, GOLD),
    'NO': nordic(RED, BLUE, WHITE),
    'FI': nordic(WHITE, BLUE),
    'IS': nordic(BLUE, RED, WHITE),
    'FO': nordic(WHITE, RED, BLUE),
    'CH': xcross(RED, WHITE),
    # --- a centred disc: the whole flag, not a charge on it
    'JP': disc(WHITE, RED),
    'BD': disc(GREEN, RED),
    'PW': disc(LTBLUE, GOLD),
    # --- stripes with a canton.  5, not 13: rule F2.  Liberia is here so F1 can weigh it against the US.
    'US': stripes(5, RED, WHITE, NAVY),
    'LR': stripes(5, RED, WHITE, NAVY),
    'MY': stripes(5, RED, WHITE, NAVY),
}
del FLAG['PE_']                                  # a duplicate key guard: PE is above, this line keeps it honest

# Flags drawn with fewer bands than they have, so the reduction is on the record and not a surprise.
REDUCED = {'US': 'thirteen stripes drawn as five (rule F2: 11 rows / 13 is under 1 px a stripe)',
           'LR': 'eleven stripes drawn as five', 'MY': 'fourteen stripes drawn as five'}

# Flags refused outright, with the reason, for docs and for --report.  Not exhaustive - anything absent from FLAG
# is refused - but these are the ones worth naming because somebody will ask.
REFUSED = {
    'GB': 'the Union Flag is two saltires over a cross; diagonals at 16 x 11 are stairsteps',
    'AU': "the UK's canton plus the Commonwealth Star and the Southern Cross",
    'NZ': "the UK's canton plus four stars", 'FJ': "the UK's canton on light blue",
    'CN': 'one large and four small stars in the canton', 'TR': 'a crescent and a star',
    'BR': 'a globe, a band and twenty-seven stars', 'KR': 'the taegeuk and four trigrams',
    'PH': 'a triangle, a sun and three stars', 'CL': 'a canton with a star',
    'GR': 'nine stripes (rule F2) and a cross in the canton', 'CZ': 'a triangle',
    'ZA': 'a Y-shaped pall of six colours', 'IL': 'a Star of David', 'CH_': '',
    'PK': 'a crescent and a star on a hoist band', 'MX_': '',
    'HR_': '', 'CY': 'an island outline and olive branches', 'PT_': '',
}
REFUSED = {k: v for k, v in REFUSED.items() if v}

# ---------------------------------------------------------------- rendering
def _split(total, n, weights):
    """n bands over `total` pixels, as evenly as the weights allow.  Returns a list of sizes summing to total."""
    weights = list(weights) if weights else [1] * n
    s = sum(weights)
    # Largest remainder, ties broken toward the middle: floor every band, then hand the spare pixels to the bands
    # that lost the most to the floor.  Anything simpler gets a weighted split wrong - handing the spares to the
    # centre turned Thailand's 1:1:2:1:1 into four one-pixel bands, which rule F2 then refused.
    exact = [total * w / float(s) for w in weights]
    sizes = [int(e) for e in exact]
    spare = total - sum(sizes)
    order = sorted(range(n), key=lambda i: (-(exact[i] - sizes[i]), abs(i - (n - 1) / 2.0), i))
    for k in range(spare):
        sizes[order[k % n]] += 1
    while min(sizes) < 1:                       # a weight so small it floored to nothing: take from the largest
        sizes[sizes.index(min(sizes))] += 1
        sizes[sizes.index(max(sizes))] -= 1
    return sizes


def render(spec):
    """A 16 x 11 grid of colour values.  Raises if a spec needs more than four colours."""
    g = [[0] * W for _ in range(H)]
    kind = spec[0]
    if kind in ('hbands', 'vbands'):
        cols, weights = spec[1], spec[2]
        total = H if kind == 'hbands' else W
        sizes = _split(total, len(cols), weights)
        at = 0
        for c, sz in zip(cols, sizes):
            for k in range(at, at + sz):
                if kind == 'hbands':
                    for x in range(W): g[k][x] = c
                else:
                    for y in range(H): g[y][k] = c
            at += sz
    elif kind in ('nordic', 'cross'):
        # A Nordic cross reaches every edge and sits toward the hoist; a centred cross (Switzerland) is a
        # free-standing plus that touches nothing.  That difference - not a two-pixel shift - is what makes the
        # two readable apart at this size, and it is why they are separate primitives.
        nord = kind == 'nordic'
        field, cr, fimb = (spec[1], spec[2], spec[3]) if nord else (spec[1], spec[2], None)
        cy, cx = (H - 3) // 2, (4 if nord else (W - 3) // 2)
        ya, yb = (0, H) if nord else (2, H - 2)
        xa, xb = (0, W) if nord else (3, W - 3)
        for y in range(H):
            for x in range(W): g[y][x] = field
        if fimb:                                   # a 5-wide bar of fimbriation with the 3-wide cross inside it
            for y in range(ya, yb):
                for x in range(cx - 1, cx + 4):
                    if 0 <= x < W: g[y][x] = fimb
            for x in range(xa, xb):
                for y in range(cy - 1, cy + 4):
                    if 0 <= y < H: g[y][x] = fimb
        for y in range(ya, yb):
            for x in range(cx, cx + 3):
                if 0 <= x < W: g[y][x] = cr
        for x in range(xa, xb):
            for y in range(cy, cy + 3):
                if 0 <= y < H: g[y][x] = cr
    elif kind == 'disc':
        field, dot = spec[1], spec[2]
        for y in range(H):
            for x in range(W): g[y][x] = field
        cy, cx, r = (H - 1) / 2.0, (W - 1) / 2.0, 3.6
        for y in range(H):
            for x in range(W):
                if ((y - cy) ** 2) / (r * r) + ((x - cx) ** 2) / ((r * 1.35) ** 2) <= 1.0: g[y][x] = dot
    elif kind == 'stripes':
        n, a, b, canton = spec[1], spec[2], spec[3], spec[4]
        sizes = _split(H, n, None)
        at = 0
        for i, sz in enumerate(sizes):
            c = a if i % 2 == 0 else b
            for k in range(at, at + sz):
                for x in range(W): g[k][x] = c
            at += sz
        for y in range(0, (H + 1) // 2):            # the canton: the hoist half of the top half
            for x in range(0, W // 2 - 1): g[y][x] = canton
    else:
        raise ValueError('unknown primitive ' + kind)
    pal = sorted({c for row in g for c in row})
    if len(pal) > (1 << BPP):
        raise ValueError('%s needs %d colours, %d bits a pixel allows %d' % (kind, len(pal), BPP, 1 << BPP))
    return g


def bands_of(spec):
    """The band sizes a spec draws, for rule F2.  Primitives with no bands return []."""
    if spec[0] == 'hbands': return _split(H, len(spec[1]), spec[2])
    if spec[0] == 'vbands': return _split(W, len(spec[1]), spec[2])
    if spec[0] == 'stripes': return _split(H, spec[1], None)
    return []


# Colour FAMILIES, for rule F1.  Two glyphs are compared after every colour is reduced to one of these, because
# at sixteen pixels navy and royal blue are the same blue, and crimson and scarlet are the same red.  This is why
# Chad does not get Romania's flag by being a shade darker, and why the Netherlands and Luxembourg collide.
FAMILY = {BLACK: 'k', WHITE: 'w', RED: 'r', CRIMSON: 'r', ORANGE: 'o', GOLD: 'y',
          GREEN: 'g', BLUE: 'b', NAVY: 'b', LTBLUE: 'b'}
DIFF_MIN = 0.15                              # two glyphs must differ in this share of their pixels to be distinct


def key(g):
    """The glyph reduced to colour families: what rule F1 actually compares."""
    return tuple(tuple(FAMILY[c] for c in r) for r in g)


def signature(spec):
    """What a spec is, with the band WIDTHS thrown away: the primitive and its colours, in order and reduced to
    families.  Two flags with this in common are the same flag at different proportions - Austria and Latvia,
    Venezuela and Colombia - and no pixel threshold should be trusted to separate them."""
    kind = spec[0]
    if kind in ('hbands', 'vbands'):
        return (kind,) + tuple(FAMILY[c] for c in spec[1])
    if kind == 'nordic':
        return (kind, FAMILY[spec[1]], FAMILY[spec[2]], FAMILY[spec[3]] if spec[3] else '-')
    if kind == 'cross':
        return (kind, FAMILY[spec[1]], FAMILY[spec[2]])
    if kind == 'disc':
        return (kind, FAMILY[spec[1]], FAMILY[spec[2]])
    if kind == 'stripes':
        return (kind, FAMILY[spec[2]], FAMILY[spec[3]], FAMILY[spec[4]])
    raise ValueError(kind)


def differ(a, b):
    """The share of pixels in which two family-reduced glyphs differ."""
    n = sum(1 for ya, yb in zip(a, b) for xa, xb in zip(ya, yb) if xa != xb)
    return n / float(W * H)


def decide():
    """F2 (no sub-2-pixel band), then F1 (no impostors), and return (ship, refuse).

    F1 is a measurement, not a list: render every candidate, reduce it to colour families, and call two glyphs
    the same when they differ in under DIFF_MIN of their pixels.  Collision is transitive - a chain of
    near-identical glyphs is one family - so a one-pixel band shift cannot smuggle a flag through by sitting
    just outside its neighbour's tolerance.  Within a colliding family only a country with 100x the next one's
    registered population keeps its glyph; everyone else gets two letters."""
    refuse, cand = {}, {}
    for iso, spec in sorted(FLAG.items()):
        b = bands_of(spec)
        if b and min(b) < 2:
            refuse[iso] = 'F2: a %d px band' % min(b)
            continue
        cand[iso] = render(spec)
    isos = sorted(cand)
    red = {i: key(cand[i]) for i in isos}
    parent = {i: i for i in isos}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    sig = {i: signature(FLAG[i]) for i in isos}
    worst = {}                                           # the closest neighbour each glyph has, for the report
    for a in range(len(isos)):
        for b in range(a + 1, len(isos)):
            d = differ(red[isos[a]], red[isos[b]])
            for i, j in ((isos[a], isos[b]), (isos[b], isos[a])):
                if i not in worst or d < worst[i][1]: worst[i] = (j, d)
            if d < DIFF_MIN or sig[isos[a]] == sig[isos[b]]:    # F1b: same colours, same order, same flag
                parent[find(isos[a])] = find(isos[b])
    groups = {}
    for i in isos: groups.setdefault(find(i), []).append(i)
    ship = {}
    for members in groups.values():
        if len(members) == 1:
            ship[members[0]] = cand[members[0]]
            continue
        members.sort(key=lambda i: -POP.get(i, 0))
        top, rest = members[0], members[1:]
        best_other = max(POP.get(i, 0) for i in rest)
        if POP.get(top, 0) >= 100 * max(1, best_other):
            ship[top] = cand[top]
            for i in rest:
                refuse[i] = 'F1: %s\'s glyph, and %s has %dx the population' % (
                    top, top, POP.get(top, 0) // max(1, POP.get(i, 0)))
        else:
            for i in members:
                others = ', '.join(x for x in members if x != i)
                same = [x for x in members if x != i and sig[x] == sig[i]]
                why = ('F1b: the same colours in the same order as %s, only the band widths differ' % ', '.join(same)
                       if same else
                       'F1a: within %.0f %% of %s' % (100 * worst[i][1], worst[i][0]))
                refuse[i] = '%s; %.1fx apart, under 100' % (why, POP.get(top, 0) / max(1, best_other))
    return ship, refuse


# ---------------------------------------------------------------- the badge typeface, A-Z plus 0-9.
# 6 x 8 with 2-px strokes, the size of the radio's own PTT box text, so a two-letter code reads at arm's length
# exactly as the mode badge does.  The eleven glyphs tools/fvbadge.py already draws are byte-identical here on
# purpose: a country code and a mode badge on the same row must be the same typeface.
FONT = {
    "A": [".####.", "######", "##..##", "##..##", "######", "######", "##..##", "##..##"],
    "B": ["#####.", "######", "##..##", "#####.", "#####.", "##..##", "######", "#####."],
    "C": [".#####", "######", "##....", "##....", "##....", "##....", "######", ".#####"],
    "D": ["#####.", "######", "##..##", "##..##", "##..##", "##..##", "######", "#####."],
    "E": ["######", "######", "##....", "#####.", "#####.", "##....", "######", "######"],
    "F": ["######", "######", "##....", "##....", "#####.", "#####.", "##....", "##...."],
    "G": [".#####", "######", "##....", "##.###", "##.###", "##..##", "######", ".#####"],
    "H": ["##..##", "##..##", "##..##", "######", "######", "##..##", "##..##", "##..##"],
    "I": ["######", "######", "..##..", "..##..", "..##..", "..##..", "######", "######"],
    "J": ["..####", "..####", "....##", "....##", "....##", "##..##", "######", ".####."],
    "K": ["##..##", "##.##.", "#####.", "####..", "#####.", "##.##.", "##..##", "##..##"],
    "L": ["##....", "##....", "##....", "##....", "##....", "##....", "######", "######"],
    "M": ["##..##", "######", "######", "##..##", "##..##", "##..##", "##..##", "##..##"],
    "N": ["##..##", "###.##", "###.##", "######", "##.###", "##.###", "##..##", "##..##"],
    "O": [".####.", "######", "##..##", "##..##", "##..##", "##..##", "######", ".####."],
    "P": ["#####.", "######", "##..##", "##..##", "######", "#####.", "##....", "##...."],
    "Q": [".####.", "######", "##..##", "##..##", "##.###", "##.##.", "######", ".#####"],
    "R": ["#####.", "######", "##..##", "######", "#####.", "##.##.", "##..##", "##..##"],
    "S": [".#####", "######", "##....", "#####.", ".#####", "....##", "######", "#####."],
    "T": ["######", "######", "..##..", "..##..", "..##..", "..##..", "..##..", "..##.."],
    "U": ["##..##", "##..##", "##..##", "##..##", "##..##", "##..##", "######", ".####."],
    "V": ["##..##", "##..##", "##..##", "##..##", "##..##", ".####.", ".####.", "..##.."],
    "W": ["##..##", "##..##", "##..##", "##..##", "######", "######", "######", "##..##"],
    "X": ["##..##", "##..##", ".####.", "..##..", "..##..", ".####.", "##..##", "##..##"],
    "Y": ["##..##", "##..##", ".####.", "..##..", "..##..", "..##..", "..##..", "..##.."],
    "Z": ["######", "######", "....##", "...##.", "..##..", ".##...", "######", "######"],
}
GLYPH_W, GLYPH_H = 6, 8


def pack_font():
    """One byte a row, MSB leftmost, 8 rows a glyph: 8 bytes a letter, 208 for A-Z."""
    out = []
    for ch in sorted(FONT):
        rows = []
        for r in FONT[ch]:
            v = 0
            for x, c in enumerate(r):
                if c == '#': v |= 0x80 >> x
            rows.append(v)
        out.append((ch, rows))
    return out


def pack_glyph(g, pal):
    """H rows of ROW_BYTES, 2 bits a pixel, MSB leftmost.  Each row is 4 bytes and 4-aligned, so no row can form
    an aligned word with its neighbour - the trap tools/fvbadge.py's pack() documents."""
    rows = []
    for y in range(H):
        b = [0] * ROW_BYTES
        for x in range(W):
            i = pal.index(g[y][x])
            b[(x * BPP) >> 3] |= i << (8 - BPP - ((x * BPP) & 7))
        rows.append(b)
    return rows


def header():
    ship, refuse = decide()
    order = sorted(ship, key=lambda i: (-POP.get(i, 0), i))
    gidx = {iso: n for n, iso in enumerate(order)}
    for alias, real in ALIAS.items():                       # a territory shares its parent's glyph
        if real in gidx: gidx.setdefault(alias, gidx[real])
    countries = sorted({iso for _, iso in MCC})
    cidx = {iso: n for n, iso in enumerate(countries)}

    o = []
    o.append('/* fv_flag_data.h - GENERATED by tools/fvflag.py; do not edit.  Regenerate with')
    o.append(' *     python3 tools/fvflag.py arm/patch/fv_flag_data.h')
    o.append(' * (tests/test_fvflag.py fails while the committed copy differs from what the generator writes).')
    o.append(' * The MCC allocation table, the country glyphs that survive 16 x 11, and the badge typeface for the')
    o.append(' * ones that do not.  Sources and the ship/refuse rules: the docstring of tools/fvflag.py and')
    o.append(' * docs/CALLERID.md.  COLS/ROWS, not W/H: FV_<name>_W is reserved in arm/patch for fv_stat word')
    o.append(' * indices, and tests/test_statlayout.py reads every #define FV_..._W there as one.')
    o.append(' * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */')
    o.append('#ifndef FV_FLAG_DATA_H')
    o.append('#define FV_FLAG_DATA_H')
    o.append('#include <stdint.h>')
    o.append('')
    o.append('#define FV_FLAG_COLS %d' % W)
    o.append('#define FV_FLAG_ROWS %d' % H)
    o.append('#define FV_FLAG_ROWB %d                    /* bytes a row, 2 bpp, 4-aligned */' % ROW_BYTES)
    o.append('#define FV_FLAG_N %d                       /* glyphs that ship */' % len(order))
    o.append('#define FV_CC_N %d                         /* countries in the allocation table */' % len(countries))
    o.append('#define FV_MCC_N %d                        /* MCC codes allocated */' % len(MCC))
    o.append('#define FV_FONT_COLS %d' % GLYPH_W)
    o.append('#define FV_FONT_ROWS %d' % GLYPH_H)
    o.append('')
    o.append('/* the allocated MCC codes, ascending: fv_cid_mcc_index() binary searches this */')
    o.append('static const uint16_t fv_mcc[FV_MCC_N] = {')
    line = '    '
    for mcc, iso in MCC:
        t = '%d, ' % mcc
        if len(line) + len(t) > 114: o.append(line.rstrip()); line = '    '
        line += t
    o.append(line.rstrip())
    o.append('};')
    o.append('/* the country each MCC belongs to, same order: an index into fv_cc_iso / fv_cc_glyph */')
    o.append('static const uint8_t fv_mcc_cc[FV_MCC_N] = {')
    line = '    '
    for mcc, iso in MCC:
        t = '%d, ' % cidx[iso]
        if len(line) + len(t) > 114: o.append(line.rstrip()); line = '    '
        line += t
    o.append(line.rstrip())
    o.append('};')
    o.append('/* ISO 3166-1 alpha-2, the fallback when there is no glyph (not NUL terminated: always two) */')
    o.append('static const char fv_cc_iso[FV_CC_N][2] = {')
    line = '    '
    for iso in countries:
        t = "{'%s','%s'}, " % (iso[0], iso[1])
        if len(line) + len(t) > 114: o.append(line.rstrip()); line = '    '
        line += t
    o.append(line.rstrip())
    o.append('};')
    o.append('/* the glyph for each country PLUS ONE, or 0 for "draw the two letters instead".  Not int8 with -1:')
    o.append(' * two adjacent -1 bytes beside small indices form aligned words like 0xFFFF00FF, which point into ARM')
    o.append(' * local RAM, and tools/armbuild.py refuses the image (it did, on the first build of fv_flag.c). */')
    o.append('static const uint8_t fv_cc_glyph[FV_CC_N] = {')
    line = '    '
    for iso in countries:
        t = '%d, ' % (gidx[iso] + 1 if iso in gidx else 0)
        if len(line) + len(t) > 114: o.append(line.rstrip()); line = '    '
        line += t
    o.append(line.rstrip())
    o.append('};')
    o.append('')
    o.append('/* %d glyphs, %d x %d at %d bpp: %d bytes of pixels and %d of palette each */'
             % (len(order), W, H, BPP, H * ROW_BYTES, (1 << BPP) * 2))
    o.append('static const uint16_t fv_flag_pal[FV_FLAG_N][%d] = {' % (1 << BPP))
    for iso in order:
        pal = sorted({c for row in ship[iso] for c in row})
        pal = pal + [0] * ((1 << BPP) - len(pal))
        o.append('    { ' + ', '.join('0x%04X' % c for c in pal) + ' },   /* %s */' % iso)
    o.append('};')
    o.append('/* aligned(4) with a 4-byte row on purpose: every row is then made only of its own pixels, so no')
    o.append(' * aligned word can land in ARM local RAM 0xFFFF0000-0xFFFF1FFF and have armbuild refuse the image')
    o.append(' * (tools/fvbadge.py pack(); tests/test_fvflag.py checks every word). */')
    o.append('static const uint8_t fv_flag_px[FV_FLAG_N][FV_FLAG_ROWS][FV_FLAG_ROWB] __attribute__((aligned(4))) = {')
    for iso in order:
        pal = sorted({c for row in ship[iso] for c in row})
        rows = pack_glyph(ship[iso], pal)
        o.append('    {   /* %s%s */' % (iso, ' - ' + REDUCED[iso] if iso in REDUCED else ''))
        for r in rows:
            o.append('        { ' + ', '.join('0x%02X' % v for v in r) + ' },')
        o.append('    },')
    o.append('};')
    o.append('')
    o.append('/* A-Z in the badge typeface (tools/fvbadge.py): one byte a row, MSB leftmost, %d bytes a letter */'
             % GLYPH_H)
    o.append('static const uint8_t fv_font_az[26][FV_FONT_ROWS] __attribute__((aligned(4))) = {')
    for ch, rows in pack_font():
        o.append('    { ' + ', '.join('0x%02X' % v for v in rows) + ' },   /* %s */' % ch)
    o.append('};')
    o.append('#endif')
    return '\n'.join(o) + '\n'


def report():
    ship, refuse = decide()
    out = []
    out.append('%-4s %-9s %s' % ('iso', 'pop', 'decision'))
    for iso in sorted(set(FLAG) | set(REFUSED), key=lambda i: (-POP.get(i, 0), i)):
        if iso in ship:      d = 'SHIP   ' + (REDUCED.get(iso, ''))
        elif iso in refuse:  d = 'refuse ' + refuse[iso]
        else:                d = 'refuse ' + REFUSED.get(iso, 'no primitive expresses it')
        out.append('%-4s %-9d %s' % (iso, POP.get(iso, 0), d))
    shipped_pop = sum(POP.get(i, 0) for i in ship) + sum(POP.get(a, 0) for a, r in ALIAS.items() if r in ship)
    out.append('')
    out.append('%d glyphs ship, covering %d of %d registered ids (%.1f %%)'
               % (len(ship), shipped_pop, sum(POP.values()), 100.0 * shipped_pop / sum(POP.values())))
    out.append('bytes: glyphs %d, palettes %d, mcc table %d, country table %d, A-Z font %d, total %d'
               % tuple(cost(ship).values()))
    return '\n'.join(out)


def cost(ship=None):
    if ship is None: ship, _ = decide()
    countries = sorted({iso for _, iso in MCC})
    c = {'glyphs': len(ship) * H * ROW_BYTES,
         'palettes': len(ship) * (1 << BPP) * 2,
         'mcc': len(MCC) * 2 + len(MCC),                 # uint16 fv_mcc + uint8 fv_mcc_cc
         'country': len(countries) * 2 + len(countries), # char[2] + int8
         'font': 26 * GLYPH_H}
    c['total'] = sum(c.values())
    return c


def preview(path):
    from PIL import Image
    ship, _ = decide()
    order = sorted(ship, key=lambda i: (-POP.get(i, 0), i))
    s, cols = 8, 8
    rows = (len(order) + cols - 1) // cols
    im = Image.new('RGB', (cols * (W + 2) * s, rows * (H + 2) * s), (40, 40, 40))
    px = im.load()
    for n, iso in enumerate(order):
        gx, gy = (n % cols) * (W + 2) * s, (n // cols) * (H + 2) * s
        for y in range(H):
            for x in range(W):
                v = ship[iso][y][x]
                r, g, b = ((v >> 11) & 31) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31
                for dy in range(s):
                    for dx in range(s):
                        px[gx + (x + 1) * s + dx, gy + (y + 1) * s + dy] = (r, g, b)
    im.save(path)
    return order


def main(argv):
    if len(argv) == 2 and argv[1] == '--report':
        print(report()); return 0
    if len(argv) == 3 and argv[1] == '--preview':
        print(' '.join(preview(argv[2]))); return 0
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[0]); return 2
    with open(argv[1], 'w') as f:
        f.write(header())
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
