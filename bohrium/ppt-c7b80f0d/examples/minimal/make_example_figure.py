#!/usr/bin/env python3
"""make_example_figure.py -- generate the SYNTHETIC example figure at run time.

Skill resources are text-only, so the mock "Figure 1" is produced by this script
instead of being shipped as a binary. The data are invented for the interface demo.
Usage: python3 make_example_figure.py --out assets/fig1_p4.png
"""
import argparse
import os

DATA = {  # (minutes, control %, ExampleCat %)  -- SYNTHETIC
    0: (0, 0), 15: (3, 31), 30: (6, 58), 45: (9, 80), 60: (12, 92),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        t = sorted(DATA)
        plt.figure(figsize=(4.4, 3.0))
        plt.plot(t, [DATA[i][1] for i in t], "o-", color="#4C78A8", label="ExampleCat")
        plt.plot(t, [DATA[i][0] for i in t], "s--", color="#8A8A8A", label="control")
        plt.xlabel("Time (min)")
        plt.ylabel("Removal (%)")
        plt.legend(frameon=False, fontsize=8)
        plt.tight_layout()
        plt.savefig(args.out, dpi=200)
        print(f"OK: wrote {args.out} (matplotlib)")
        return
    except ImportError:
        pass
    # stdlib fallback: minimal PNG writer (no matplotlib)
    import struct
    import zlib
    W, H = 640, 440
    px = [[(255, 255, 255)] * W for _ in range(H)]

    def rect(x0, y0, x1, y1, rgb):
        for yy in range(max(0, y0), min(H, y1)):
            row = px[yy]
            for xx in range(max(0, x0), min(W, x1)):
                row[xx] = rgb

    t_max, v_max = 60.0, 100.0
    ox, oy, pw, ph = 70, 30, 520, 340
    for t in sorted(DATA):
        x = ox + int(t / t_max * pw)
        rect(x - 1, oy, x + 1, oy + ph, (200, 200, 200))
    for idx, key in enumerate((1, 0)):  # ExampleCat then control
        color = (76, 120, 168) if idx == 0 else (138, 138, 138)
        pts = sorted((t, DATA[t][key]) for t in DATA)
        for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
            x0 = ox + int(t0 / t_max * pw)
            x1 = ox + int(t1 / t_max * pw)
            y0 = oy + ph - int(v0 / v_max * ph)
            y1 = oy + ph - int(v1 / v_max * ph)
            steps = max(abs(x1 - x0), 1)
            for i in range(steps + 1):
                xx = x0 + (x1 - x0) * i // steps
                yy = y0 + (y1 - y0) * i // steps
                rect(xx - 2, yy - 2, xx + 3, yy + 3, color)
    raw = b"".join(b"\x00" + b"".join(bytes(px_) for px_ in row) for row in px)
    def chunk(tag, data):
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    with open(args.out, "wb") as fh:
        fh.write(png)
    print(f"OK: wrote {args.out} (stdlib fallback)")


if __name__ == "__main__":
    main()
