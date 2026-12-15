#!/usr/bin/env python3
"""Runs INSIDE the Linux box. For every Brother ink-tank model unpacked under
/opt/brother/Printers, run Brother's own filter (as a black box) once per
setting and record what it outputs: the job header text, the picture header
fields and a hash of the picture data. Writes /out/keys.json.

Nothing in Brother's programs is opened; they are only run.
"""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys

ROOT = "/opt/brother/Printers"
OUT = "/out"


def read_func(path):
    """Brother's 'func' file lists each option and its allowed values."""
    opts, defaults, section = {}, {}, None
    for line in open(path, errors="replace"):
        line = line.strip()
        if line.startswith("["):
            section = line.strip("[]")
            continue
        m = re.match(r"(\w+)=\{(.*)\}", line)
        if not m:
            continue
        name, body = m.group(1), m.group(2)
        if section == "default":
            defaults[name] = body
        elif section == "SelectionItem":
            if body.startswith('"'):
                continue                      # a numeric range, not a list
            opts[name] = [v for v in body.split(",") if v]
    return opts, defaults


def read_paper(path):
    sizes = {}
    for line in open(path, errors="replace"):
        parts = line.split()
        if len(parts) >= 3 and parts[0].endswith(":") and parts[1].isdigit():
            sizes[parts[0][:-1]] = (int(parts[1]), int(parts[2]))
    return sizes


def white_page(w, h):
    return b"P6\n%d %d\n255\n" % (w, h) + b"\xff" * (w * h * 3)


def marked_page(w, h):
    """White page with a black bar and a colour bar, to compare picture data."""
    rows = []
    for y in range(h):
        if 100 <= y < 140:
            rows.append(b"\x00\x00\x00" * w)
        elif 200 <= y < 240:
            rows.append((b"\xff\x00\x00" * (w // 3) + b"\x00\xff\x00" * (w // 3)
                         + b"\x00\x00\xff" * (w - 2 * (w // 3))))
        else:
            rows.append(b"\xff\xff\xff" * w)
    return b"P6\n%d %d\n255\n" % (w, h) + b"".join(rows)


def run(model_dir, model, rc_text, page):
    rc = "/tmp/rc"
    open(rc, "w").write(rc_text)
    for arch in ("x86_64", "i686"):
        binary = f"{model_dir}/lpd/{arch}/br{model}filter"
        if os.path.exists(binary):
            break
    else:
        cands = [os.path.join(dp, f) for dp, _, fs in os.walk(model_dir) for f in fs
                 if f.endswith("filter") and f.startswith("br")]
        if not cands:
            return None, "no filter binary"
        binary = cands[0]
    paperinf = f"{model_dir}/inf/paperinfij2"
    cmd = [binary, "-rc", rc]
    if os.path.exists(paperinf):
        cmd = [binary, "-pi", paperinf, "-rc", rc]
    try:
        p = subprocess.run(cmd, input=page, capture_output=True, timeout=120)
    except Exception as e:                     # noqa
        return None, "error: %s" % e
    return p.stdout, (p.stderr[-200:].decode("latin1") if p.returncode else "")


def describe(blob):
    if not blob:
        return {"bytes": 0}
    k = blob.find(b"RaS2")
    d = {"bytes": len(blob)}
    if k < 0:
        d["format"] = "not-pwg"
        d["head"] = blob[:160].decode("latin1")
        d["sha"] = hashlib.sha256(blob).hexdigest()[:16]
        return d
    d["pjl"] = blob[:k].decode("latin1")
    h = blob[k + 4:k + 4 + 1796]
    if len(h) < 1796:                      # header only: the filter gave up on this setting
        d["format"] = "pjl-only"
        d["rest_hex"] = blob[k:].hex()
        return d
    d["format"] = "pjl+pwg"
    u = lambda o: struct.unpack_from(">I", h, o)[0]
    d["pwg"] = {"media_type": h[128:192].split(b"\0")[0].decode("latin1"),
                "res": [u(276), u(280)], "page_pts": [u(352), u(356)],
                "size": [u(372), u(376)], "bits_per_color": u(384), "bits_per_pixel": u(388),
                "bytes_per_line": u(392), "color_order": u(396), "color_space": u(400),
                "num_colors": u(420), "duplex": u(272), "tumble": u(368)}
    nz = [i for i in range(0, 1796, 4) if h[i:i + 4] != b"\0\0\0\0"]
    d["pwg_nonzero_offsets"] = nz
    d["pwg_header_hex"] = h.hex()
    body = blob[k + 4 + 1796:]
    end = body.rfind(b"\x1b%-12345X")
    d["tail"] = body[end:].decode("latin1") if end >= 0 else ""
    d["body_sha"] = hashlib.sha256(body[:end] if end >= 0 else body).hexdigest()[:16]
    return d


def main():
    os.makedirs(OUT, exist_ok=True)
    result = {}
    models = sorted(os.listdir(ROOT))
    only = sys.argv[1:] or models
    for model in models:
        if model not in only:
            continue
        mdir = f"{ROOT}/{model}"
        func, rcfile = f"{mdir}/inf/br{model}func", f"{mdir}/inf/br{model}rc"
        if not (os.path.exists(func) and os.path.exists(rcfile)):
            result[model] = {"error": "no func/rc file"}
            continue
        opts, defaults = read_func(func)
        sizes = read_paper(f"{mdir}/inf/paperinfij2") if os.path.exists(f"{mdir}/inf/paperinfij2") else {}
        rc_default = open(rcfile, errors="replace").read()

        def rc_with(**kv):
            text = rc_default
            for k, v in kv.items():
                if re.search(rf"^{k}=", text, re.M):
                    text = re.sub(rf"^{k}=.*$", f"{k}={v}", text, flags=re.M)
                else:
                    text += f"{k}={v}\n"
            return text

        m_size = re.search(r"^PageSize=(.*)$", rc_default, re.M)
        if not m_size:
            # Older generation (driver 1.0.x): different settings and a different
            # print language. Record one default run and move on.
            blob, err = run(mdir, model, rc_default, marked_page(2550, 3300))
            result[model] = {"generation": "old", "options": opts, "rc_default": rc_default,
                             "runs": {"default+marked": dict(describe(blob), err=err)}}
            print(model, "old generation:", result[model]["runs"]["default+marked"].get("format"), flush=True)
            json.dump(result, open(f"{OUT}/keys.json", "w"))
            continue
        base_size = m_size.group(1).strip()
        w, h = sizes.get(base_size, (2550, 3300))
        entry = {"options": opts, "defaults": defaults, "rc_default": rc_default,
                 "paper": sizes, "runs": {}}
        blob, err = run(mdir, model, rc_default, marked_page(w, h))
        entry["runs"]["default+marked"] = dict(describe(blob), err=err)
        blob, err = run(mdir, model, rc_default, white_page(w, h))
        entry["runs"]["default"] = dict(describe(blob), err=err)
        for opt, values in opts.items():
            for v in values:
                pw, ph = (sizes.get(v, (w, h)) if opt == "PageSize" else (w, h))
                blob, err = run(mdir, model, rc_with(**{opt: v}), white_page(pw, ph))
                d = describe(blob)
                d.pop("pwg_header_hex", None)
                entry["runs"][f"{opt}={v}"] = dict(d, err=err)
        result[model] = entry
        print(model, len(entry["runs"]), "runs", entry["runs"]["default"].get("format"), flush=True)
        json.dump(result, open(f"{OUT}/keys.json", "w"))
    json.dump(result, open(f"{OUT}/keys.json", "w"))


if __name__ == "__main__":
    main()
