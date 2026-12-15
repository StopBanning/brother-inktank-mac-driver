#!/bin/bash
# Proves the Mac filter (rastertobrpwg) against Brother's own Linux filter,
# byte for byte, for the DCP-T536DW:
#   - the ten pages of the first test
#   - a page of text rendered by macOS's own print pipeline
#   - a two-page job
#   - two black-and-white jobs (a grey page and a colour page)
# Needs: colima running, the docker image "brother-key" (made by fetch_keys.sh),
# the Xcode command line tools.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
S="$(mktemp -d "${TMPDIR:-/tmp}"/driver-anything-test.XXXX)"; trap 'rm -rf "$S"' EXIT
cd "$HERE"
cc -O2 -Wall -Wextra -Wno-deprecated-declarations -o rastertobrpwg rastertobrpwg.c -lcups -lcupsimage

brother() {   # brother <page-file> [SETTING=value ...]  -> Brother's output on stdout
  local page="$1"; shift
  docker run --rm -i --platform linux/amd64 -e KV="$*" brother-key bash -c '
    F=/opt/brother/Printers/dcpt536dw; cp $F/inf/brdcpt536dwrc /tmp/rc
    for kv in $KV; do k=${kv%%=*}; sed -i "s/^$k=.*/$kv/" /tmp/rc; done
    $F/lpd/x86_64/brdcpt536dwfilter -pi $F/inf/paperinfij2 -rc /tmp/rc 2>/dev/null' < "$page"
}
ok=0; bad=0
same() { if cmp -s "$1" "$2"; then echo "  MATCH  $3 ($(wc -c < "$1" | tr -d ' ') bytes)"; ok=$((ok+1)); else echo "  DIFFER $3"; bad=$((bad+1)); fi; }

