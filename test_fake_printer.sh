#!/bin/bash
# The fake-printer test: a print job travels the way it would to a real
# Brother printer on the network, and a fake printer on this Mac catches it.
#
#   document --> macOS's own print chain (cupsfilter: text/image -> PDF -> raster)
#            --> OUR filter (named in our settings file, exactly as installed)
#            --> Apple's own network back-end (/usr/libexec/cups/backend/socket,
#                the "HP JetDirect / port 9100" route Brother printers accept)
#            --> fake printer: a listener on 127.0.0.1 that saves what arrives
#
# Then three checks for every job:
#   1. delivery: the bytes the fake printer received == the bytes our filter wrote
#   2. answer key: received == Brother's own Linux driver for the same page
#   3. the printer's view: decode what arrived (pwg_decode.py) and compare the
#      pixels with the page macOS drew; PNGs are saved to look at
#
# Not covered: macOS's scheduler (cupsd) itself - Apple lets only the system run
# it, and it only queues jobs; the USB and IPP back-ends (root-only or need a
# device); the installer; a physical printer.
# Needs: colima running and the docker image brother-key, Xcode command line tools.
# Usage: bash test_fake_printer.sh [model]   (default dcpt420w, a no-AirPrint model)
# Deliberate breaks (each must FAIL): BREAK=1 changes one byte of our filter's
# output; BREAK=2 cuts the last 1000 bytes off the job on its way to the printer.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
M="${1:-dcpt420w}"
PPD_SRC="$HERE/ppd/brother-$M.ppd"
PORT=9101
S="$(mktemp -d "${TMPDIR:-/tmp}"/fake-printer.XXXX)"
OUT="$HERE/fake-printer-pages"
LISTENER=""
cleanup() { [ -n "$LISTENER" ] && kill "$LISTENER" 2>/dev/null; rm -rf "$S"; }
trap cleanup EXIT
[ -f "$PPD_SRC" ] || { echo "no settings file for $M"; exit 1; }
mkdir -p "$S"/{capture,received,key,pages} "$OUT"
cd "$HERE"

# Our filter, built fresh, behind a tap that keeps a copy of the raster macOS
# hands it (for Brother's answer key) and of what it writes (for check 1).
cc -O2 -Wall -Wextra -Wno-deprecated-declarations -o "$S/rastertobrpwg" rastertobrpwg.c -lcups -lcupsimage
cat > "$S/tap" <<EOF
#!/bin/bash
set -o pipefail
in="\${6:-/dev/stdin}"
if [ "${BREAK:-}" = 1 ]; then   # deliberate break: our filter's output gets one byte changed
  tee "$S/capture/now.ras" < "\$in" | "$S/rastertobrpwg" "\$1" "\$2" "\$3" "\$4" "\$5" \
    | python3 -I -c 'import sys; d=bytearray(sys.stdin.buffer.read()); d[len(d)//2]^=0x5a; sys.stdout.buffer.write(d)' | tee "$S/capture/now.out"
else
  tee "$S/capture/now.ras" < "\$in" | "$S/rastertobrpwg" "\$1" "\$2" "\$3" "\$4" "\$5" | tee "$S/capture/now.out"
fi
EOF
chmod +x "$S/tap"
sed "s|^\*cupsFilter: .*|*cupsFilter: \"application/vnd.cups-raster 0 $S/tap\"|" "$PPD_SRC" > "$S/fake.ppd"

# The fake printer: accept connections on port 9101, save each job as it arrives.
python3 -I - "$S/received" "$PORT" "${BREAK:-}" <<'EOF' &
import socket, sys
out, port, brk = sys.argv[1], int(sys.argv[2]), sys.argv[3]
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", port)); s.listen(4)
n = 0
while True:
    c, _ = s.accept(); n += 1; data = bytearray()
    while True:
        chunk = c.recv(65536)
        if not chunk: break
        data += chunk
    if brk == "2": data = data[:-1000]   # deliberate break: the job arrives cut short
    open(f"{out}/job{n}.prn", "wb").write(data); c.close()
EOF
LISTENER=$!
sleep 1

# Test documents: a page of text, and a colour chart picture.
cat > "$S/text.txt" <<'EOF'
Driver for Anything - fake printer test

