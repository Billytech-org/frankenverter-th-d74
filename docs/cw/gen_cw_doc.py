#!/usr/bin/env python3
"""Generate docs/cw/cw_options.html -> a PDF. Every schematic is inline SVG so the PDF stays vector.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander"""
import datetime

WPM = [5, 10, 13, 15, 18, 20, 25, 30, 35]
CARRIER_FULL_MS = 100.0      # measured, src/fv_engine.h:468 / docs/ONAIR_20261213.md
MOD_LIVE_MS = 400.0

def dit(w):
    return 1200.0 / w

rows = []
for w in WPM:
    d = dit(w)
    ok = "yes" if d > CARRIER_FULL_MS * 2 else ("marginal" if d > CARRIER_FULL_MS else "no")
    cls = {"yes": "ok", "marginal": "warn", "no": "bad"}[ok]
    rows.append(f"<tr><td>{w}</td><td>{d:.0f} ms</td><td>{d*3:.0f} ms</td>"
                f"<td class='{cls}'>{ok}</td></tr>")
wpm_rows = "\n".join(rows)

HTML = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>CW on the TH-D74 - every option</title>
<style>
  @page {{ size: A4; margin: 16mm 14mm 16mm 14mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font: 10.5pt/1.5 "DejaVu Serif", Georgia, serif; color: #15171a; }}
  h1 {{ font: 700 21pt/1.25 "DejaVu Sans", sans-serif; margin: 0 0 2mm; letter-spacing: -.2pt; }}
  h2 {{ font: 700 13.5pt/1.3 "DejaVu Sans", sans-serif; margin: 9mm 0 2.5mm; padding-bottom: 1.2mm;
        border-bottom: 1.6pt solid #15171a; page-break-after: avoid; }}
  h3 {{ font: 700 11pt/1.3 "DejaVu Sans", sans-serif; margin: 6mm 0 1.5mm; page-break-after: avoid; }}
  p, li {{ margin: 0 0 2.2mm; }}
  code, .mono {{ font-family: "DejaVu Sans Mono", monospace; font-size: 9pt; background: #f1f2f4;
                 padding: .3mm 1mm; border-radius: 1.5pt; }}
  table {{ border-collapse: collapse; width: 100%; margin: 3mm 0 4mm; font-size: 9.5pt;
           page-break-inside: avoid; }}
  th, td {{ border: .5pt solid #b9bdc4; padding: 1.5mm 2mm; text-align: left; vertical-align: top; }}
  th {{ background: #eceef1; font-family: "DejaVu Sans", sans-serif; font-size: 9pt; }}
  .ok {{ color: #15803d; font-weight: 700; }}
  .warn {{ color: #b45309; font-weight: 700; }}
  .bad {{ color: #b91c1c; font-weight: 700; }}
  .lead {{ font-size: 11.5pt; color: #333; margin-bottom: 4mm; }}
  .box {{ border-left: 2.5pt solid #15171a; background: #f7f8f9; padding: 2.5mm 3mm; margin: 3mm 0;
          page-break-inside: avoid; }}
  .box.alert {{ border-left-color: #b91c1c; background: #fef4f4; }}
  .box.find {{ border-left-color: #15803d; background: #f3faf5; }}
  figure {{ margin: 4mm 0 5mm; page-break-inside: avoid; }}
  figcaption {{ font: 8.8pt/1.35 "DejaVu Sans", sans-serif; color: #4b5159; margin-top: 1.5mm; }}
  .meta {{ font: 9pt "DejaVu Sans", sans-serif; color: #5a6069; margin-bottom: 6mm; }}
  .verdict {{ font: 700 9.5pt "DejaVu Sans", sans-serif; }}
  ul {{ margin: 0 0 2.5mm; padding-left: 5mm; }}
  .src {{ font-size: 8.6pt; color: #5a6069; }}
  svg {{ display: block; margin: 0 auto; }}
  .pb {{ page-break-before: always; }}
</style></head><body>

<h1>CW on the Kenwood TH-D74</h1>
<div class="meta">Every way to put Morse on the air from this radio &middot; schematics, measurements and the
menus to investigate<br>Prepared {datetime.date.today():%-d %B %Y} &middot; TH-D74 FrankenVerter project</div>

<p class="lead">The TH-D74 has no key jack and Kenwood does not list CW among its transmit emissions. That does
not end the question &mdash; it changes it. This document sets out <strong>every</strong> way Morse can leave this
radio, what each one costs, and which of them one measurement already rules out.</p>

<div class="box find">
<strong>New, 14 December 2026:</strong> menu items <strong>172, 173 and 174 are reachable on the radio</strong>.
The V1.11 firmware's menu string table holds <span class="mono">Break-In</span>,
<span class="mono">Delay&nbsp;Time</span>, <span class="mono">Pitch&nbsp;Frequency</span>,
<span class="mono">CW&nbsp;on&nbsp;FM</span> and <span class="mono">Reverse</span> in one run at
0x201054&ndash;0x2010F4, each with a full Japanese label beside it exactly like every shipped item. The published
manual documents only Pitch and Reverse &mdash; the two that make sense for <em>receive</em>. The three it omits
are the three that imply <em>transmit</em>. <strong>Section 7 is now the first thing to do.</strong>
</div>

<h2>1. What the radio is, before we design anything</h2>
<table>
<tr><th style="width:34%">Property</th><th>Value</th><th style="width:20%">Source</th></tr>
<tr><td>Transmit emissions</td><td><span class="mono">F3E, F2D, F1D, F7W</span> &mdash; <strong>no A1A</strong></td><td>User manual &sect;28; service manual p.1-2</td></tr>
<tr><td>Receive emissions</td><td>adds <span class="mono">J3E, A3E, A1A</span> &mdash; A1A is receive <em>only</em></td><td>as above</td></tr>
<tr><td>Transmit ranges (D74A)</td><td>144.000&ndash;147.995, 222.000&ndash;224.995, 430.000&ndash;449.995 MHz</td><td>In-Depth Manual</td></tr>
<tr><td>Power</td><td>5 / 2 / 0.5 / 0.05 W</td><td>In-Depth Manual</td></tr>
<tr><td>Band B</td><td><strong>transmits</strong> &mdash; APRS beacons key on it (Menu 506); this project's ch.7 emulator run keys TX with band B selected at 430.000. One transmitter, gated on frequency, not band.</td><td>In-Depth Manual; project ch.7</td></tr>
<tr><td>CW/SSB/AM demodulation</td><td>band B only</td><td>In-Depth Manual</td></tr>
<tr><td>Frequency stability</td><td>&plusmn;2.0 ppm = &plusmn;290 Hz at 2 m, &plusmn;900 Hz at 70 cm</td><td>spec table</td></tr>
<tr><td>Mic jack</td><td>pin 1 <span class="mono">PTT</span>, pin 2 <span class="mono">33M</span> (3.3 V, 7.5 mA bias), pin 3 <span class="mono">MIC</span> (2 k&Omega;)</td><td>service manual &sect;2.3.10/11</td></tr>
<tr><td>PTT electrical</td><td>plain active-low contact closure, V<sub>IL</sub> &le; 0.4 V</td><td>service manual</td></tr>
<tr><td>Mic drive for nominal deviation</td><td>&asymp; 7.6&ndash;8 mV<sub>rms</sub> @ 1 kHz</td><td>service manual TX level diagram</td></tr>
<tr><td>USB audio</td><td><strong>output only</strong> &mdash; cannot inject a tone</td><td>USB descriptors</td></tr>
<tr><td>Bluetooth</td><td>HSP + SPP only, &le; 4 kHz (no A2DP)</td><td>spec table</td></tr>
<tr><td>CAT keying</td><td><span class="mono">TX</span> keys, <span class="mono">RX</span> unkeys; identical firmware path to a hardware PTT press</td><td>project firmware sweep</td></tr>
</table>

<div class="box alert">
<strong>The warning that governs every circuit below.</strong> On Kenwood handhelds the mic-jack sleeve is
<em>not</em> ground. Tigertronics, on Kenwood HTs specifically: &ldquo;connect the PTT line to the &lsquo;sleeve&rsquo;
of the mic connector. You would expect this to be ground &ndash; but it isn&rsquo;t!&rdquo; VK3YE adds that both
sides of an HT&rsquo;s PTT line may float above earth. <strong>Every keying connection here is opto-isolated.
That is not belt-and-braces; it is the standard practice and the reason K1EL ships a 5000 V barrier.</strong>
</div>

<h2>2. The measurement that decides everything</h2>

<p>This project measured the TH-D74&rsquo;s own transmit envelope on the air on 13 December 2026
(<span class="mono">src/fv_engine.h:468</span>):</p>

<div class="box"><strong>The carrier reaches half amplitude 40 ms after PTT and is full by 100 ms, but the
deviation stays at 20&ndash;25 Hz &mdash; an unmodulated carrier &mdash; until 400 ms.</strong></div>

<p>Two numbers follow from it. <strong>100 ms</strong> is how long the carrier takes to exist, so it is the floor
on any scheme that keys the transmitter per element. <strong>400 ms</strong> is a one-off startup cost before
modulation is live, which matters once per transmission and not at all per element.</p>

{{TIMING_SVG}}

<table>
<tr><th>Speed</th><th>Dit length</th><th>Dah length</th><th>Per-element PTT keying viable?</th></tr>
{wpm_rows}
</table>

<p class="src">Independent agreement: TAPR&rsquo;s 1995 <em>Data Radio Standard Test Methods</em> measured
PTT-to-90%-RF from &lt;12 ms (TEKK data radio) to &gt;410 ms (Icom IC-449A), and packet networks still tune
TxDelay to 150&ndash;400 ms for commercial FM gear. Synthesised radios also chirp while the PLL relocks &mdash;
this one reprograms its PLL on every key-down.</p>

<h2>3. The options, side by side</h2>
<table>
<tr><th style="width:7%">#</th><th style="width:27%">Method</th><th style="width:10%">Emission</th>
<th style="width:13%">Speed</th><th style="width:13%">Hardware</th><th>Verdict</th></tr>
<tr><td>A1</td><td>Keyer keys PTT, per element</td><td>A1A</td><td class="bad">1&ndash;3 WPM</td><td>opto + keyer</td><td class="bad">Ruled out by the 100 ms carrier rise</td></tr>
<tr><td>A2</td><td>CAT <span class="mono">TX</span>/<span class="mono">RX</span> per element</td><td>A1A</td><td class="bad">&lt;1 WPM</td><td>none</td><td class="bad">Worse than A1 &mdash; adds USB jitter on top</td></tr>
<tr><td>B1</td><td>Keyer sidetone &rarr; mic, PTT held</td><td>F2A (MCW)</td><td class="ok">10&ndash;35 WPM</td><td>opto + keyer + pad</td><td class="ok">The proven path. Two published builds do exactly this</td></tr>
<tr><td>B2</td><td>Keyer logic gate &rarr; external sine osc &rarr; mic</td><td>F2A</td><td class="ok">10&ndash;35 WPM</td><td>+ oscillator</td><td class="ok">Cleaner tone than a square-wave sidetone</td></tr>
<tr><td>B3</td><td>PC audio &rarr; pad &rarr; mic; PTT by opto</td><td>F2A</td><td class="warn">host-timed</td><td>sound card + opto</td><td class="warn">Works, but OS scheduling jitters the elements</td></tr>
<tr><td>B4</td><td>Bluetooth HSP audio as the tone path</td><td>F2A</td><td class="bad">poor</td><td>none</td><td class="bad">&le;4 kHz codec, uncontrolled latency</td></tr>
<tr><td>C1</td><td><strong>Frank generates keyed tone in the DSP</strong></td><td>F2A</td><td class="ok">any</td><td class="ok">none</td><td class="ok">Exact timing, no wiring, PTT held</td></tr>
<tr><td>C2</td><td><strong>Frank shifts the carrier (&ldquo;CW on FM&rdquo;)</strong></td><td>F1A-like</td><td class="ok">any</td><td class="ok">none</td><td class="ok">Copyable on any CW/SSB receiver</td></tr>
<tr><td>C3</td><td>Frank keys the carrier itself</td><td>A1A</td><td>&mdash;</td><td>&mdash;</td><td class="bad">Impossible &mdash; Frank owns the modulator, not the PA key</td></tr>
<tr><td>D</td><td><strong>The radio&rsquo;s own menus 172/173/174</strong></td><td>?</td><td>?</td><td class="ok">none</td><td class="warn">Unknown and now the first thing to establish</td></tr>
</table>

<h2 class="pb">4. Where each option injects</h2>
{{BLOCK_SVG}}

<h2>5. Schematics</h2>

<h3>5.1 &nbsp;Opto-isolated PTT &mdash; required by A1, B1, B2, B3</h3>
{{PTT_SVG}}
<p class="src">PC817 is preferred over the commonly cited 4N35: V<sub>CEO</sub> 80 V against the 4N35&rsquo;s 30 V,
both 5 kV isolation, CTR 50&ndash;600%. Curtis&rsquo;s own 1992 application note gives the discrete equivalent:
2N4401 with a 1 k&Omega; base resistor and a 1N4006 reverse clamp; a reed relay needs a 1N4148 flyback diode.</p>

<h3>5.2 &nbsp;MCW: keyed tone into the mic input &mdash; B1 and B2</h3>
{{MCW_SVG}}
<p class="src">Levels: the mic input wants roughly <strong>5&ndash;8 mV into 2 k&Omega;</strong>, so a
headphone-level source needs 30&ndash;45 dB of pad. One published build used 22 k&Omega; + 680 &Omega;
(&asymp; 30.5 dB) with a 10 &micro;F DC block. Use a <strong>sine of 600&ndash;800 Hz with a 2&ndash;3 cycle rise
and fall</strong>, not a square wave: FM pre-emphasis rises 6 dB/octave ahead of the clipper, so square-wave
harmonics are emphasised and then clipped into splatter.</p>

<h3>5.3 &nbsp;The series mic/PTT variant</h3>
<p>Some Kenwood and Yaesu handhelds put PTT and mic audio on the same conductor, keyed by pulling it to ground
through a resistor. The only measured data found for this arrangement (on a Yaesu FT3DE) is: 10 k&Omega; too high
to key; <strong>8.2 k, 6.8 k and 3.9 k&Omega; all key reliably</strong>; the line sits at 2.6 V open-circuit and
about 2 V with 8k2 or 6k8 fitted. Meter your own jack before assuming which arrangement the D74 uses &mdash; the
service manual names the pins but never says which physical contact is which, and the third-party pinouts on the
web contradict each other.</p>

<h3 class="pb">5.4 &nbsp;Option C &mdash; no external circuit at all</h3>
{{FRANK_SVG}}
<p>Frank already owns the modulation path: it emits calibrated deviation in kHz
(<span class="mono">tx_fs_per_khz</span>, four 4FSK levels measured at 2.98&ndash;3.06 kHz outer), and it already
sends unmodulated carrier as DMR slot padding. Generating Morse is a matter of emitting the right deviation for
the right number of samples. <strong>The DSP times its own elements, so there is no USB jitter, no PLL chirp and
no external hardware &mdash; and the 400 ms modulator startup is already handled by
<span class="mono">FV_TX_HOLD_MS</span>.</strong></p>
<p><strong>C1 (MCW)</strong> emits a keyed audio tone as the modulating signal: anyone listening in FM hears
Morse. <strong>C2 (&ldquo;CW on FM&rdquo;)</strong> shifts the carrier between two deviations &mdash; a receiver
in CW or SSB mode tuned to the mark frequency hears clean Morse with no audio tone involved at all. C2 is very
probably what Kenwood&rsquo;s own <span class="mono">CW on FM</span> menu string means.</p>

<h2>6. Keyers, if you go the hardware route</h2>
<table>
<tr><th style="width:20%">Keyer</th><th style="width:12%">Status</th><th style="width:13%">Price</th><th>Notes</th></tr>
<tr><td><strong>K3NG Arduino</strong></td><td class="ok">Active</td><td>cost of an Arduino</td><td><strong>Recommended.</strong> Open source, wiki edited Oct 2026, emulates the WinKeyer host protocol, per-transmitter PTT lead / tail / hang in EEPROM, and its documentation explicitly names the FM case. <span class="mono">OPTION_SIDETONE_DIGITAL_OUTPUT_NO_SQUARE_WAVE</span> gives a logic-level gate for an external oscillator (option B2).</td></tr>
<tr><td>K1EL WinKeyer (WK3)</td><td class="ok">Current</td><td>$10.75 (IC)</td><td>Industry standard host protocol. WKUSB-AF output is an optically coupled SSR: 5000 V barrier, &plusmn;350 V at 120 mA. Serial format is <strong>8N2</strong>, not the widely repeated 8N1.</td></tr>
<tr><td>nanoKeyer</td><td class="ok">Available</td><td>47 EUR</td><td>WinKeyer-compatible kit.</td></tr>
<tr><td>Curtis 8044 / 8044ABM</td><td class="bad">Out of production</td><td>&mdash;</td><td>Per Curtis&rsquo;s own notice. Still the reference for mode A vs B.</td></tr>
<tr><td>Logikey K-5</td><td class="bad">Discontinued 2018</td><td>&mdash;</td><td>&ldquo;a 300%+ increase in the price of chips&rdquo;.</td></tr>
</table>
<p class="src"><strong>Mode A vs B,</strong> from John Curtis&rsquo;s 1992 application note: in mode B the keyer
sends one additional element after the paddles are released. His own stated drawback &mdash; &ldquo;the window for
action on the &lsquo;B&rsquo; type is one-half that on the &lsquo;A&rsquo; type&rdquo;. Accu-Keyer, AEA, Heath,
Nye, MFJ and Ten-Tec were all mode B.</p>
<p class="src"><strong>Both vendors describe this exact application in their own words.</strong> K1EL&rsquo;s K45
manual: &ldquo;Common practice is to key the transmitter with PTT and feed keyed audio tones into the microphone
input.&rdquo; K3NG&rsquo;s wiki, on PTT lead and tail: useful for &ldquo;FM fox transmitters that need to have PTT
keyed and sidetone pumped into the microphone line.&rdquo; Two published construction articles do the same job:
VK3YE&rsquo;s MorseBox (<em>Amateur Radio</em>, June 2000 &mdash; twin-T sine oscillator, relay PTT with a ~3 s
capacitor hold so the carrier stays up between elements, mic muted, metal case) and ON7DQ&rsquo;s OST Morse Box
(2018/2020 &mdash; Arduino DDS sine, mic mute, PTT delay 0.5&ndash;10 s, <strong>10&ndash;35 WPM</strong>).</p>

<h2>7. The menus &mdash; do this first</h2>
<p>Menu 170 and 171 are documented and are receive-side settings. 172, 173 and 174 are reachable but undocumented,
and the firmware string table says what they are likely to be. <strong>Record what each one shows and every
option it offers</strong> &mdash; that single page of notes decides whether sections 5 and 6 are needed at all.</p>
<table>
<tr><th style="width:12%">Menu</th><th style="width:26%">Expected</th><th>What to write down</th></tr>
<tr><td>121</td><td>CW Width</td><td>Range (expected 0.3&ndash;2.0 kHz). Receive filter &mdash; confirm it only affects RX.</td></tr>
<tr><td>170</td><td>Pitch Frequency</td><td>Range (expected 400&ndash;1000 Hz). The In-Depth Manual calls this the frequency for <em>playing back received</em> Morse.</td></tr>
<tr><td>171</td><td>Reverse</td><td>On/off. Sideband reversal on receive.</td></tr>
<tr><td><strong>172</strong></td><td><span class="mono">Break-In</span>?</td><td>Its options &mdash; <span class="mono">Off / Semi / Full</span> would be decisive: break-in only means something for a transmitter.</td></tr>
<tr><td><strong>173</strong></td><td><span class="mono">Delay Time</span>?</td><td>Range and units. A break-in hang time.</td></tr>
<tr><td><strong>174</strong></td><td><span class="mono">CW on FM</span>?</td><td><strong>The important one.</strong> On/off? Any sub-options? Then: does the radio behave differently on a key-up with it enabled?</td></tr>
</table>
<p>Also worth checking while you are in there: whether any of these appear only with band B selected, whether
they grey out in DV, and whether turning them on changes what Menu 121/170 offer.</p>

<h2>8. Legality</h2>
<p>CW is permitted on any frequency authorised to the licensee (&sect;97.305(a)). <strong>MCW is not permitted in
144.0&ndash;144.1 MHz</strong>, but is permitted above 144.1, throughout 222&ndash;225 and across 70 cm &mdash; so
options B and C1 are legal everywhere this radio transmits except the bottom 100 kHz of 2 m.</p>
<p class="src">One correction worth carrying: &ldquo;144.100 is the national CW calling frequency&rdquo; is
folklore. The ARRL band plan lists <strong>144.200, 222.100 and 432.100</strong>.</p>

<h2>9. Recommendation</h2>
<ol>
<li><strong>Read menus 172, 173 and 174</strong> and write down every option. If <span class="mono">CW on FM</span>
is a working transmit function, the radio already does in firmware what sections 5 and 6 build in hardware, and
the project&rsquo;s job becomes driving it rather than replacing it.</li>
<li><strong>Meter the mic jack</strong> &mdash; tip, ring and sleeve against the service manual&rsquo;s pin names.
Two minutes, and every circuit in section 5 depends on it.</li>
<li><strong>If the menus turn out to be inert,</strong> implement <strong>C2</strong> in Frank: it needs no
hardware, times its elements in the DSP, and reuses the gated PTT, the 10 s ceiling and the dead-man that are
already flying.</li>
<li><strong>Build hardware (B1/B2 on K3NG) only if</strong> CW is wanted without the Frank firmware loaded.</li>
</ol>
<p class="src"><strong>Honest gaps.</strong> No published measurement exists of the maximum usable WPM through an
FM handheld&rsquo;s PTT line, of PTT-to-RF time for any modern handheld other than the one measured here, or of
CAT-PTT latency and jitter on any radio. Where this document gives a speed for options A1&ndash;A2 it is derived
from the measured envelope, not observed. The jitter figures that do exist come from libcw&rsquo;s own regression
tests: userspace element error &minus;10% at 24 WPM, and &minus;39% to +28% at 60 WPM.</p>

</body></html>
"""

# ---------------------------------------------------------------- diagrams
def timing_svg():
    x0, w = 70, 640
    def ms2x(ms):
        return x0 + w * ms / 500.0
    p = []
    p.append(f'<svg viewBox="0 0 760 250" width="100%" xmlns="http://www.w3.org/2000/svg" font-family="DejaVu Sans, sans-serif">')
    p.append('<rect width="760" height="250" fill="#fff"/>')
    # axis
    p.append(f'<line x1="{x0}" y1="200" x2="{x0+w}" y2="200" stroke="#15171a" stroke-width="1.2"/>')
    for ms in (0, 100, 200, 300, 400, 500):
        x = ms2x(ms)
        p.append(f'<line x1="{x:.1f}" y1="200" x2="{x:.1f}" y2="205" stroke="#15171a" stroke-width="1"/>')
        p.append(f'<text x="{x:.1f}" y="217" font-size="10" text-anchor="middle" fill="#4b5159">{ms} ms</text>')
    # PTT
    p.append(f'<text x="8" y="48" font-size="10" fill="#15171a">PTT</text>')
    p.append(f'<path d="M{x0},60 L{x0},36 L{x0+w},36" fill="none" stroke="#15171a" stroke-width="1.6"/>')
    # carrier envelope
    p.append(f'<text x="8" y="104" font-size="10" fill="#15171a">carrier</text>')
    xf, xh = ms2x(100), ms2x(40)
    p.append(f'<path d="M{x0},120 C{xh:.1f},120 {xh:.1f},82 {xf:.1f},82 L{x0+w},82" fill="none" stroke="#1d4ed8" stroke-width="2"/>')
    p.append(f'<line x1="{xh:.1f}" y1="78" x2="{xh:.1f}" y2="200" stroke="#1d4ed8" stroke-width=".7" stroke-dasharray="3,3"/>')
    p.append(f'<line x1="{xf:.1f}" y1="78" x2="{xf:.1f}" y2="200" stroke="#1d4ed8" stroke-width=".7" stroke-dasharray="3,3"/>')
    p.append(f'<text x="{xh+3:.1f}" y="74" font-size="9" fill="#1d4ed8">40 ms half</text>')
    p.append(f'<text x="{xf+3:.1f}" y="60" font-size="9" fill="#1d4ed8" font-weight="bold">100 ms full carrier</text>')
    # modulation
    p.append(f'<text x="8" y="160" font-size="10" fill="#15171a">deviation</text>')
    xm = ms2x(400)
    p.append(f'<path d="M{x0},170 L{xm:.1f},170 L{xm:.1f},140 L{x0+w},140" fill="none" stroke="#b45309" stroke-width="2"/>')
    p.append(f'<line x1="{xm:.1f}" y1="136" x2="{xm:.1f}" y2="200" stroke="#b45309" stroke-width=".7" stroke-dasharray="3,3"/>')
    p.append(f'<text x="{ms2x(200):.1f}" y="166" font-size="9" fill="#b45309" text-anchor="middle">20-25 Hz: unmodulated carrier</text>')
    p.append(f'<text x="{xm+4:.1f}" y="132" font-size="9" fill="#b45309" font-weight="bold">400 ms modulation live</text>')
    # dit rulers
    y = 236
    for wpm, col in ((20, "#b91c1c"), (10, "#b45309")):
        d = 1200.0 / wpm
        p.append(f'<line x1="{x0}" y1="{y}" x2="{ms2x(d):.1f}" y2="{y}" stroke="{col}" stroke-width="3"/>')
        p.append(f'<text x="{ms2x(d)+6:.1f}" y="{y+3.5}" font-size="9" fill="{col}">one dit at {wpm} WPM = {d:.0f} ms</text>')
        y += 0
        y = 248
    p.append('</svg>')
    return ('<figure>' + "".join(p) +
            '<figcaption><strong>Figure 1.</strong> The measured key-up envelope of this radio (13 December 2026), '
            'against the length of a single dit. A 20 WPM dit is gone before the carrier has finished rising; even '
            'at 10 WPM the dit and the carrier rise are the same order. This is why nothing in the prior art keys '
            'an FM transmitter element by element.</figcaption></figure>')

def block_svg():
    p = ['<svg viewBox="0 0 760 330" width="100%" xmlns="http://www.w3.org/2000/svg" font-family="DejaVu Sans, sans-serif">',
         '<rect width="760" height="330" fill="#fff"/>']
    def box(x, y, w, h, label, sub="", fill="#eceef1", stroke="#15171a"):
        p.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="3" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>')
        p.append(f'<text x="{x+w/2}" y="{y+(h/2 if not sub else h/2-4)}" font-size="10.5" text-anchor="middle" fill="#15171a" font-weight="bold">{label}</text>')
        if sub:
            p.append(f'<text x="{x+w/2}" y="{y+h/2+10}" font-size="8.5" text-anchor="middle" fill="#4b5159">{sub}</text>')
    def arrow(x1, y1, x2, y2, col="#15171a", dash=""):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        p.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{col}" stroke-width="1.4" marker-end="url(#ah)"{d}/>')
    p.append('<defs><marker id="ah" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">'
             '<path d="M0,0 L0,6 L7,3 z" fill="#15171a"/></marker></defs>')
    # radio outline
    p.append('<rect x="250" y="20" width="490" height="290" rx="6" fill="none" stroke="#9aa0a8" stroke-width="1.4" stroke-dasharray="6,4"/>')
    p.append('<text x="735" y="38" font-size="9.5" text-anchor="end" fill="#6b7280">TH-D74</text>')

    box(275, 60, 120, 44, "MIC pin 3", "2 kOhm, ~8 mV")
    box(275, 128, 120, 44, "PTT pin 1", "active low")
    box(275, 210, 120, 44, "C674x DSP", "Frank runs here", "#e8f0fe", "#1d4ed8")
    box(455, 128, 120, 44, "FM modulator")
    box(620, 128, 100, 44, "PA / antenna")

    arrow(395, 82, 455, 145)
    arrow(395, 150, 455, 150)
    arrow(395, 232, 455, 172, "#1d4ed8")
    arrow(575, 150, 620, 150)

    # external
    box(20, 60, 200, 44, "Keyer sidetone / oscillator", "options B1, B2, B3", "#fff7ed", "#b45309")
    box(20, 128, 200, 44, "Keyer PTT via opto", "options A1, B1-B3", "#fff7ed", "#b45309")
    box(20, 210, 200, 44, "CAT over USB", "FK T - option C", "#e8f0fe", "#1d4ed8")
    arrow(220, 82, 275, 82, "#b45309")
    arrow(220, 150, 275, 150, "#b45309")
    arrow(220, 232, 275, 232, "#1d4ed8")

    p.append('<text x="250" y="286" font-size="9" fill="#b91c1c" font-weight="bold">'
             'Option C3 would need to key here - and nothing in the radio exposes the PA key to the DSP.</text>')
    p.append('<line x1="600" y1="196" x2="670" y2="178" stroke="#b91c1c" stroke-width="1.2" marker-end="url(#ah)" stroke-dasharray="4,3"/>')
    p.append('</svg>')
    return ('<figure>' + "".join(p) +
            '<figcaption><strong>Figure 2.</strong> Where each option injects. The hardware options (orange) reach '
            'the radio only through the mic jack. Frank (blue) sits inside, between the vocoder and the modulator, '
            'which is why it can shape the transmitted signal exactly but can never key the carrier itself.'
            '</figcaption></figure>')

def ptt_svg():
    p = ['<svg viewBox="0 0 760 260" width="100%" xmlns="http://www.w3.org/2000/svg" font-family="DejaVu Sans, sans-serif">',
         '<rect width="760" height="260" fill="#fff"/>',
         '<defs><marker id="a2" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">'
         '<path d="M0,0 L0,6 L7,3 z" fill="#15171a"/></marker></defs>']
    L = '<line x1="{}" y1="{}" x2="{}" y2="{}" stroke="#15171a" stroke-width="1.5"/>'
    T = '<text x="{}" y="{}" font-size="9.5" fill="#15171a">{}</text>'
    # keyer side
    p.append('<rect x="30" y="70" width="130" height="80" rx="3" fill="#fff7ed" stroke="#b45309" stroke-width="1.3"/>')
    p.append('<text x="95" y="104" font-size="10.5" text-anchor="middle" font-weight="bold">K3NG keyer</text>')
    p.append('<text x="95" y="120" font-size="8.5" text-anchor="middle" fill="#4b5159">PTT pin, active high</text>')
    p.append(L.format(160, 95, 215, 95))
    p.append(T.format(168, 88, "PTT out"))
    # series resistor
    p.append('<rect x="215" y="86" width="42" height="18" fill="#fff" stroke="#15171a" stroke-width="1.3"/>')
    p.append(T.format(219, 80, "330R"))
    p.append(L.format(257, 95, 300, 95))
    # opto
    p.append('<rect x="300" y="55" width="120" height="110" rx="3" fill="#f1f2f4" stroke="#15171a" stroke-width="1.4"/>')
    p.append('<text x="360" y="48" font-size="10" text-anchor="middle" font-weight="bold">PC817</text>')
    # LED
    p.append('<path d="M322,88 L340,95 L322,102 z" fill="#15171a"/>')
    p.append(L.format(340, 85, 340, 105))
    p.append(L.format(300, 95, 322, 95))
    p.append(L.format(340, 95, 360, 95))
    p.append(L.format(360, 95, 360, 140))
    p.append(L.format(360, 140, 300, 140))
    p.append(L.format(300, 140, 300, 95))
    p.append('<path d="M345,78 L352,71 M349,82 L356,75" stroke="#15171a" stroke-width="1"/>')
    # transistor side
    p.append(L.format(395, 70, 395, 150))
    p.append(L.format(380, 85, 395, 92))
    p.append(L.format(380, 105, 395, 112))
    p.append(L.format(395, 70, 440, 70))
    p.append(L.format(395, 150, 440, 150))
    p.append('<text x="310" y="180" font-size="8.5" fill="#4b5159">5 kV isolation barrier</text>')
    p.append('<line x1="360" y1="40" x2="360" y2="190" stroke="#b91c1c" stroke-width="1" stroke-dasharray="5,4"/>')
    # radio side
    p.append(L.format(440, 70, 560, 70))
    p.append(L.format(440, 150, 560, 150))
    p.append('<rect x="560" y="50" width="160" height="120" rx="3" fill="#eceef1" stroke="#15171a" stroke-width="1.3"/>')
    p.append('<text x="640" y="82" font-size="10.5" text-anchor="middle" font-weight="bold">TH-D74 mic jack</text>')
    p.append('<text x="640" y="100" font-size="9" text-anchor="middle">pin 1 PTT</text>')
    p.append('<text x="640" y="116" font-size="9" text-anchor="middle">pin 2 33M (3.3 V)</text>')
    p.append('<text x="640" y="132" font-size="9" text-anchor="middle">pin 3 MIC</text>')
    p.append('<text x="640" y="152" font-size="8.5" text-anchor="middle" fill="#b91c1c">sleeve is NOT ground</text>')
    p.append('<text x="455" y="64" font-size="9" fill="#4b5159">to PTT</text>')
    p.append('<text x="455" y="165" font-size="9" fill="#4b5159">to the jack\'s own return, NOT to keyer ground</text>')
    p.append('<text x="30" y="225" font-size="9" fill="#4b5159">Transistor equivalent (Curtis AN, 1992): 2N4401, 1 kOhm base resistor, 1N4006 reverse clamp across the keyed line.</text>')
    p.append('<text x="30" y="242" font-size="9" fill="#4b5159">Reed relay equivalent: coil driven from the keyer pin, 1N4148 flyback across the coil, contacts across PTT and its return.</text>')
    p.append('</svg>')
    return ('<figure>' + "".join(p) +
            '<figcaption><strong>Figure 3.</strong> Opto-isolated PTT. The isolation is not optional on a Kenwood '
            'handheld: the mic jack\'s return may float above earth, so the keyer\'s ground and the radio\'s must '
            'never meet.</figcaption></figure>')

def mcw_svg():
    p = ['<svg viewBox="0 0 760 300" width="100%" xmlns="http://www.w3.org/2000/svg" font-family="DejaVu Sans, sans-serif">',
         '<rect width="760" height="300" fill="#fff"/>']
    L = '<line x1="{}" y1="{}" x2="{}" y2="{}" stroke="#15171a" stroke-width="1.5"/>'
    # tone source
    p.append('<rect x="25" y="40" width="140" height="70" rx="3" fill="#fff7ed" stroke="#b45309" stroke-width="1.3"/>')
    p.append('<text x="95" y="68" font-size="10.5" text-anchor="middle" font-weight="bold">Keyed tone</text>')
    p.append('<text x="95" y="84" font-size="8.5" text-anchor="middle" fill="#4b5159">600-800 Hz sine</text>')
    p.append('<text x="95" y="97" font-size="8.5" text-anchor="middle" fill="#4b5159">2-3 cycle envelope</text>')
    # pad
    p.append(L.format(165, 75, 215, 75))
    p.append('<rect x="215" y="66" width="46" height="18" fill="#fff" stroke="#15171a" stroke-width="1.3"/>')
    p.append('<text x="238" y="62" font-size="9" text-anchor="middle">22k</text>')
    p.append(L.format(261, 75, 330, 75))
    # shunt
    p.append(L.format(300, 75, 300, 115))
    p.append('<rect x="291" y="115" width="18" height="40" fill="#fff" stroke="#15171a" stroke-width="1.3"/>')
    p.append('<text x="318" y="140" font-size="9">680R</text>')
    p.append(L.format(300, 155, 300, 185))
    p.append(L.format(270, 185, 330, 185))
    p.append(L.format(280, 192, 320, 192))
    p.append(L.format(290, 199, 310, 199))
    p.append('<text x="336" y="190" font-size="8.5" fill="#4b5159">jack return</text>')
    # DC block
    p.append(L.format(330, 75, 360, 75))
    p.append(L.format(360, 60, 360, 90))
    p.append(L.format(372, 60, 372, 90))
    p.append('<text x="366" y="52" font-size="9" text-anchor="middle">10uF</text>')
    p.append(L.format(372, 75, 470, 75))
    p.append('<text x="400" y="68" font-size="8.5" fill="#4b5159">~5-8 mV</text>')
    # radio
    p.append('<rect x="470" y="35" width="170" height="160" rx="3" fill="#eceef1" stroke="#15171a" stroke-width="1.3"/>')
    p.append('<text x="555" y="62" font-size="10.5" text-anchor="middle" font-weight="bold">TH-D74</text>')
    p.append('<text x="555" y="80" font-size="9" text-anchor="middle">pin 3 MIC, 2 kOhm</text>')
    p.append('<text x="555" y="104" font-size="9" text-anchor="middle">pre-emphasis 6 dB/oct</text>')
    p.append('<text x="555" y="120" font-size="9" text-anchor="middle">clipper, 5 kHz max dev</text>')
    p.append('<text x="555" y="136" font-size="9" text-anchor="middle">FM modulator</text>')
    p.append('<text x="555" y="166" font-size="8.5" text-anchor="middle" fill="#b45309">PTT held for the whole</text>')
    p.append('<text x="555" y="179" font-size="8.5" text-anchor="middle" fill="#b45309">transmission (Figure 3)</text>')
    # note
    p.append('<text x="25" y="235" font-size="9" fill="#4b5159">Pad: 22k + 680R is about 30.5 dB. Check the level with the radio\'s own deviation: too much drive is clipped into splatter,</text>')
    p.append('<text x="25" y="251" font-size="9" fill="#4b5159">too little is weak and noisy. Mute or unplug the microphone element while keying so room noise is not transmitted.</text>')
    p.append('<text x="25" y="273" font-size="9" fill="#b91c1c" font-weight="bold">A square-wave sidetone is the usual mistake: pre-emphasis lifts its harmonics 6 dB/octave before the clipper sees them.</text>')
    p.append('</svg>')
    return ('<figure>' + "".join(p) +
            '<figcaption><strong>Figure 4.</strong> MCW tone injection (options B1 and B2), shown with the '
            'published 22k/680R pad and a 10 uF DC block. PTT is held by the circuit in Figure 3 for the whole '
            'transmission; only the tone is keyed.</figcaption></figure>')

def frank_svg():
    p = ['<svg viewBox="0 0 760 250" width="100%" xmlns="http://www.w3.org/2000/svg" font-family="DejaVu Sans, sans-serif">',
         '<rect width="760" height="250" fill="#fff"/>',
         '<defs><marker id="a3" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">'
         '<path d="M0,0 L0,6 L7,3 z" fill="#1d4ed8"/></marker></defs>']
    # C1 waveform
    p.append('<text x="20" y="34" font-size="10.5" font-weight="bold" fill="#15171a">C1 - MCW: the DSP emits a keyed audio tone as the modulating signal</text>')
    y = 70
    x = 40
    import math
    d = []
    for i in range(0, 680):
        xx = 40 + i
        on = (i // 60) % 3 != 2
        amp = 16 if on else 0
        d.append(("M" if i == 0 else "L") + f"{xx},{y - amp*math.sin(i/3.0):.1f}")
    p.append('<path d="' + " ".join(d) + '" fill="none" stroke="#1d4ed8" stroke-width="1.1"/>')
    p.append(f'<line x1="40" y1="{y}" x2="720" y2="{y}" stroke="#9aa0a8" stroke-width=".6"/>')
    p.append('<text x="40" y="104" font-size="8.5" fill="#4b5159">Heard as Morse by anyone listening in FM. Emission F2A.</text>')
    # C2
    p.append('<text x="20" y="144" font-size="10.5" font-weight="bold" fill="#15171a">C2 - "CW on FM": the DSP shifts the carrier between two deviations</text>')
    y2 = 186
    seg = []
    for i in range(0, 12):
        on = i % 3 != 2
        x1 = 40 + i * 56
        x2 = x1 + 56
        yy = y2 - 20 if on else y2
        seg.append(f'M{x1},{yy} L{x2},{yy}')
        if i:
            prev = y2 - 20 if (i - 1) % 3 != 2 else y2
            seg.append(f'M{x1},{prev} L{x1},{yy}')
    p.append('<path d="' + " ".join(seg) + '" fill="none" stroke="#1d4ed8" stroke-width="1.8"/>')
    p.append(f'<line x1="40" y1="{y2+8}" x2="720" y2="{y2+8}" stroke="#9aa0a8" stroke-width=".6"/>')
    p.append(f'<text x="726" y="{y2-16}" font-size="8.5" fill="#1d4ed8">mark</text>')
    p.append(f'<text x="726" y="{y2+4}" font-size="8.5" fill="#4b5159">space</text>')
    p.append('<text x="40" y="222" font-size="8.5" fill="#4b5159">A receiver in CW or SSB mode, tuned to the mark frequency, hears clean Morse with no audio tone in the path at all.</text>')
    p.append('<text x="40" y="238" font-size="8.5" fill="#4b5159">Frank already emits calibrated deviation in kHz - four 4FSK levels, outer measured at 2.98-3.06 kHz - so this is a choice of levels, not new hardware.</text>')
    p.append('</svg>')
    return ('<figure>' + "".join(p) +
            '<figcaption><strong>Figure 5.</strong> The two firmware options. Both hold PTT for the whole '
            'transmission and key only the modulation, so the 100 ms carrier rise is paid once instead of once '
            'per element, and element timing is set by the DSP\'s own sample clock.</figcaption></figure>')

html = (HTML.replace("{{TIMING_SVG}}", timing_svg())
            .replace("{{BLOCK_SVG}}", block_svg())
            .replace("{{PTT_SVG}}", ptt_svg())
            .replace("{{MCW_SVG}}", mcw_svg())
            .replace("{{FRANK_SVG}}", frank_svg()))
open("cw_options.html", "w").write(html)
print("wrote cw_options.html (%d bytes)" % len(html))