echo "1. ten test pages"
python3 -I "$HERE/../first-test/make_pages.py" "$S/pages"
for p in "$S"/pages/*.ppm; do
  brother "$p" > "$S/key.prn"; ./rastertobrpwg --ppm < "$p" > "$S/mine.prn"; same "$S/key.prn" "$S/mine.prn" "$(basename "$p" .ppm)"
done

echo "2. a text page through the macOS print pipeline"
ppdc -d "$S" test.drv >/dev/null 2>&1
printf 'Driver for Anything\n\nMac pipeline test page.\nThe quick brown fox jumps over the lazy dog.\n0123456789\n' > "$S/t.txt"
cupsfilter -p "$S/brtest.ppd" -m application/vnd.cups-raster "$S/t.txt" > "$S/t.ras" 2>/dev/null
./rastertobrpwg --dump-ppm < "$S/t.ras" > "$S/t.ppm" 2>/dev/null
PPD="$S/brtest.ppd" ./rastertobrpwg 1 user title 1 "" "$S/t.ras" > "$S/mine.prn" 2>/dev/null
brother "$S/t.ppm" > "$S/key.prn"; same "$S/key.prn" "$S/mine.prn" "macOS text page"

echo "3. two-page job and black-and-white jobs"
python3 -I - "$S" <<'EOF'
import sys
S = sys.argv[1]; W, H = 2550, 3300
def page(kind):
    rows = []
    for y in range(H):
        if kind == "grey":
            if 300 <= y < 500: rows.append(b"".join(bytes([v, v, v]) for v in ((x * 255) // W for x in range(W))))
            elif 700 <= y < 720: rows.append(b"\x00\x00\x00" * W)
            else: rows.append(b"\xff\xff\xff" * W)
        elif kind == "p2":
            rows.append((b"\x00\x80\xff" * W) if 1000 <= y < 1100 else b"\xff\xff\xff" * W)
        else:
            rows.append(b"".join(bytes([(x * 255) // W, (y * 7) % 256, (x + y) % 256]) for x in range(W))
                        if 300 <= y < 360 else b"\xff\xff\xff" * W)
    return b"".join(rows)
head = b"P6\n%d %d\n255\n" % (W, H)
grey, p2, colour = page("grey"), page("p2"), page("colour")
open(S + "/two.ppm", "wb").write(head + grey + head + p2)
open(S + "/grey.ppm", "wb").write(head + grey)
open(S + "/colour.ppm", "wb").write(head + colour)
# Brother's own colour-to-grey rule, found from its output: int(0.11*B + 0.59*G + 0.3*R)
for name, px in (("grey", grey), ("colour", colour)):
    g = bytes(int(0.11 * px[i + 2] + 0.59 * px[i + 1] + 0.3 * px[i]) for i in range(0, len(px), 3))
    open(f"{S}/{name}.pgm", "wb").write(b"P5\n%d %d\n255\n" % (W, H) + g)
EOF
brother "$S/two.ppm" > "$S/key.prn"; ./rastertobrpwg --ppm < "$S/two.ppm" > "$S/mine.prn"; same "$S/key.prn" "$S/mine.prn" "two-page job"
for n in grey colour; do
  brother "$S/$n.ppm" BRMonoColor=Mono > "$S/key.prn"
  ./rastertobrpwg --ppm --ppd ppd/brother-dcpt536dw.ppd --opts "ColorModel=Gray" < "$S/$n.pgm" > "$S/mine.prn"
  same "$S/key.prn" "$S/mine.prn" "black-and-white, $n page"
done

echo "4. an A4 page through the macOS print pipeline, with the real settings file"
for mode in RGB Gray; do
  cupsfilter -p ppd/brother-dcpt536dw.ppd -m application/vnd.cups-raster -o PageSize=A4 -o ColorModel=$mode "$S/t.txt" > "$S/a4.ras" 2>/dev/null
  ./rastertobrpwg --dump-ppm ppd/brother-dcpt536dw.ppd "PageSize=A4 ColorModel=$mode" < "$S/a4.ras" > "$S/a4.pnm" 2> "$S/a4.info"
  PPD="$HERE/ppd/brother-dcpt536dw.ppd" ./rastertobrpwg 1 user title 1 "PageSize=A4 ColorModel=$mode" "$S/a4.ras" > "$S/mine.prn" 2>/dev/null
  if [ $mode = RGB ]; then brother "$S/a4.pnm" PageSize=A4 > "$S/key.prn"
  else   # Brother's filter only reads colour pages: give it the same greys as R=G=B
    python3 -I -c "
import sys
d=open(sys.argv[1],'rb').read(); e=d.index(b'255\\n')+4; hd=d[:e].replace(b'P5',b'P6'); px=d[e:]
out=bytearray(len(px)*3); out[0::3]=px; out[1::3]=px; out[2::3]=px
open(sys.argv[2],'wb').write(hd+bytes(out))" "$S/a4.pnm" "$S/a4rgb.ppm"
    brother "$S/a4rgb.ppm" PageSize=A4 BRMonoColor=Mono > "$S/key.prn"
  fi
  echo "     macOS made: $(cat "$S/a4.info")"
  same "$S/key.prn" "$S/mine.prn" "macOS A4 page, $mode"
done
echo "5. the whole macOS print chain: macOS's own cupsfilter calls our filter from the settings file"
sed "s|^\*cupsFilter: .*|*cupsFilter: \"application/vnd.cups-raster 0 $HERE/rastertobrpwg\"|" ppd/brother-dcpt536dw.ppd > "$S/e2e.ppd"
for o in "PageSize=A4 ColorModel=Gray cupsPrintQuality=Fine" "PageSize=Letter ColorModel=RGB MediaType=Glossy" "PageSize=BrA4_B ColorModel=RGB"; do
  args=(); for kv in $o; do args+=(-o "$kv"); done
  cupsfilter -e -p "$S/e2e.ppd" -m printer/test "${args[@]}" "$S/t.txt" > "$S/mine.prn" 2>/dev/null
  cupsfilter -p "$S/e2e.ppd" -m application/vnd.cups-raster "${args[@]}" "$S/t.txt" > "$S/e2e.ras" 2>/dev/null
  ./rastertobrpwg --dump-ppm "$S/e2e.ppd" "$o" < "$S/e2e.ras" > "$S/e2e.pnm" 2>/dev/null
  python3 -I -c "
import sys
d=open(sys.argv[1],'rb').read(); e=d.index(b'255\\n')+4; hd=d[:e]; px=d[e:]
if hd.startswith(b'P5'):
    o=bytearray(len(px)*3); o[0::3]=px; o[1::3]=px; o[2::3]=px; hd=hd.replace(b'P5',b'P6'); px=bytes(o)
open(sys.argv[2],'wb').write(hd+px)" "$S/e2e.pnm" "$S/e2e.ppm"
  kv=""; for x in $o; do case $x in
    PageSize=*) kv="$kv PageSize=${x#PageSize=}";; ColorModel=Gray) kv="$kv BRMonoColor=Mono";;
    cupsPrintQuality=*) kv="$kv BRResolution=${x#cupsPrintQuality=}";; MediaType=*) kv="$kv MediaType=${x#MediaType=}";; esac; done
  brother "$S/e2e.ppm" $kv > "$S/key.prn"
  same "$S/key.prn" "$S/mine.prn" "cupsfilter chain: $o"
done
echo "RESULT: $ok match, $bad differ"
[ "$bad" -eq 0 ]
