#!/usr/bin/env python3
"""fvpfx.py - the caller's country from the CALL SIGN PREFIX, for the calls that carry a call sign and no id
number (YSF, Wires-X room traffic, which is YSF, and M17; and an NXDN call whose registry record has no country).

    python3 tools/fvpfx.py OUT.h       write the C header (arm/patch/fv_pfx_data.h)
    python3 tools/fvpfx.py --report    every ITU series and the country it resolves to, or why it resolves to none
    python3 tools/fvpfx.py CALL ...    resolve call signs (the reference src/fv_pfx.h is tested against)

THE TABLE IS NOT FROM MEMORY.  ITU_SERIES below is the ITU's own "Table of International Call Sign Series
(Appendix 42 to the RR)", https://www.itu.int/gladapp/Allocation/CallSigns (the page framed by
https://www.itu.int/en/ITU-R/terrestrial/fmd/Pages/call_sign_series.aspx), fetched 2026-12-23
(as markdown; sha256 of the markdown 11f5c64d0587022854eae68cf556a5b81cb178906345b427981ee51157b8f7e7). Its 310
rows were transcribed by program, not by hand; the only compression is notation: 'XY' stands for the ITU's
'XYA - XYZ', 'XY-XZ' for consecutive such blocks, and a three-character range ('3DA-3DM') is copied as is.
ITU_ISO maps each administration's ITU name to its ISO 3166-1 alpha-2 code, the code tools/fvflag.py's country
list (the MCC table, docs/CALLERID.md section 5) already uses, so a prefix country draws with the same glyph or
the same two letters as a DMR id from that country.  No RadioID data is used, so this works in the public build.

HOW A CALL SIGN IS READ (ham convention; docs/CALLERID.md section 6.3):
  * the text is cut at the first character that is not A-Z, 0-9 or '/' (YSF pads with spaces, Wires-X nodes and
    M17 add '-XX' or ' M'), and upper-cased;
  * '/' splits it into parts.  /P /M /A /QRP are dropped (portable, mobile, alternate, low power); /MM and /AM
    (maritime and aeronautical mobile) mean the station is in no country: NO flag;
  * one part left: that is the call sign.  Two: a lone digit after the call ('N0CALL/4') is a call area, the call
    stands; otherwise the SHORTER part is the prefix of the country the station operates from, and on a tie the
    leading one wins ('DL/N0CALL' -> DL, 'N0CALL/VE3' -> VE3, 'EA8/DL0CALL' -> EA8);
  * the result must hold a letter (an all-digit YSF field is a DMR id relayed into YSF, not a call sign);
  * longest prefix wins: the ITU splits two series by their third letter (3DA-3DM Eswatini / 3DN-3DZ Fiji, SSA-SSM
    Egypt / SSN-SSZ Sudan) and those are matched on three characters; every other series on two; and a letter
    the ITU allocates WHOLE to one administration (K, N, W, G, M, F, I, R, 2, ...) also matches on one character,
    which is what amateur call signs like 'K0CALL', 'N0DEF', 'G0CALL', 'F5ABC' and 'G/N0CALL' need, because the
    ITU table names KAA-KZZ but never 'K1'.  A split series whose third character is a digit ('3D2...') is
    ambiguous by the table, and resolves to none.

WHAT RESOLVES TO NOTHING, ON PURPOSE (UNMAPPED, and the test checks every series is either a country or here):
  * the international organisations (4U United Nations, 4Y ICAO, C7 WMO): not a country;
  * administrations with no MCC in tools/fvflag.py's list (Vatican City HV, State of Palestine E4): the flag box
    draws only countries of that list, and this file adds none;
  * the B-series blocks Taiwan's stations use (BM-BQ, BU-BX).  Appendix 42 allocates all of B to China, and the
    Wikipedia "ITU prefix" page (fetched 2026-12-23) lists those blocks as Taiwan's, though its
    own two tables disagree on BP, BU and BW.  Either flag would be wrong for some of those stations, so none.
  * the series the ITU has not allocated (Q, 0, 1, YZ, 4N, ...).
A territory resolves to the administration the ITU allocated its series to (KP4 Puerto Rico -> US, VP9 Bermuda ->
GB), except where the ITU names the territory itself (VR Hong Kong, XX Macao, P4 Aruba, E5 Cook Islands, E6 Niue),
which keep their own code.  PJ is listed three times, for Bonaire/Sint Eustatius/Saba, Curacao and Sint Maarten:
a series shared by three parts of one kingdom resolves to the kingdom, NL.

THE C TABLE (arm/patch/fv_pfx_data.h): fv_pfx2[36][36], the country number (1 + the index into fv_cc_iso, as
tools/fvflag.py country_number) of every two-character start, 0 = none, FV_PFX_SPLIT = look in fv_pfx3.  The
character order is 0-9 then A-Z.  A digit in the second place is filled from the first letter when the ITU
allocates that letter whole.  fv_pfx3 is the short list of three-character ranges.  No byte is 0xFF (country
numbers are at most 225, FV_PFX_SPLIT is 0xFE), so armbuild's local-RAM lint cannot fire on it.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import functools
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fvflag  # noqa: E402

ALPHA = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
SPLIT = 0xFE
DROP = {'P', 'M', 'A', 'QRP'}                 # suffixes that say nothing about the country
NOWHERE = {'MM', 'AM'}                        # maritime / aeronautical mobile: no country at all

ITU_SERIES = [
    ('2A-2Z', 'United Kingdom of Great Britain and Northern Ireland'),
    ('3A', 'Monaco (Principality of)'),
    ('3B', 'Mauritius (Republic of)'),
    ('3C', 'Equatorial Guinea (Republic of)'),
    ('3DA-3DM', 'Eswatini (Kingdom of)'),
    ('3DN-3DZ', 'Fiji (Republic of)'),
    ('3E-3F', 'Panama (Republic of)'),
    ('3G', 'Chile'),
    ('3H-3U', "China (People's Republic of)"),
    ('3V', 'Tunisia'),
    ('3W', 'Viet Nam (Socialist Republic of)'),
    ('3X', 'Guinea (Republic of)'),
    ('3Y', 'Norway'),
    ('3Z', 'Poland (Republic of)'),
    ('4A-4C', 'Mexico'),
    ('4D-4I', 'Philippines (Republic of the)'),
    ('4J-4K', 'Azerbaijan (Republic of)'),
    ('4L', 'Georgia'),
    ('4M', 'Venezuela (Bolivarian Republic of)'),
    ('4O', 'Montenegro'),
    ('4P-4S', 'Sri Lanka (Democratic Socialist Republic of)'),
    ('4T', 'Peru'),
    ('4U', 'United Nations'),
    ('4V', 'Haiti (Republic of)'),
    ('4W', 'Timor-Leste (Democratic Republic of)'),
    ('4X', 'Israel (State of)'),
    ('4Y', 'International Civil Aviation Organization'),
    ('4Z', 'Israel (State of)'),
    ('5A', 'Libya (State of)'),
    ('5B', 'Cyprus (Republic of)'),
    ('5C-5G', 'Morocco (Kingdom of)'),
    ('5H-5I', 'Tanzania (United Republic of)'),
    ('5J-5K', 'Colombia (Republic of)'),
    ('5L-5M', 'Liberia (Republic of)'),
    ('5N-5O', 'Nigeria (Federal Republic of)'),
    ('5P-5Q', 'Denmark'),
    ('5R-5S', 'Madagascar (Republic of)'),
    ('5T', 'Mauritania (Islamic Republic of)'),
    ('5U', 'Niger (Republic of the)'),
    ('5V', 'Togolese Republic'),
    ('5W', 'Samoa (Independent State of)'),
    ('5X', 'Uganda (Republic of)'),
    ('5Y-5Z', 'Kenya (Republic of)'),
    ('6A-6B', 'Egypt (Arab Republic of)'),
    ('6C', 'Syrian Arab Republic'),
    ('6D-6J', 'Mexico'),
    ('6K-6N', 'Korea (Republic of)'),
    ('6O', 'Somalia (Federal Republic of)'),
    ('6P-6S', 'Pakistan (Islamic Republic of)'),
    ('6T-6U', 'Sudan (Republic of the)'),
    ('6V-6W', 'Senegal (Republic of)'),
    ('6X', 'Madagascar (Republic of)'),
    ('6Y', 'Jamaica'),
    ('6Z', 'Liberia (Republic of)'),
    ('7A-7I', 'Indonesia (Republic of)'),
    ('7J-7N', 'Japan'),
    ('7O', 'Yemen (Republic of)'),
    ('7P', 'Lesotho (Kingdom of)'),
    ('7Q', 'Malawi'),
    ('7R', "Algeria (People's Democratic Republic of)"),
    ('7S', 'Sweden'),
    ('7T-7Y', "Algeria (People's Democratic Republic of)"),
    ('7Z', 'Saudi Arabia (Kingdom of)'),
    ('8A-8I', 'Indonesia (Republic of)'),
    ('8J-8N', 'Japan'),
    ('8O', 'Botswana (Republic of)'),
    ('8P', 'Barbados'),
    ('8Q', 'Maldives (Republic of)'),
    ('8R', 'Guyana'),
    ('8S', 'Sweden'),
    ('8T-8Y', 'India (Republic of)'),
    ('8Z', 'Saudi Arabia (Kingdom of)'),
    ('9A', 'Croatia (Republic of)'),
    ('9B-9D', 'Iran (Islamic Republic of)'),
    ('9E-9F', 'Ethiopia (Federal Democratic Republic of)'),
    ('9G', 'Ghana'),
    ('9H', 'Malta'),
    ('9I-9J', 'Zambia (Republic of)'),
    ('9K', 'Kuwait (State of)'),
    ('9L', 'Sierra Leone'),
    ('9M', 'Malaysia'),
    ('9N', 'Nepal (Federal Democratic Republic of)'),
    ('9O-9T', 'Democratic Republic of the Congo'),
    ('9U', 'Burundi (Republic of)'),
    ('9V', 'Singapore (Republic of)'),
    ('9W', 'Malaysia'),
    ('9X', 'Rwanda (Republic of)'),
    ('9Y-9Z', 'Trinidad and Tobago'),
    ('A2', 'Botswana (Republic of)'),
    ('A3', 'Tonga (Kingdom of)'),
    ('A4', 'Oman (Sultanate of)'),
    ('A5', 'Bhutan (Kingdom of)'),
    ('A6', 'United Arab Emirates'),
    ('A7', 'Qatar (State of)'),
    ('A8', 'Liberia (Republic of)'),
    ('A9', 'Bahrain (Kingdom of)'),
    ('AA-AL', 'United States of America'),
    ('AM-AO', 'Spain'),
    ('AP-AS', 'Pakistan (Islamic Republic of)'),
    ('AT-AW', 'India (Republic of)'),
    ('AX', 'Australia'),
    ('AY-AZ', 'Argentine Republic'),
    ('BA-BZ', "China (People's Republic of)"),
    ('C2', 'Republic of Naoero'),
    ('C3', 'Andorra (Principality of)'),
    ('C4', 'Cyprus (Republic of)'),
    ('C5', 'Gambia (Republic of the)'),
    ('C6', 'Bahamas (Commonwealth of the)'),
    ('C7', 'World Meteorological Organization'),
    ('C8-C9', 'Mozambique (Republic of)'),
    ('CA-CE', 'Chile'),
    ('CF-CK', 'Canada'),
    ('CL-CM', 'Cuba'),
    ('CN', 'Morocco (Kingdom of)'),
    ('CO', 'Cuba'),
    ('CP', 'Bolivia (Plurinational State of)'),
    ('CQ-CU', 'Portugal'),
    ('CV-CX', 'Uruguay (Eastern Republic of)'),
    ('CY-CZ', 'Canada'),
    ('D2-D3', 'Angola (Republic of)'),
    ('D4', 'Cabo Verde (Republic of)'),
    ('D5', 'Liberia (Republic of)'),
    ('D6', 'Comoros (Union of the)'),
    ('D7-D9', 'Korea (Republic of)'),
    ('DA-DR', 'Germany (Federal Republic of)'),
    ('DS-DT', 'Korea (Republic of)'),
    ('DU-DZ', 'Philippines (Republic of the)'),
    ('E2', 'Thailand'),
    ('E3', 'Eritrea'),
    ('E4', 'State of Palestine (In accordance with Resolution 99 Rev. Dubai, 2018)'),
    ('E5', 'New Zealand - Cook Islands'),
    ('E6', 'New Zealand - Niue'),
    ('E7', 'Bosnia and Herzegovina'),
    ('EA-EH', 'Spain'),
    ('EI-EJ', 'Ireland'),
    ('EK', 'Armenia (Republic of)'),
    ('EL', 'Liberia (Republic of)'),
    ('EM-EO', 'Ukraine'),
    ('EP-EQ', 'Iran (Islamic Republic of)'),
    ('ER', 'Moldova (Republic of)'),
    ('ES', 'Estonia (Republic of)'),
    ('ET', 'Ethiopia (Federal Democratic Republic of)'),
    ('EU-EW', 'Belarus (Republic of)'),
    ('EX', 'Kyrgyz Republic'),
    ('EY', 'Tajikistan (Republic of)'),
    ('EZ', 'Turkmenistan'),
    ('FA-FZ', 'France'),
    ('GA-GZ', 'United Kingdom of Great Britain and Northern Ireland'),
    ('H2', 'Cyprus (Republic of)'),
    ('H3', 'Panama (Republic of)'),
    ('H4', 'Solomon Islands'),
    ('H6-H7', 'Nicaragua'),
    ('H8-H9', 'Panama (Republic of)'),
    ('HA', 'Hungary'),
    ('HB', 'Switzerland (Confederation of)'),
    ('HC-HD', 'Ecuador'),
    ('HE', 'Switzerland (Confederation of)'),
    ('HF', 'Poland (Republic of)'),
    ('HG', 'Hungary'),
    ('HH', 'Haiti (Republic of)'),
    ('HI', 'Dominican Republic'),
    ('HJ-HK', 'Colombia (Republic of)'),
    ('HL', 'Korea (Republic of)'),
    ('HM', "Democratic People's Republic of Korea"),
    ('HN', 'Iraq (Republic of)'),
    ('HO-HP', 'Panama (Republic of)'),
    ('HQ-HR', 'Honduras (Republic of)'),
    ('HS', 'Thailand'),
    ('HT', 'Nicaragua'),
    ('HU', 'El Salvador (Republic of)'),
    ('HV', 'Vatican City State'),
    ('HW-HY', 'France'),
    ('HZ', 'Saudi Arabia (Kingdom of)'),
    ('IA-IZ', 'Italy'),
    ('J2', 'Djibouti (Republic of)'),
    ('J3', 'Grenada'),
    ('J4', 'Greece'),
    ('J5', 'Guinea-Bissau (Republic of)'),
    ('J6', 'Saint Lucia'),
    ('J7', 'Dominica (Commonwealth of)'),
    ('J8', 'Saint Vincent and the Grenadines'),
    ('JA-JS', 'Japan'),
    ('JT-JV', 'Mongolia'),
    ('JW-JX', 'Norway'),
    ('JY', 'Jordan (Hashemite Kingdom of)'),
    ('JZ', 'Indonesia (Republic of)'),
    ('KA-KZ', 'United States of America'),
    ('L2-L9', 'Argentine Republic'),
    ('LA-LN', 'Norway'),
    ('LO-LW', 'Argentine Republic'),
    ('LX', 'Luxembourg'),
    ('LY', 'Lithuania (Republic of)'),
    ('LZ', 'Bulgaria (Republic of)'),
    ('MA-MZ', 'United Kingdom of Great Britain and Northern Ireland'),
    ('NA-NZ', 'United States of America'),
    ('OA-OC', 'Peru'),
    ('OD', 'Lebanon'),
    ('OE', 'Austria'),
    ('OF-OJ', 'Finland'),
    ('OK-OL', 'Czech Republic'),
    ('OM', 'Slovak Republic'),
    ('ON-OT', 'Belgium'),
    ('OU-OZ', 'Denmark'),
    ('P2', 'Papua New Guinea'),
    ('P3', 'Cyprus (Republic of)'),
    ('P4', 'Netherlands (Kingdom of the) - Aruba'),
    ('P5-P9', "Democratic People's Republic of Korea"),
    ('PA-PI', 'Netherlands (Kingdom of the)'),
    ('PJ', 'Netherlands (Kingdom of the) - Bonaire, Sint Eustatius and Saba'),
    ('PJ', 'Netherlands (Kingdom of the) - Curaçao'),
    ('PJ', 'Netherlands (Kingdom of the) - Sint Maarten (Dutch part)'),
    ('PK-PO', 'Indonesia (Republic of)'),
    ('PP-PY', 'Brazil (Federative Republic of)'),
    ('PZ', 'Suriname (Republic of)'),
    ('RA-RZ', 'Russian Federation'),
    ('S2-S3', "Bangladesh (People's Republic of)"),
    ('S5', 'Slovenia (Republic of)'),
    ('S6', 'Singapore (Republic of)'),
    ('S7', 'Seychelles (Republic of)'),
    ('S8', 'South Africa (Republic of)'),
    ('S9', 'Sao Tome and Principe (Democratic Republic of)'),
    ('SA-SM', 'Sweden'),
    ('SN-SR', 'Poland (Republic of)'),
    ('SSA-SSM', 'Egypt (Arab Republic of)'),
    ('SSN-SSZ ST', 'Sudan (Republic of the)'),
    ('SU', 'Egypt (Arab Republic of)'),
    ('SV-SZ', 'Greece'),
    ('T2', 'Tuvalu'),
    ('T3', 'Kiribati (Republic of)'),
    ('T4', 'Cuba'),
    ('T5', 'Somalia (Federal Republic of)'),
    ('T6', 'Afghanistan'),
    ('T7', 'San Marino (Republic of)'),
    ('T8', 'Palau (Republic of)'),
    ('TA-TC', 'Republic of Türkiye'),
    ('TD', 'Guatemala (Republic of)'),
    ('TE', 'Costa Rica'),
    ('TF', 'Iceland'),
    ('TG', 'Guatemala (Republic of)'),
    ('TH', 'France'),
    ('TI', 'Costa Rica'),
    ('TJ', 'Cameroon (Republic of)'),
    ('TK', 'France'),
    ('TL', 'Central African Republic'),
    ('TM', 'France'),
    ('TN', 'Congo (Republic of the)'),
    ('TO-TQ', 'France'),
    ('TR', 'Gabonese Republic'),
    ('TS', 'Tunisia'),
    ('TT', 'Chad (Republic of)'),
    ('TU', "Côte d'Ivoire (Republic of)"),
    ('TV-TX', 'France'),
    ('TY', 'Benin (Republic of)'),
    ('TZ', 'Mali (Republic of)'),
    ('UA-UI', 'Russian Federation'),
    ('UJ-UM', 'Uzbekistan (Republic of)'),
    ('UN-UQ', 'Kazakhstan (Republic of)'),
    ('UR-UZ', 'Ukraine'),
    ('V2', 'Antigua and Barbuda'),
    ('V3', 'Belize'),
    ('V4', 'Saint Kitts and Nevis (Federation of)'),
    ('V5', 'Namibia (Republic of)'),
    ('V6', 'Micronesia (Federated States of)'),
    ('V7', 'Marshall Islands (Republic of the)'),
    ('V8', 'Brunei Darussalam'),
    ('VA-VG', 'Canada'),
    ('VH-VN', 'Australia'),
    ('VO', 'Canada'),
    ('VP-VQ', 'United Kingdom of Great Britain and Northern Ireland'),
    ('VR', "China (People's Republic of) - Hong Kong"),
    ('VS', 'United Kingdom of Great Britain and Northern Ireland'),
    ('VT-VW', 'India (Republic of)'),
    ('VX-VY', 'Canada'),
    ('VZ', 'Australia'),
    ('WA-WZ', 'United States of America'),
    ('XA-XI', 'Mexico'),
    ('XJ-XO', 'Canada'),
    ('XP', 'Denmark'),
    ('XQ-XR', 'Chile'),
    ('XS', "China (People's Republic of)"),
    ('XT', 'Burkina Faso'),
    ('XU', 'Cambodia (Kingdom of)'),
    ('XV', 'Viet Nam (Socialist Republic of)'),
    ('XW', "Lao People's Democratic Republic"),
    ('XX', "China (People's Republic of) - Macao"),
    ('XY-XZ', 'Myanmar (Union of)'),
    ('Y2-Y9', 'Germany (Federal Republic of)'),
    ('YA', 'Afghanistan'),
    ('YB-YH', 'Indonesia (Republic of)'),
    ('YI', 'Iraq (Republic of)'),
    ('YJ', 'Vanuatu (Republic of)'),
    ('YK', 'Syrian Arab Republic'),
    ('YL', 'Latvia (Republic of)'),
    ('YM', 'Republic of Türkiye'),
    ('YN', 'Nicaragua'),
    ('YO-YR', 'Romania'),
    ('YS', 'El Salvador (Republic of)'),
    ('YT-YU', 'Serbia (Republic of)'),
    ('YV-YY', 'Venezuela (Bolivarian Republic of)'),
    ('Z2', 'Zimbabwe (Republic of)'),
    ('Z3', 'North Macedonia (Republic of)'),
    ('Z8', 'South Sudan (Republic of)'),
    ('ZA', 'Albania (Republic of)'),
    ('ZB-ZJ', 'United Kingdom of Great Britain and Northern Ireland'),
    ('ZK-ZM', 'New Zealand'),
    ('ZN-ZO', 'United Kingdom of Great Britain and Northern Ireland'),
    ('ZP', 'Paraguay (Republic of)'),
    ('ZQ', 'United Kingdom of Great Britain and Northern Ireland'),
    ('ZR-ZU', 'South Africa (Republic of)'),
    ('ZV-ZZ', 'Brazil (Federative Republic of)'),
]

# ITU administration name (as ITU_SERIES spells it) -> ISO 3166-1 alpha-2.  None = deliberately no country
# (UNMAPPED says why).
ITU_ISO = {
    'Afghanistan': 'AF', 'Albania (Republic of)': 'AL', "Algeria (People's Democratic Republic of)": 'DZ',
    'Andorra (Principality of)': 'AD', 'Angola (Republic of)': 'AO', 'Antigua and Barbuda': 'AG',
    'Argentine Republic': 'AR', 'Armenia (Republic of)': 'AM', 'Australia': 'AU', 'Austria': 'AT',
    'Azerbaijan (Republic of)': 'AZ', 'Bahamas (Commonwealth of the)': 'BS', 'Bahrain (Kingdom of)': 'BH',
    "Bangladesh (People's Republic of)": 'BD', 'Barbados': 'BB', 'Belarus (Republic of)': 'BY', 'Belgium': 'BE',
    'Belize': 'BZ', 'Benin (Republic of)': 'BJ', 'Bhutan (Kingdom of)': 'BT', 'Bolivia (Plurinational State of)': 'BO',
    'Bosnia and Herzegovina': 'BA', 'Botswana (Republic of)': 'BW', 'Brazil (Federative Republic of)': 'BR',
    'Brunei Darussalam': 'BN', 'Bulgaria (Republic of)': 'BG', 'Burkina Faso': 'BF', 'Burundi (Republic of)': 'BI',
    'Cabo Verde (Republic of)': 'CV', 'Cambodia (Kingdom of)': 'KH', 'Cameroon (Republic of)': 'CM', 'Canada': 'CA',
    'Central African Republic': 'CF', 'Chad (Republic of)': 'TD', 'Chile': 'CL', "China (People's Republic of)": 'CN',
    "China (People's Republic of) - Hong Kong": 'HK', "China (People's Republic of) - Macao": 'MO',
    'Colombia (Republic of)': 'CO', 'Comoros (Union of the)': 'KM', 'Congo (Republic of the)': 'CG',
    'Costa Rica': 'CR', 'Croatia (Republic of)': 'HR', 'Cuba': 'CU', 'Cyprus (Republic of)': 'CY',
    'Czech Republic': 'CZ', "Côte d'Ivoire (Republic of)": 'CI', "Democratic People's Republic of Korea": 'KP',
    'Democratic Republic of the Congo': 'CD', 'Denmark': 'DK', 'Djibouti (Republic of)': 'DJ',
    'Dominica (Commonwealth of)': 'DM', 'Dominican Republic': 'DO', 'Ecuador': 'EC', 'Egypt (Arab Republic of)': 'EG',
    'El Salvador (Republic of)': 'SV', 'Equatorial Guinea (Republic of)': 'GQ', 'Eritrea': 'ER',
    'Estonia (Republic of)': 'EE', 'Eswatini (Kingdom of)': 'SZ', 'Ethiopia (Federal Democratic Republic of)': 'ET',
    'Fiji (Republic of)': 'FJ', 'Finland': 'FI', 'France': 'FR', 'Gabonese Republic': 'GA',
    'Gambia (Republic of the)': 'GM', 'Georgia': 'GE', 'Germany (Federal Republic of)': 'DE', 'Ghana': 'GH',
    'Greece': 'GR', 'Grenada': 'GD', 'Guatemala (Republic of)': 'GT', 'Guinea (Republic of)': 'GN',
    'Guinea-Bissau (Republic of)': 'GW', 'Guyana': 'GY', 'Haiti (Republic of)': 'HT', 'Honduras (Republic of)': 'HN',
    'Hungary': 'HU', 'Iceland': 'IS', 'India (Republic of)': 'IN', 'Indonesia (Republic of)': 'ID',
    'International Civil Aviation Organization': None, 'Iran (Islamic Republic of)': 'IR',
    'Iraq (Republic of)': 'IQ', 'Ireland': 'IE', 'Israel (State of)': 'IL', 'Italy': 'IT', 'Jamaica': 'JM',
    'Japan': 'JP', 'Jordan (Hashemite Kingdom of)': 'JO', 'Kazakhstan (Republic of)': 'KZ', 'Kenya (Republic of)': 'KE',
    'Kiribati (Republic of)': 'KI', 'Korea (Republic of)': 'KR', 'Kuwait (State of)': 'KW', 'Kyrgyz Republic': 'KG',
    "Lao People's Democratic Republic": 'LA', 'Latvia (Republic of)': 'LV', 'Lebanon': 'LB',
    'Lesotho (Kingdom of)': 'LS', 'Liberia (Republic of)': 'LR', 'Libya (State of)': 'LY',
    'Lithuania (Republic of)': 'LT', 'Luxembourg': 'LU', 'Madagascar (Republic of)': 'MG', 'Malawi': 'MW',
    'Malaysia': 'MY', 'Maldives (Republic of)': 'MV', 'Mali (Republic of)': 'ML', 'Malta': 'MT',
    'Marshall Islands (Republic of the)': 'MH', 'Mauritania (Islamic Republic of)': 'MR',
    'Mauritius (Republic of)': 'MU', 'Mexico': 'MX', 'Micronesia (Federated States of)': 'FM',
    'Moldova (Republic of)': 'MD', 'Monaco (Principality of)': 'MC', 'Mongolia': 'MN', 'Montenegro': 'ME',
    'Morocco (Kingdom of)': 'MA', 'Mozambique (Republic of)': 'MZ', 'Myanmar (Union of)': 'MM',
    'Namibia (Republic of)': 'NA', 'Nepal (Federal Democratic Republic of)': 'NP', 'Netherlands (Kingdom of the)': 'NL',
    'Netherlands (Kingdom of the) - Aruba': 'AW', 'Netherlands (Kingdom of the) - Bonaire, Sint Eustatius and Saba': 'NL',
    'Netherlands (Kingdom of the) - Curaçao': 'NL', 'Netherlands (Kingdom of the) - Sint Maarten (Dutch part)': 'NL',
    'New Zealand': 'NZ', 'New Zealand - Cook Islands': 'CK', 'New Zealand - Niue': 'NU', 'Nicaragua': 'NI',
    'Niger (Republic of the)': 'NE', 'Nigeria (Federal Republic of)': 'NG', 'North Macedonia (Republic of)': 'MK',
    'Norway': 'NO', 'Oman (Sultanate of)': 'OM', 'Pakistan (Islamic Republic of)': 'PK', 'Palau (Republic of)': 'PW',
    'Panama (Republic of)': 'PA', 'Papua New Guinea': 'PG', 'Paraguay (Republic of)': 'PY', 'Peru': 'PE',
    'Philippines (Republic of the)': 'PH', 'Poland (Republic of)': 'PL', 'Portugal': 'PT', 'Qatar (State of)': 'QA',
    'Republic of Naoero': 'NR', 'Republic of Türkiye': 'TR', 'Romania': 'RO', 'Russian Federation': 'RU',
    'Rwanda (Republic of)': 'RW', 'Saint Kitts and Nevis (Federation of)': 'KN', 'Saint Lucia': 'LC',
    'Saint Vincent and the Grenadines': 'VC', 'Samoa (Independent State of)': 'WS', 'San Marino (Republic of)': 'SM',
    'Sao Tome and Principe (Democratic Republic of)': 'ST', 'Saudi Arabia (Kingdom of)': 'SA',
    'Senegal (Republic of)': 'SN', 'Serbia (Republic of)': 'RS', 'Seychelles (Republic of)': 'SC', 'Sierra Leone': 'SL',
    'Singapore (Republic of)': 'SG', 'Slovak Republic': 'SK', 'Slovenia (Republic of)': 'SI', 'Solomon Islands': 'SB',
    'Somalia (Federal Republic of)': 'SO', 'South Africa (Republic of)': 'ZA', 'South Sudan (Republic of)': 'SS',
    'Spain': 'ES', 'Sri Lanka (Democratic Socialist Republic of)': 'LK',
    'State of Palestine (In accordance with Resolution 99 Rev. Dubai, 2018)': 'PS', 'Sudan (Republic of the)': 'SD',
    'Suriname (Republic of)': 'SR', 'Sweden': 'SE', 'Switzerland (Confederation of)': 'CH',
    'Syrian Arab Republic': 'SY', 'Tajikistan (Republic of)': 'TJ', 'Tanzania (United Republic of)': 'TZ',
    'Thailand': 'TH', 'Timor-Leste (Democratic Republic of)': 'TL', 'Togolese Republic': 'TG',
    'Tonga (Kingdom of)': 'TO', 'Trinidad and Tobago': 'TT', 'Tunisia': 'TN', 'Turkmenistan': 'TM', 'Tuvalu': 'TV',
    'Uganda (Republic of)': 'UG', 'Ukraine': 'UA', 'United Arab Emirates': 'AE',
    'United Kingdom of Great Britain and Northern Ireland': 'GB', 'United Nations': None,
    'United States of America': 'US', 'Uruguay (Eastern Republic of)': 'UY', 'Uzbekistan (Republic of)': 'UZ',
    'Vanuatu (Republic of)': 'VU', 'Vatican City State': 'VA', 'Venezuela (Bolivarian Republic of)': 'VE',
    'Viet Nam (Socialist Republic of)': 'VN', 'World Meteorological Organization': None, 'Yemen (Republic of)': 'YE',
    'Zambia (Republic of)': 'ZM', 'Zimbabwe (Republic of)': 'ZW',
}

# Why a series resolves to no country.  Keyed by ITU name, or by two-character series.
UNMAPPED = {
    'United Nations': 'an international organisation, not a country',
    'International Civil Aviation Organization': 'an international organisation, not a country',
    'World Meteorological Organization': 'an international organisation, not a country',
    'Vatican City State': "VA has no MCC in tools/fvflag.py's country list",
    'State of Palestine (In accordance with Resolution 99 Rev. Dubai, 2018)':
        "PS has no MCC in tools/fvflag.py's country list",
}
TAIWAN = ('BM', 'BN', 'BO', 'BP', 'BQ', 'BU', 'BV', 'BW', 'BX')
for _s in TAIWAN:
    UNMAPPED[_s] = 'allocated to China by Appendix 42, used by Taiwan stations: either flag is wrong for some'


def _expand(tok):
    """'XY' / 'XY-XZ' -> [(XY, 'A', 'Z'), ...]; 'XYA-XYM' -> [(XY, 'A', 'M')]."""
    if len(tok) == 7:                                           # XYA-XYM: a third-letter range
        a, b = tok.split('-')
        assert a[:2] == b[:2], tok
        return [(a[:2], a[2], b[2])]
    if len(tok) == 2:
        return [(tok, 'A', 'Z')]
    a, b = tok.split('-')
    assert a[0] == b[0] and len(a) == len(b) == 2, tok
    return [(a[0] + ALPHA[i], 'A', 'Z') for i in range(ALPHA.index(a[1]), ALPHA.index(b[1]) + 1)]


def series():
    """Every (two-character start, third-letter lo, hi, ITU name), in ITU_SERIES order."""
    out = []
    for toks, name in ITU_SERIES:
        for t in toks.split():
            for s2, lo, hi in _expand(t):
                out.append((s2, lo, hi, name))
    return out


def iso_of(s2, name):
    """The ISO code a series resolves to, or None (UNMAPPED, or not in fvflag's list)."""
    if s2 in UNMAPPED or name in UNMAPPED:
        return None
    iso = ITU_ISO[name]
    return iso if iso in COUNTRIES else None


COUNTRIES = sorted({c for _, c in fvflag.MCC})


def number(iso):
    return 1 + COUNTRIES.index(iso) if iso in COUNTRIES else 0


@functools.lru_cache(maxsize=None)
def tables():
    """(grid[36][36] of country numbers / SPLIT / 0, [(c0, c1, lo, hi, number)] for the split series)."""
    by2 = {}
    for s2, lo, hi, name in series():
        by2.setdefault(s2, []).append((lo, hi, number(iso_of(s2, name) or '')))
    grid = [[0] * 36 for _ in range(36)]
    split = []
    for s2, parts in sorted(by2.items(), key=lambda kv: (ALPHA.index(kv[0][0]), ALPHA.index(kv[0][1]))):
        r, c = ALPHA.index(s2[0]), ALPHA.index(s2[1])
        whole = [p for p in parts if (p[0], p[1]) == ('A', 'Z')]
        if whole:                                               # PJ: three parts of one kingdom, all NL
            nums = {p[2] for p in whole}
            assert len(nums) == 1, (s2, parts)
            grid[r][c] = nums.pop()
        else:
            grid[r][c] = SPLIT
            for lo, hi, n in parts:
                split.append((r, c, ALPHA.index(lo), ALPHA.index(hi), n))
    # a letter the ITU allocates whole: its every XA..XZ block is one country -> X0..X9 (and a lone 'X') too
    for r in range(36):
        row = grid[r][10:]
        if row[0] and row[0] != SPLIT and all(v == row[0] for v in row):
            for c in range(10):
                if grid[r][c] == 0:
                    grid[r][c] = row[0]
    return grid, split


def base_call(text):
    """The part of a received call-sign field that names the country (module docstring), or None."""
    t = ''
    for ch in text.upper():
        if not (ch.isascii() and (ch.isalnum() or ch == '/')):
            break
        t += ch
    parts = []
    for p in t.split('/'):
        if not p or p in DROP:
            continue
        if p in NOWHERE:
            return None
        parts.append(p)
    if not parts:
        return None
    b = parts[0]
    if len(parts) >= 2:
        a, c = parts[0], parts[1]
        if len(c) == 1 and c.isdigit():
            b = a
        else:
            b = c if len(c) < len(a) else a
    if not any(ch.isalpha() for ch in b):
        return None
    return b


def resolve(text):
    """The ISO code for a received call sign, or None.  src/fv_pfx.h is the same algorithm in C."""
    grid, split = tables()
    b = base_call(text)
    if b is None:
        return None
    r = ALPHA.index(b[0])
    c = ALPHA.index(b[1]) if len(b) > 1 else 0                  # a lone letter: its X0 entry (whole letters only)
    n = grid[r][c]
    if n == SPLIT:
        n = 0
        if len(b) > 2 and b[2].isalpha():
            k = ALPHA.index(b[2])
            for sr, sc, lo, hi, num in split:
                if (sr, sc) == (r, c) and lo <= k <= hi:
                    n = num
    return COUNTRIES[n - 1] if n else None


def header():
    grid, split = tables()
    o = ['/* fv_pfx_data.h - GENERATED by tools/fvpfx.py; do not edit.  Regenerate with',
         ' *     python3 tools/fvpfx.py arm/patch/fv_pfx_data.h',
         ' * (tests/test_fvpfx.py fails while the committed copy differs from what the generator writes).',
         ' * The ITU Radio Regulations Appendix 42 call sign series -> the country numbering of fv_flag_data.h',
         ' * (1 + the index into fv_cc_iso, 0 = none).  Sources and rules: the docstring of tools/fvpfx.py.',
         ' * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */',
         '#ifndef FV_PFX_DATA_H', '#define FV_PFX_DATA_H', '#include <stdint.h>', '',
         '#define FV_PFX_SPLIT 0x%02X                  /* look the third letter up in fv_pfx3 */' % SPLIT,
         '#define FV_PFX3_N %d' % len(split), '',
         '/* [first][second], characters in the order 0-9 A-Z */',
         'static const uint8_t fv_pfx2[36][36] __attribute__((aligned(4))) = {']
    for r in range(36):
        o.append('    { ' + ', '.join('%d' % v for v in grid[r]) + ' },   /* %s */' % ALPHA[r])
    o.append('};')
    o.append('/* the series the ITU splits on the third letter: first, second, lo, hi (indices into 0-9 A-Z), country */')
    o.append('static const uint8_t fv_pfx3[FV_PFX3_N][5] = {')
    for s in split:
        o.append('    { %d, %d, %d, %d, %d },   /* %s%s%s-%s%s%s */' % (s + (ALPHA[s[0]], ALPHA[s[1]], ALPHA[s[2]],
                                                                       ALPHA[s[0]], ALPHA[s[1]], ALPHA[s[3]])))
    o.append('};')
    o.append('#endif')
    return '\n'.join(o) + '\n'


def report():
    out = []
    for s2, lo, hi, name in series():
        iso = iso_of(s2, name)
        why = '' if iso else (UNMAPPED.get(s2) or UNMAPPED.get(name) or 'no MCC in fvflag')
        out.append('%s%s-%s%s  %-4s %s%s' % (s2, lo, s2, hi, iso or '-', name, ('  (' + why + ')') if why else ''))
    grid, split = tables()
    n = sum(1 for r in grid for v in r if v and v != SPLIT)
    out.append('')
    out.append('two-character starts with a country: %d of 1296; three-character ranges: %d; bytes %d'
               % (n, len(split), 36 * 36 + 5 * len(split)))
    return '\n'.join(out)


def main(argv):
    if len(argv) == 2 and argv[1] == '--report':
        print(report()); return 0
    if len(argv) == 2 and argv[1].endswith('.h'):
        with open(argv[1], 'w') as f:
            f.write(header())
        return 0
    if len(argv) >= 2:
        for c in argv[1:]:
            print('%-14s %s' % (c, resolve(c) or '-'))
        return 0
    print(__doc__.strip().splitlines()[0]); return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
