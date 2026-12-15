#!/usr/bin/env python3
"""Runs INSIDE the Linux box. Reads each model's paper sizes, printable areas
and option labels from Brother's own settings file (PPD) and its ImagingArea
table, and prints them as JSON. The result is geometry.json.

    docker run --rm -i --platform linux/amd64 brother-key python3 - < geometry.py > geometry.json

(Until 28 Nov this was a one-off command; kept here so the build can be repeated.)
"""
import json
import os
import re

R = "/opt/brother/Printers"
out = {}
for m in sorted(os.listdir(R)):
    d = f"{R}/{m}"
    ppd = f"{d}/cupswrapper/brother_{m}_printer_en.ppd"
    if not os.path.exists(ppd):
        continue
    t = open(ppd, errors="replace").read()

    def table(key):
        return {a: (lab, val) for a, lab, val in
                re.findall(r'^\*%s (\S+?)/([^:]*):\s*"([^"]*)"' % key, t, re.M)}

    g = {"model_name": re.search(r'^\*ModelName:\s*"(.*)"', t, re.M).group(1),
         "device_id": (re.search(r'^\*1284DeviceID:\s*"(.*)"', t, re.M) or [None, ""])[1],
         "paper_dim": {k: v[1] for k, v in table("PaperDimension").items()},
         "imageable": {k: v[1] for k, v in table("ImageableArea").items()},
         "size_label": {k: v[0] for k, v in table("PageSize").items()},
         "media_label": {k: v[0] for k, v in table("BRMediaType").items()},
         "slot_label": {k: v[0] for k, v in table("BRInputSlot").items()},
         "duplex_label": {k: v[0] for k, v in table("Duplex").items()},
         "ppd_options": re.findall(r"^\*OpenUI \*(\w+)", t, re.M)}
    ia = {}
    p = f"{d}/inf/ImagingArea"
    if os.path.exists(p):
        for line in open(p, errors="replace"):
            f = line.split()
            if len(f) >= 5 and f[0].endswith(":"):
                ia[f[0][:-1]] = [float(x) for x in f[1:5]]
    g["imaging_area"] = ia
    out[m] = g
print(json.dumps(out))