This page went through macOS's own print chain, our open driver,
and Apple's own network printer back-end, and was caught by a
fake printer on this Mac.

The quick brown fox jumps over the lazy dog. 0123456789
EOF
python3 -I - "$S/chart.png" "$HERE" <<'EOF'
import sys; sys.path.insert(0, sys.argv[2])
from pwg_decode import write_png
W, H = 1200, 900; px = bytearray(b"\xff" * W * H * 3)
def put(x, y, rgb): i = (y * W + x) * 3; px[i:i + 3] = bytes(rgb)
bars = [(255,0,0),(0,255,0),(0,0,255),(0,255,255),(255,0,255),(255,255,0),(0,0,0)]
for y in range(60, 300):
    for x in range(60, 1140): put(x, y, bars[(x - 60) * len(bars) // 1080])
for y in range(340, 460):
    for x in range(60, 1140): v = (x - 60) * 255 // 1079; put(x, y, (v, v, v))
for y in range(500, 840):
    for x in range(60, 1140):
        if ((x // 40) + (y // 40)) % 2: put(x, y, ((x * 7) % 256, (y * 3) % 256, 128))
for x in range(W):
    for y in (0, 1, H - 2, H - 1): put(x, y, (0, 0, 0))
for y in range(H):
    for x in (0, 1, W - 2, W - 1): put(x, y, (0, 0, 0))
write_png(sys.argv[1], W, H, 3, bytes(px))
EOF

brother() {   # brother <page.ppm> [KEY=value ...] -> Brother's own Linux driver output
  local page="$1"; shift
  docker run --rm -i --platform linux/amd64 -e M="$M" -e KV="$*" brother-key bash -c '
    F=/opt/brother/Printers/$M; cp $F/inf/br${M}rc /tmp/rc
    for kv in $KV; do k=${kv%%=*}; sed -i "s/^$k=.*/$kv/" /tmp/rc; done
    $F/lpd/x86_64/br${M}filter -pi $F/inf/paperinfij2 -rc /tmp/rc 2>/dev/null' < "$page"
}

ok=0; bad=0; n=0
check() { if [ "$1" = yes ]; then echo "    PASS  $2"; ok=$((ok+1)); else echo "    FAIL  $2"; bad=$((bad+1)); fi; }

job() {   # job <file> <options...>
  local file="$1"; shift; local opts="$*"; n=$((n+1))
  local args=(); for kv in $opts; do args+=(-o "$kv"); done
  echo "job $n: $(basename "$file"), $opts"
  rm -f "$S/capture/now.ras" "$S/capture/now.out"
  cupsfilter -e -p "$S/fake.ppd" -m printer/fake "${args[@]}" "$file" > "$S/filtered$n.prn" 2>"$S/cupsfilter$n.log"
  cp "$S/capture/now.ras" "$S/capture/job$n.ras"; cp "$S/capture/now.out" "$S/capture/job$n.out"
  # Hand the job to Apple's network back-end, exactly as the print system would.
  DEVICE_URI="socket://127.0.0.1:$PORT" /usr/libexec/cups/backend/socket "$n" user "fake test $n" 1 "$opts" "$S/filtered$n.prn" 2>"$S/backend$n.log"
  for _ in $(seq 1 50); do [ -s "$S/received/job$n.prn" ] && break; sleep 0.2; done
  local got="$S/received/job$n.prn"
  echo "    the fake printer received $(wc -c < "$got" 2>/dev/null | tr -d ' ') bytes"
  # 1. delivery
  if cmp -s "$got" "$S/capture/job$n.out"; then check yes "delivery: received = what our filter wrote"; else check no "delivery: received differs from what our filter wrote"; fi
  # 2. Brother's answer key for the same page and settings
  ./rastertobrpwg --dump-ppm "$S/fake.ppd" "$opts" < "$S/capture/job$n.ras" > "$S/key/page$n.pnm" 2>/dev/null
  python3 -I -c "
import sys
d=open(sys.argv[1],'rb').read(); e=d.index(b'255\n')+4; hd=d[:e]; px=d[e:]
if hd.startswith(b'P5'):
    o=bytearray(len(px)*3); o[0::3]=px; o[1::3]=px; o[2::3]=px; hd=hd.replace(b'P5',b'P6'); px=bytes(o)
open(sys.argv[2],'wb').write(hd+px)" "$S/key/page$n.pnm" "$S/key/page$n.ppm"
  local kv=""; for x in $opts; do case $x in
    PageSize=*) kv="$kv PageSize=${x#PageSize=}";; ColorModel=Gray) kv="$kv BRMonoColor=Mono";;
    cupsPrintQuality=*) kv="$kv BRResolution=${x#cupsPrintQuality=}";; MediaType=*) kv="$kv MediaType=${x#MediaType=}";; esac; done
  brother "$S/key/page$n.ppm" $kv > "$S/key/job$n.prn"
  if cmp -s "$got" "$S/key/job$n.prn"; then check yes "answer key: received = Brother's own driver, byte for byte"
  elif [[ " $opts " == *" ColorModel=Gray "* ]] && python3 -I - "$got" "$S/key/job$n.prn" "$S/pages/k$n" "$HERE" <<'EOF'
# Black-and-white jobs: Brother's filter only accepts colour pages, so the key is
# made by handing it our grey page as R=G=B colour. Its own colour-to-grey rule,
# int(0.11*B + 0.59*G + 0.3*R), then rounds 26 of the 256 grey levels down by one
# (measured 29 Nov: 23->22, 41->40, ...). Accept the key only if the headers are
# byte-identical and every pixel difference is exactly that rounding.
import subprocess, sys
got, key, prefix, here = sys.argv[1:5]
g, k = open(got, "rb").read(), open(key, "rb").read()
cut = g.find(b"RaS2") + 4 + 1796
if g[:cut] != k[:cut]:
    print("    headers differ"); sys.exit(1)
subprocess.run([sys.executable, "-I", f"{here}/pwg_decode.py", got, prefix + "g"], check=True, capture_output=True)
subprocess.run([sys.executable, "-I", f"{here}/pwg_decode.py", key, prefix + "k"], check=True, capture_output=True)
pg = open(prefix + "g-1.pnm", "rb").read().split(b"\n", 3)
pk = open(prefix + "k-1.pnm", "rb").read().split(b"\n", 3)
if pg[:3] != pk[:3]:
    print("    page sizes differ"); sys.exit(1)
rounded = {v: int(0.11 * v + 0.59 * v + 0.3 * v) for v in range(256)}
odd = sum(1 for a, b in zip(pg[3], pk[3]) if a != b and rounded[a] != b)
diff = sum(1 for a, b in zip(pg[3], pk[3]) if a != b)
print(f"    {diff} pixels differ, all but {odd} of them by Brother's own grey rounding")
sys.exit(0 if odd == 0 else 1)
EOF
  then check yes "answer key: headers identical; pixels differ only by Brother's own grey rounding"
  else check no "answer key: received differs from Brother's driver ($(wc -c < "$S/key/job$n.prn" | tr -d ' ') bytes)"; fi
  # 3. the printer's view: decode what arrived, compare with the page macOS drew
  python3 -I "$HERE/pwg_decode.py" "$got" "$S/pages/job$n" 2>&1 | sed 's/^/    /' || echo "    (the job could not be decoded)"
  if python3 -I -c "
import sys
def load(p):
    d = open(p, 'rb').read(); parts = d.split(b'\n', 3)      # magic, 'w h', maxval, pixels
    return parts[0], parts[1], parts[3]
sys.exit(0 if load(sys.argv[1]) == load(sys.argv[2]) else 1)" "$S/key/page$n.pnm" "$S/pages/job$n-1.pnm"; then
    check yes "printer's view: decoded page = the page macOS drew, pixel for pixel"
  else check no "printer's view: decoded page differs from the page macOS drew"; fi
  [ -z "${BREAK:-}" ] && [ -f "$S/pages/job$n-1.png" ] && cp "$S/pages/job$n-1.png" "$OUT/job$n-$M-$(echo "$opts" | tr ' =' '_-').png"
  return 0
}

job "$S/text.txt"  PageSize=A4 ColorModel=RGB
job "$S/chart.png" PageSize=Letter ColorModel=RGB
job "$S/chart.png" PageSize=Letter ColorModel=Gray cupsPrintQuality=Fine
echo "RESULT ($M): $ok pass, $bad fail. Pages to look at: $OUT"
[ "$bad" -eq 0 ]
