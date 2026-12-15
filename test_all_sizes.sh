#!/bin/bash
# Every paper size of one model, through the whole macOS print chain, compared
# byte for byte with Brother's own filter given the same pixels.
#   macOS cupsfilter -e  (text -> PDF -> raster -> OUR filter)   = ours
#   macOS cupsfilter     (text -> PDF -> raster) -> Brother's filter = Brother's
# Usage: test_all_sizes.sh [model]      (default dcpt536dw)
# Needs: colima running, docker image "brother-key", Xcode command line tools.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
M="${1:-dcpt536dw}"
S="$(mktemp -d "${TMPDIR:-/tmp}"/driver-anything-sizes.XXXX)"; [ "${KEEP:-0}" = 1 ] && echo "keeping $S" || trap 'rm -rf "$S"' EXIT
cd "$HERE"
[ rastertobrpwg -nt rastertobrpwg.c ] || cc -O2 -Wall -Wextra -Wno-deprecated-declarations -o rastertobrpwg rastertobrpwg.c -lcups -lcupsimage
sed "s|^\*cupsFilter: .*|*cupsFilter: \"application/vnd.cups-raster 0 $HERE/rastertobrpwg\"|" "ppd/brother-$M.ppd" > "$S/e2e.ppd"
printf 'Driver for Anything\nEvery paper size through the macOS print chain.\n' > "$S/t.txt"
mkdir -p "$S/ppm" "$S/mine"
sizes=$(grep -E '^\*PageSize [^/]+/' "$S/e2e.ppd" | sed -E 's/^\*PageSize ([^/]+)\/.*/\1/')
for z in $sizes; do
  cupsfilter -e -p "$S/e2e.ppd" -m printer/test -o PageSize="$z" "$S/t.txt" > "$S/mine/$z.prn" 2>/dev/null
  cupsfilter -p "$S/e2e.ppd" -m application/vnd.cups-raster -o PageSize="$z" "$S/t.txt" > "$S/r.ras" 2>/dev/null
  ./rastertobrpwg --dump-ppm "$S/e2e.ppd" "PageSize=$z" < "$S/r.ras" > "$S/ppm/$z.ppm" 2>/dev/null
done
tar -cf - -C "$S" ppm | docker run --rm -i --platform linux/amd64 -e M="$M" brother-key bash -c '
  mkdir -p /w && cd /w && tar -xf - 2>/dev/null; mkdir key; F=/opt/brother/Printers/$M
  for p in ppm/*.ppm; do z=$(basename "$p" .ppm)
    cp $F/inf/br${M}rc /tmp/rc; sed -i "s/^PageSize=.*/PageSize=$z/" /tmp/rc
    $F/lpd/x86_64/br${M}filter -pi $F/inf/paperinfij2 -rc /tmp/rc < "$p" > "key/$z.prn" 2>/dev/null || echo "Brother filter failed on $z" >&2
  done; tar -cf - key' | tar -xf - -C "$S"
ok=0; bad=0
for z in $sizes; do
  if [ -s "$S/key/$z.prn" ] && cmp -s "$S/key/$z.prn" "$S/mine/$z.prn"; then ok=$((ok + 1))
  else bad=$((bad + 1)); echo "  DIFFER $z (ours $(wc -c < "$S/mine/$z.prn" | tr -d ' ') bytes, Brother's $(wc -c < "$S/key/$z.prn" 2>/dev/null | tr -d ' ') bytes)"; fi
done
echo "RESULT ($M): $ok of $((ok + bad)) paper sizes identical through the whole macOS print chain"
[ "$bad" -eq 0 ]
