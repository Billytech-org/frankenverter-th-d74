# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
import subprocess, sys, numpy as np
B = sys.argv[1]
H = "build/fv_host"
N = 192000
def dec(tag, m, x):
    p = f"{B}/{tag}_{m}.pcm"; x.astype("<i2").tofile(p)
    r = subprocess.run([H, "-v", "own", "rx", p, f"{B}/{tag}_{m}_spk.pcm"], capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip().splitlines()
    return np.fromfile(f"{B}/{tag}_{m}_spk.pcm", "<i2").astype(float), out[-2:] if out else []
runs = {t: np.fromfile(f"{B}/{t}.raw", "<i2") for t in sys.argv[2:]}
for m, M in enumerate("DMR P25 NXDN YSF M17".split()):
    hx = runs["host"][m * N:(m + 1) * N]
    hs, hinfo = dec("host", m, hx)
    line = f"{M:5s} host: {' | '.join(s.strip() for s in hinfo)}"
    print(line)
    for t in sys.argv[2:]:
        if t == "host": continue
        x = runs[t][m * N:(m + 1) * N]
        mod_r = np.corrcoef(x.astype(float), hx.astype(float))[0, 1]
        s, info = dec(t, m, x)
        n = min(len(s), len(hs)); r = np.corrcoef(s[:n], hs[:n])[0, 1] if n else float("nan")
        same = sum(a.strip() == b.strip() for a, b in zip(info, hinfo))
        print(f"      {t:4s}: modulation r {mod_r:.5f}, decoded speech r {r:.5f}, max |diff| {np.abs(s[:n]-hs[:n]).max():.0f}; decode lines same as host: {same}/2")
