# mmdvm-nxdn

`mmdvmnxdn.py` is a Python transcription of the **NXDN** receive path of **MMDVMHost** by Jonathan Naylor, G4KLX —
`NXDNLICH.cpp`, `NXDNSACCH.cpp`, `NXDNFACCH1.cpp`, `NXDNLayer3.cpp`, `NXDNCRC.cpp`, `NXDNConvolution.cpp`, the
`SCRAMBLER` table and the `CNXDNControl::processVoice` dispatch, plus the constants of `NXDNDefines.h`.

It is here, rather than in `tools/`, because it is derived work under the GNU General Public License, version 2
or later, and is not ours to relicense. Upstream: <https://github.com/g4klx/MMDVMHost>. Sibling of
`third_party/mmdvm-rx`, which does the same job for YSF at the modem's acquisition layer.

## Why it exists

`docs/HEADERS.md` section 8: our receiver shares every convention with our transmitter, so a loopback decode
proves only that we agree with ourselves — four green tests of that shape watched a YSF defect ship, and a fifth
watched NXDN's. This is a second implementation, by somebody else, of the receiver our transmissions have to
satisfy, and it reports the decision MMDVMHost would reach rather than only the bits.

    make build/nxdn_dump
    build/nxdn_dump 1 1234 91 8 > /tmp/frames.bits      # RAN, source, destination, voice frames
    python3 third_party/mmdvm-nxdn/mmdvmnxdn.py /tmp/frames.bits

prints one line a frame — LICH octet and fields, both parity verdicts, SACCH CRC, structure, RAN — and the events
MMDVMHost would log. `tests/test_nxdn_ts1a.py` is the same thing as assertions.

## Trusting it

It is a **transcription, not a measurement**. What it rules out is the class of faults where our encoder and our
decoder agree with each other and with nothing else. What it cannot rule out is a fault we share with MMDVM, a
transcription error, or anything the hotspot's own build (WPSD, not necessarily master) does differently.

Two checks keep it from being a decoder that accepts anything, both in `tests/test_nxdn_ts1a.py`: it must refuse a
frame whose FACCH1 halves have been chewed up, and it must refuse the wrong RAN. It was also run against the
pre-fix encoder, where it reports a late entry instead of a header and no end of transmission — so it has been
seen to disagree with us, which is the only evidence that it is reading rather than agreeing.

It carries one deliberate departure from the C, marked in the source: `CNXDNSACCH::decode`'s symbol buffer ends
one entry short of an even number of trellis steps and MMDVM then reads one uninitialised byte. This pads with the
value a flushed encoder would have emitted there (zero) so the result is deterministic.
