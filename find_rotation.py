#!/usr/bin/env python3
"""For every model and paper size, find out whether Brother's filter turns the
page (found 28 Nov: it turns Japanese envelopes upside down).

A page with one black block near the top-left corner goes in; where the block
comes out says what Brother did: "0" (as is), "180" (upside down), or another
word if it is something else. Result: rotation.json, read by make_ppds.py.
Needs: colima running, docker image "brother-key", keys.json.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "probe"))
import langs  # noqa: E402

KEYS = json.load(open(os.path.join(HERE, "keys.json")))

IN_BOX = r'''
import json, os, re, subprocess, sys
jobs = json.load(sys.stdin); out = {}
R = "/opt/brother/Printers"
for model, sizes in jobs.items():
    d = f"{R}/{model}"; rc0 = open(f"{d}/inf/br{model}rc").read()
    binary = next(b for b in (f"{d}/lpd/x86_64/br{model}filter", f"{d}/lpd/i686/br{model}filter") if os.path.exists(b))
    for size, (w, h) in sizes.items():
        rows = []
        for y in range(h):
            if 200 <= y < 300:
                rows.append(b"\x00\x00\x00" * 100 + b"\xff\xff\xff" * (w - 100))
            else:
                rows.append(b"\xff\xff\xff" * w)
        page = b"P6\n%d %d\n255\n" % (w, h) + b"".join(rows)
        open("/tmp/rc", "w").write(re.sub(r"^PageSize=.*$", f"PageSize={size}", rc0, flags=re.M))
        p = subprocess.run([binary, "-pi", f"{d}/inf/paperinfij2", "-rc", "/tmp/rc"], input=page, capture_output=True)
        out[f"{model}|{size}"] = p.stdout.hex()
json.dump(out, sys.stdout)
'''


def where(blob):
    h, rows = langs.decode_pwg(blob)[0]
    W, H = h["width"], h["height"]
    ys = [y for y, r in enumerate(rows) if r != b"\xff" * len(r)]
    if not ys:
        return "no ink", W, H
    r = rows[ys[0]]
    xs = [x for x in range(W) if r[x * 3] < 128]
    y0, y1, x0, x1 = ys[0], ys[-1], xs[0], xs[-1]
    if (y0, y1, x0, x1) == (200, 299, 0, 99):
        return "0", W, H
    # Brother's upside-down turn: output row r = input row H - r (row H counts
    # as row H-1), each row mirrored. So rows 200..299 land on H-299..H-200.
    if (y0, y1, x0, x1) == (H - 299, H - 200, W - 100, W - 1):
        return "180", W, H
    return f"block at rows {y0}-{y1} cols {x0}-{x1}", W, H


if __name__ == "__main__":
    jobs = {}
    for model, e in KEYS.items():
        if e.get("generation") == "old":
            continue
        jobs[model] = {s: wh for s, wh in e["paper"].items() if e["runs"].get(f"PageSize={s}", {}).get("format") == "pjl+pwg"}
    print(f"{sum(len(v) for v in jobs.values())} model/size pairs")
    p = subprocess.run(["docker", "run", "--rm", "-i", "--platform", "linux/amd64", "brother-key", "python3", "-c", IN_BOX],
                       input=json.dumps(jobs).encode(), capture_output=True)
    if p.returncode:
        sys.exit(p.stderr.decode()[-500:])
    raw = json.loads(p.stdout)
    result, counts, same = {}, {}, {}
    for key, hexblob in raw.items():
        model, size = key.split("|")
        blob = bytes.fromhex(hexblob)
        r, W, H = where(blob)
        result.setdefault(model, {})[size] = r
        # Also learned from the same pages: how many identical rows Brother
        # packs under one repeat byte (ink tanks 2, MFC-J/DCP-J inkjets 256).
        same[model] = max(same.get(model, 0), langs.decode_pwg(blob)[0][0]["max_repeat"])
        counts[(size, r)] = counts.get((size, r), 0) + 1
    json.dump(result, open(os.path.join(HERE, "rotation.json"), "w"), indent=1)
    json.dump(same, open(os.path.join(HERE, "same_lines.json"), "w"), indent=1)
    print("rows per repeat byte:", {n: sum(1 for v in same.values() if v == n) for n in sorted(set(same.values()))})
    turned = sorted({(s, r) for (s, r) in counts if r != "0"})
    print("sizes Brother does not send as is:", turned)
    for (s, r), n in sorted(counts.items()):
        if r != "0":
            print(f"   {s}: {r} on {n} models")
