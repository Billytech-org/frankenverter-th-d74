# third_party/

Code here is **not** under this project's licence. Each item keeps its upstream author's terms, and none of it is
included in, or linked into, anything that runs on the radio: `franken/`, `src/` (apart from `fv_voc_neo.c` and
`fv_perm.h`), `dsp/` and `arm/` never include or import any of it. It is used on the host only - as a test oracle,
or by host tools that a user builds for themselves.

| Directory | What | Licence | Used by |
|---|---|---|---|
| `mbelib-neo/` | AMBE+2 / IMBE vocoder library, by arancormonk and contributors. **A git submodule**: this repository holds only its URL and a commit pin (`361e0c1c`). Run `git submodule update --init` to fetch it. | upstream's own terms; see its README and `LICENSES/`. Contributions are GPL-2.0-or-later; upstream itself asserts no single licence for the combined distribution. | `src/fv_voc_neo.c` and the host tools `build/fv_host`, `fv_dvnet`, `fv_ysfnet` (the `-v neo` back end); the host test suite |
| `mmdvm-rx/` | Python transcription of the YSF receive path of G4KLX's **MMDVM** modem firmware | GPL-2.0-or-later (`../LICENSES/GPL-2.0-or-later.txt`) | `tests/emu/b_dsp.py` (an independent receiver for our transmitter) |
| `mmdvm-nxdn/` | Python transcription of G4KLX's **MMDVMHost** NXDN receive path | GPL-2.0-or-later (`../LICENSES/GPL-2.0-or-later.txt`) | `tests/test_nxdn_ts1a.py` |

The two MMDVM transcriptions exist because a receiver that shares every convention with our own transmitter can
only prove that we agree with ourselves; these are second implementations, by somebody else, of the receivers our
transmissions actually have to satisfy. Each directory's own README gives the upstream files, the upstream URL and
how it was validated. Any future third-party component belongs here, on the same terms.
