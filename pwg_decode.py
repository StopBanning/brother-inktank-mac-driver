#!/usr/bin/env python3
"""Turn a Brother ink-tank print job (PJL + PWG Raster) back into page images.

This is the fake printer's "eyes": it does what the printer's own firmware does
with the job (find the pages, undo the compression) and writes each page as a
PNG, plus its raw pixels as PPM/PGM for exact comparison.

Usage: pwg_decode.py job.prn out-prefix
Writes out-prefix-1.png, out-prefix-1.pnm, ... and prints one line per page.
Written from the PWG Raster format (PWG 5102.4) and our own encoder; it reads
no Brother code.
"""
import struct
import sys
import zlib

HEADER = 1796


def be32(b, off):
    return struct.unpack(">I", b[off:off + 4])[0]


def decode_page(data, pos, w, h, bpp):
    """Decode h rows of w pixels starting at data[pos]. Returns (pixels, new pos)."""
    stride = w * bpp
    white = b"\xff" * bpp
    out = bytearray()
    y = 0
    while y < h:
        repeat = data[pos] + 1
        pos += 1
        row = bytearray()
        while len(row) < stride:
            c = data[pos]
            pos += 1
            if c == 128:                          # rest of the row is white
                row += white * ((stride - len(row)) // bpp)
            elif c < 128:                         # one pixel, repeated c+1 times
                row += data[pos:pos + bpp] * (c + 1)
                pos += bpp
            else:                                 # 257-c different pixels follow
                n = 257 - c
                row += data[pos:pos + n * bpp]
                pos += n * bpp
        if len(row) != stride:
            raise ValueError(f"row {y}: {len(row)} bytes, expected {stride}")
        for _ in range(min(repeat, h - y)):
            out += row
        y += repeat
    return bytes(out), pos


def write_png(path, w, h, bpp, pixels):
    colour_type = 2 if bpp == 3 else 0
    raw = b"".join(b"\x00" + pixels[y * w * bpp:(y + 1) * w * bpp] for y in range(h))

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, colour_type, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(raw, 6)))
        f.write(chunk(b"IEND", b""))


def main():
    job, prefix = sys.argv[1], sys.argv[2]
    data = open(job, "rb").read()
    start = data.find(b"RaS2")
    if start < 0:
        sys.exit("no PWG Raster data (no RaS2) in the job")
    pos = start + 4
    page = 0
    while data[pos:pos + 9] == b"PwgRaster":
        hd = data[pos:pos + HEADER]
        w, h, bits = be32(hd, 372), be32(hd, 376), be32(hd, 388)
        dpi = be32(hd, 276)
        bpp = bits // 8
        pixels, pos = decode_page(data, pos + HEADER, w, h, bpp)
        page += 1
        write_png(f"{prefix}-{page}.png", w, h, bpp, pixels)
        magic = b"P6" if bpp == 3 else b"P5"
        with open(f"{prefix}-{page}.pnm", "wb") as f:
            f.write(magic + b"\n%d %d\n255\n" % (w, h) + pixels)
        samples = range(0, len(pixels), bpp * 97)      # every 97th pixel is plenty for a rough figure
        inked = sum(1 for i in samples if pixels[i:i + bpp] != b"\xff" * bpp)
        print(f"page {page}: {w} x {h} pixels, {dpi} dpi, {'colour' if bpp == 3 else 'grey'}, "
              f"{w / dpi * 25.4:.1f} x {h / dpi * 25.4:.1f} mm, about {100 * inked // max(1, len(samples))}% of it inked")
    tail = data[pos:]
    print(f"end of job: {len(tail)} bytes after the last page ({tail[:12]!r})")
    if page == 0:
        sys.exit("no pages found")


if __name__ == "__main__":
    main()
