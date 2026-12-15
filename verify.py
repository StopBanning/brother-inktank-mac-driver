#!/usr/bin/env python3
"""Check the Mac filter's job header against Brother's own, for every model.

Part 1: every single setting of every model, against keys.json
        (what Brother's filter was recorded sending).
Part 2: combined settings never seen before. Random combinations are sent to
        Brother's filter in the Linux box right now and compared with ours.
        This tests the assumption that settings combine independently.

Usage: verify.py [combos-per-model]      (default 8; 0 = part 1 only, no Linux box needed)
Needs: ./rastertobrpwg built, ppd/ made, docker image "brother-key", colima up.
"""
import json
import os
import random
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KEYS = json.load(open(os.path.join(HERE, "keys.json")))
FILTER = os.path.join(HERE, "rastertobrpwg")
OPT = {"PageSize": "PageSize", "MediaType": "MediaType", "BRResolution": "cupsPrintQuality",
       "BRMonoColor": "ColorModel", "BRDuplex": "Duplex", "InputSlot": "InputSlot"}
CHOICE = {("BRMonoColor", "FullColor"): "RGB", ("BRMonoColor", "Mono"): "Gray"}


def ours(model, settings):
    opts = " ".join(f"{OPT[k]}={CHOICE.get((k, v), v)}" for k, v in settings.items())
    ppd = os.path.join(HERE, "ppd", f"brother-{model}.ppd")
    return subprocess.run([FILTER, "--header", ppd, opts], capture_output=True).stdout.decode("latin1")


def ours_pwg(model, settings, w, h, bpp):
    import struct
    opts = " ".join(f"{OPT[k]}={CHOICE.get((k, v), v)}" for k, v in settings.items())
    ppd = os.path.join(HERE, "ppd", f"brother-{model}.ppd")
    hd = subprocess.run([FILTER, "--pwg", ppd, opts, str(w), str(h), str(bpp)], capture_output=True).stdout
    u = lambda o: struct.unpack_from(">I", hd, o)[0]
    return {"media_type": hd[128:192].split(b"\0")[0].decode("latin1"), "res": [u(276), u(280)],
            "page_pts": [u(352), u(356)], "size": [u(372), u(376)], "bits_per_color": u(384),
            "bits_per_pixel": u(388), "bytes_per_line": u(392), "color_order": u(396),
            "color_space": u(400), "num_colors": u(420), "duplex": u(272), "tumble": u(368)}


def part1():
    ok = bad = 0
    fails = []
    for model, e in sorted(KEYS.items()):
        if e.get("generation") == "old":
            continue
        for name, run in e["runs"].items():
            if run.get("format") != "pjl+pwg" or name == "default+marked":
                continue
            settings = {}
            if name in ("PageSize=184x260mm", "PageSize=197x273mm"):
                continue          # left out of our settings files: Brother's own driver mangles them
            if "=" in name:
                k, v = name.split("=", 1)
                if k not in OPT:
                    # a setting that changes nothing in the header (checked below all the same)
                    settings = {}
                else:
                    settings = {k: v}
            pw = run["pwg"]
            same_pic = ours_pwg(model, settings, pw["size"][0], pw["size"][1], pw["bits_per_pixel"] // 8) == pw
            if ours(model, settings) == run["pjl"] and same_pic:
                ok += 1
            else:
                bad += 1
                fails.append(f"{model} {name}" + ("" if same_pic else " (picture header)"))
    print(f"Part 1, single settings: {ok} job headers and picture headers identical to Brother's, {bad} different")
    for f in fails[:12]:
        print("   differs:", f)
    return bad


IN_BOX = r'''
import json, os, re, subprocess, sys
jobs = json.load(sys.stdin); out = []
R = "/opt/brother/Printers"
for model, combos in jobs.items():
    d = f"{R}/{model}"; rc0 = open(f"{d}/inf/br{model}rc", errors="replace").read()
    sizes = {}
    for line in open(f"{d}/inf/paperinfij2", errors="replace"):
        p = line.split()
        if len(p) >= 3 and p[0].endswith(":") and p[1].isdigit(): sizes[p[0][:-1]] = (int(p[1]), int(p[2]))
    binary = next(b for b in (f"{d}/lpd/x86_64/br{model}filter", f"{d}/lpd/i686/br{model}filter") if os.path.exists(b))
    for combo in combos:
        rc = rc0
        for k, v in combo.items():
            rc = re.sub(rf"^{k}=.*$", f"{k}={v}", rc, flags=re.M) if re.search(rf"^{k}=", rc, re.M) else rc + f"{k}={v}\n"
        open("/tmp/rc", "w").write(rc)
        size = combo.get("PageSize") or re.search(r"^PageSize=(.*)$", rc0, re.M).group(1).strip()
        w, h = sizes[size]
        page = b"P6\n%d %d\n255\n" % (w, h) + b"\xff" * (w * h * 3)
        p = subprocess.run([binary, "-pi", f"{d}/inf/paperinfij2", "-rc", "/tmp/rc"], input=page, capture_output=True)
        k = p.stdout.find(b"RaS2")
        out.append([model, combo, p.stdout[:k].decode("latin1") if k >= 0 else None])
json.dump(out, sys.stdout)
'''


def part2(per_model):
    random.seed(20261128)
    jobs = {}
    for model, e in sorted(KEYS.items()):
        if e.get("generation") == "old":
            continue
        combos = []
        for _ in range(per_model):
            combo = {}
            for k in OPT:
                values = [v for v in e["options"].get(k, [])
                          if e["runs"].get(f"{k}={v}", {}).get("format") == "pjl+pwg"]
                if k == "PageSize":
                    values = [v for v in values if v in e["paper"] and v not in ("184x260mm", "197x273mm")]
                if len(values) > 1:
                    combo[k] = random.choice(values)
            combos.append(combo)
        jobs[model] = combos
    p = subprocess.run(["docker", "run", "--rm", "-i", "--platform", "linux/amd64", "brother-key",
                        "python3", "-c", IN_BOX], input=json.dumps(jobs).encode(), capture_output=True)
    if p.returncode:
        print("Linux box failed:", p.stderr.decode()[-400:])
        return 1
    ok = bad = 0
    fails = []
    for model, combo, theirs in json.loads(p.stdout):
        if theirs is not None and ours(model, combo) == theirs:
            ok += 1
        else:
            bad += 1
            fails.append((model, combo))
    print(f"Part 2, combined settings never seen before: {ok} identical, {bad} different")
    for model, combo in fails[:10]:
        print("   differs:", model, combo)
    return bad


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    bad = part1()
    if n > 0:  # part 2 needs Brother's driver in the Linux box; 0 skips it
        bad += part2(n)
    print("RESULT:", "all identical" if bad == 0 else f"{bad} differences")
    sys.exit(0 if bad == 0 else 1)
