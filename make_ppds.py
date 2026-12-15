#!/usr/bin/env python3
"""Build one PPD (the settings file macOS reads) per Brother ink-tank model,
from the answer keys in keys.json and the paper sizes in geometry.json.

Each PPD carries, as "br..." attributes, exactly what Brother's own filter was
seen to send for every choice. The filter (rastertobrpwg) just applies them.

Usage: make_ppds.py            -> writes ppd/*.ppd and prints a summary
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
KEYS = json.load(open(os.path.join(HERE, "keys.json")))
GEO = json.load(open(os.path.join(HERE, "geometry.json")))
OUT = os.path.join(HERE, "ppd")
ROT_PATH = os.path.join(HERE, "rotation.json")
ROTATION = json.load(open(ROT_PATH)) if os.path.exists(ROT_PATH) else {}
# Identical rows per repeat byte, measured by find_rotation.py. The filter's
# default is 2 (the ink tanks), so only other values are written.
SAME_PATH = os.path.join(HERE, "same_lines.json")
SAME_LINES = json.load(open(SAME_PATH)) if os.path.exists(SAME_PATH) else {}
# Paper sizes Brother's own filter mangles (it sends an A3-sized sheet labelled
# A4 and moves the picture), found 28 Nov. Left out rather than copied.
BROKEN_IN_BROTHER = {"184x260mm", "197x273mm"}

# Some models accept paper sizes that Brother's own settings file for that model
# does not list (mostly Japanese sizes). Take their label and printable area
# from any other model that does list them.
ALL_LABELS, ALL_IMAGEABLE = {}, {}
# Ink-tank models are asked first: the inkjets (MFC-J/DCP-J, added 28 Nov) name
# some envelopes differently ("Envelope MAX" for Chou 3).
for _m in sorted(GEO, key=lambda m: (bool(re.match(r"(dcp|mfc|hl)j", m)), m)):
    _g = GEO[_m]
    for _k, _v in _g.get("size_label", {}).items():
        ALL_LABELS.setdefault(_k, _v)
    for _k, _v in _g.get("imageable", {}).items():
        ALL_IMAGEABLE.setdefault(_k, _v)


def size_label(geo, v):
    return geo["size_label"].get(v) or ALL_LABELS.get(v) or v


def size_imageable(geo, v, pw, ph):
    known = geo["imageable"].get(v) or ALL_IMAGEABLE.get(v)
    if known:
        # Brother's own files round the printable area to whole points, which can
        # make it larger than the sheet (borderless A4: 842 > 841.68). Clamp it,
        # or macOS renders a page one dot taller than the printer's sheet.
        x0, y0, x1, y1 = (float(t) for t in known.split())
        return f"{x0:g} {y0:g} {min(x1, pw):g} {min(y1, ph):g}"
    if v.endswith("_B"):                       # borderless
        return f"0 0 {pw:g} {ph:g}"
    return f"9 9 {pw - 9:g} {ph - 9:g}"         # the 9-point margin Brother uses elsewhere

# Brother's option name -> the option name used in our PPD
OPTION_MAP = {"PageSize": "PageSize", "MediaType": "MediaType", "BRResolution": "cupsPrintQuality",
              "BRMonoColor": "ColorModel", "BRDuplex": "Duplex", "InputSlot": "InputSlot"}
CHOICE_MAP = {("BRMonoColor", "FullColor"): "RGB", ("BRMonoColor", "Mono"): "Gray"}
LABELS = {"Draft": "Draft", "Normal": "Normal", "Fine": "Fine", "RGB": "Colour", "Gray": "Black and White",
          "None": "Off", "DuplexNoTumble": "Long-Edge Binding", "DuplexTumble": "Short-Edge Binding",
          "AutoSelect": "Auto Select", "Tray1": "Tray 1", "MPTray": "Multi-Purpose Tray"}
LOG_KEY = "@PJL JOBSETTINGLOG DRIVER="


def pjl_lines(run):
    lines = [l for l in run["pjl"].split("\n") if l]
    assert lines[0] == "\x1b%-12345X@PJL ", repr(lines[0])
    assert lines[-1] == "@PJL ENTER LANGUAGE=PWGRASTER", lines[-1]
    return lines[1:-1]


def key_of(line):
    if line.startswith(LOG_KEY):
        return "LOG"
    m = re.match(r"@PJL SET ([A-Z]+)=(.*)$", line)
    assert m, line
    return m.group(1)


def value_of(line):
    return line[len(LOG_KEY):] if line.startswith(LOG_KEY) else line.split("=", 1)[1]


def diff_spec(base, run_lines):
    """What changes against the default header, as 'KEY=VALUE;LOG@offset=chars'."""
    b = {key_of(l): value_of(l) for l in base}
    r = {key_of(l): value_of(l) for l in run_lines}
    bk, rk = [key_of(l) for l in base], [key_of(l) for l in run_lines]
    parts = []
    if bk != rk:
        # Brother moves one line for borderless paper. Record it as MOVE=line>after-line.
        assert sorted(bk) == sorted(rk), "header lines added or removed"
        for key in bk:
            rest = [x for x in bk if x != key]
            pos = rk.index(key)
            if rest[:pos] + [key] + rest[pos:] == rk:
                parts.append(f"MOVE={key}>{rk[pos - 1]}")
                break
        else:
            raise AssertionError("header lines reordered in a way not understood")
    for k, v in r.items():
        if b[k] == v:
            continue
        if k == "LOG":
            assert len(v) == len(b[k])
            i = 0
            while i < len(v):
                if v[i] != b[k][i]:
                    j = i
                    while j < len(v) and v[j] != b[k][j]:
                        j += 1
                    parts.append(f"LOG@{i}={v[i:j]}")
                    i = j
                else:
                    i += 1
        else:
            parts.append(f"{k}={v}")
    return ";".join(parts)


def pretty_name(model):
    m = re.match(r"(dcp|mfc|hl)([tj]\d+)(\w*)", model)
    return f"{m.group(1).upper()}-{m.group(2).upper()}{m.group(3).upper()}"


def build(model, entry, geo):
    runs = entry["runs"]
    base = pjl_lines(runs["default"])
    name = pretty_name(model)
    sizes = entry["paper"]
    out = []
    w = out.append
    w('*PPD-Adobe: "4.3"')
    w('*FormatVersion: "4.3"')
    w('*FileVersion: "0.2"')
    w("*LanguageVersion: English")
    w("*LanguageEncoding: ISOLatin1")
    w(f'*PCFileName: "BR{model[-7:].upper()}.PPD"'[:40].rstrip('"') + '"')
    w('*Manufacturer: "Brother"')
    w(f'*Product: "({name})"')
    w(f'*ModelName: "Brother {name}"')
    w(f'*ShortNickName: "Brother {name} open"')
    w(f'*NickName: "Brother {name}, open driver 0.2 (Driver for Anything)"')
    w('*PSVersion: "(3010.000) 0"')
    w('*LanguageLevel: "3"')
    w("*ColorDevice: True")
    w("*DefaultColorSpace: RGB")
    w("*FileSystem: False")
    w('*Throughput: "1"')
    w("*LandscapeOrientation: Plus90")
    w("*TTRasterizer: Type42")
    w(f'*1284DeviceID: "MFG:Brother;MDL:{name};"')
    if SAME_LINES.get(model, 2) != 2:
        w(f'*brSameLines: "{SAME_LINES[model]}"')
    w("*cupsVersion: 2.2")
    w("*cupsModelNumber: 0")
    w("*cupsManualCopies: True")
    w('*cupsFilter: "application/vnd.cups-raster 0 rastertobrpwg"')
    w("")
    for i, line in enumerate(base, 1):
        w(f'*brLine{i:02d}: "{line}"')
    w("")

    def option(br_opt, title, default, order):
        ppd_opt = OPTION_MAP[br_opt]
        values = entry["options"].get(br_opt, [])
        if br_opt == "PageSize":
            values = list(dict.fromkeys(v for v in values if v in sizes and v not in BROKEN_IN_BROTHER))
        choices = []
        for v in values:
            run = runs.get(f"{br_opt}={v}")
            if not run or run.get("format") != "pjl+pwg":
                continue
            choices.append((CHOICE_MAP.get((br_opt, v), v), v, diff_spec(base, pjl_lines(run))))
        if len(choices) < 2 and br_opt != "PageSize":
            return
        default = CHOICE_MAP.get((br_opt, default), default)
        w(f"*OpenUI *{ppd_opt}/{title}: PickOne")
        w(f"*OrderDependency: {order} AnySetup *{ppd_opt}")
        w(f"*Default{ppd_opt}: {default}")
        for ch, v, spec in choices:
            if br_opt == "PageSize":
                pw, ph = sizes[v][0] * 72 / 300, sizes[v][1] * 72 / 300
                label = size_label(geo, v)
                w(f'*PageSize {ch}/{label}: "<</PageSize[{pw:g} {ph:g}]/ImagingBBox null>>setpagedevice"')
            elif br_opt == "BRMonoColor":
                cs = 1 if ch == "RGB" else 0
                w(f'*ColorModel {ch}/{LABELS[ch]}: "<</cupsColorSpace {cs}/cupsColorOrder 0/cupsCompression 0/cupsBitsPerColor 8>>setpagedevice"')
            else:
                label = (geo["media_label"].get(v) if br_opt == "MediaType" else None) or LABELS.get(v, v)
                w(f'*{ppd_opt} {ch}/{label}: ""')
        w(f"*CloseUI: *{ppd_opt}")
        if br_opt == "PageSize":
            w("*OpenUI *PageRegion: PickOne")
            w("*OrderDependency: 10 AnySetup *PageRegion")
            w(f"*DefaultPageRegion: {default}")
            for ch, v, spec in choices:
                pw, ph = sizes[v][0] * 72 / 300, sizes[v][1] * 72 / 300
                w(f'*PageRegion {ch}/{size_label(geo, v)}: "<</PageSize[{pw:g} {ph:g}]/ImagingBBox null>>setpagedevice"')
            w("*CloseUI: *PageRegion")
            w(f"*DefaultImageableArea: {default}")
            for ch, v, spec in choices:
                pw, ph = sizes[v][0] * 72 / 300, sizes[v][1] * 72 / 300
                w(f'*ImageableArea {ch}/{size_label(geo, v)}: "{size_imageable(geo, v, pw, ph)}"')
            w(f"*DefaultPaperDimension: {default}")
            for ch, v, spec in choices:
                pw, ph = sizes[v][0] * 72 / 300, sizes[v][1] * 72 / 300
                w(f'*PaperDimension {ch}/{size_label(geo, v)}: "{pw:g} {ph:g}"')
        for ch, v, spec in choices:
            if spec:
                w(f'*brSet{ppd_opt} {ch}: "{spec}"')
        if br_opt == "PageSize":
            # the page size in points exactly as Brother's filter states it (it is
            # not always simple rounding: JIS B5 and Mexican Legal differ)
            for ch, v, spec in choices:
                pts = runs[f"PageSize={v}"]["pwg"]["page_pts"]
                w(f'*brPts {ch}: "{pts[0]} {pts[1]}"')
            # the sheet in dots exactly as Brother's filter sends it
            for ch, v, spec in choices:
                dots = runs[f"PageSize={v}"]["pwg"]["size"]
                w(f'*brDots {ch}: "{dots[0]} {dots[1]}"')
            # sizes Brother turns upside down (see find_rotation.py)
            for ch, v, spec in choices:
                turn = ROTATION.get(model, {}).get(v, "0")
                if turn.startswith("block at rows 200-") and turn.endswith("cols 0-99"):
                    # EnvYou4: the picture stays in place, but Brother's sheet is 100
                    # rows taller than its own paper table and it fills the extra
                    # rows with ink. We keep the picture and fill them with white.
                    turn = "0"
                if turn == "180":
                    w(f'*brTurn {ch}: "180"')
                elif turn != "0":
                    raise AssertionError(f"{model} {v}: Brother does something not handled: {turn}")
        w("")

    defaults = entry["defaults"]
    option("PageSize", "Media Size", defaults.get("PageSize", "Letter"), 10)
    option("MediaType", "Media Type", defaults.get("MediaType", "Plain"), 20)
    option("BRResolution", "Print Quality", defaults.get("BRResolution", "Normal"), 20)
    option("BRMonoColor", "Colour", "FullColor", 10)
    option("BRDuplex", "Two-Sided", defaults.get("BRDuplex", "None"), 20)
    option("InputSlot", "Paper Source", defaults.get("InputSlot", "AutoSelect"), 20)
    w("*OpenUI *Resolution/Resolution: PickOne")
    w("*OrderDependency: 10 AnySetup *Resolution")
    w("*DefaultResolution: 300dpi")
    w('*Resolution 300dpi/300 dpi: "<</HWResolution[300 300]/cupsBitsPerColor 8>>setpagedevice"')
    w("*CloseUI: *Resolution")
    w("")
    w("*DefaultFont: Courier")
    w('*Font Courier: Standard "(1.05)" Standard ROM')
    w(f"*% Built from Brother's own output for this model. End of file.")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    made, skipped = [], []
    for model, entry in sorted(KEYS.items()):
        if entry.get("generation") == "old" or "runs" not in entry:
            skipped.append(model)
            continue
        try:
            text = build(model, entry, GEO[model])
        except AssertionError as e:
            skipped.append(f"{model} ({e})")
            continue
        open(os.path.join(OUT, f"brother-{model}.ppd"), "w", encoding="latin1").write(text)
        made.append(model)
    print(f"wrote {len(made)} PPD files into {OUT}")
    if skipped:
        print("skipped:", ", ".join(skipped))
