#!/bin/bash
# Fetch Brother's own Linux drivers for every ink-tank model, unpack them into
# a Linux box, and run harness.py there to record what each one outputs for
# every setting. Result: brother-inkjet/keys.json (the answer keys).
#
# Brother's licence (inside each package) allows copying, changing and sharing
# "for any purpose". The packages themselves are not kept in this project.
# Needs: colima running, docker.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$(cd "${TMPDIR:-/tmp}" && pwd -P)/driver-anything-brother"
BASE="https://download.brother.com/pub/com/linux/linux"
MODELS="DCPT220 DCPT225 DCPT226 DCPT230 DCPT236 DCPT310 DCPT420W DCPT425W DCPT426W DCPT428W DCPT430W DCPT435W DCPT436W DCPT439W DCPT510W DCPT520W DCPT525W DCPT530DW DCPT535DW DCPT536DW DCPT580DW DCPT583DW DCPT710W DCPT720DW DCPT725DW DCPT730DW DCPT735DW DCPT780DW DCPT820DW DCPT825DW DCPT830DW DCPT835DW MFCT810W MFCT910DW MFCT920DW MFCT925DW MFCT930DW MFCT935DW MFCT980DW MFCT4500DW HLT4000DW MFCJ4335DW MFCJ1010DW DCPJ1050DW"

mkdir -p "$T/ctx/debs" && cd "$T"
: > "$T/manifest.txt"
for m in $MODELS; do
  deb=$(curl -s -L --max-time 20 "$BASE/infs/$m" | sed -n 's/^PRN_DRV_DEB=//p' | tr -d '\r')
  [ -n "$deb" ] || { echo "no driver listed for $m"; continue; }
  [ -f "ctx/debs/$deb" ] || curl -s -L --max-time 120 -o "ctx/debs/$deb" "$BASE/packages/$deb"
  echo "$m $deb $(shasum -a 256 "ctx/debs/$deb" | cut -d' ' -f1)" >> "$T/manifest.txt"
done
cp "$T/manifest.txt" "$HERE/manifest.txt"
cp "$HERE/harness.py" ctx/harness.py

cat > ctx/Dockerfile <<'EOF'
FROM --platform=linux/amd64 debian:stable-slim
RUN dpkg --add-architecture i386 && apt-get update -qq && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
      libc6:i386 libstdc++6:i386 python3 >/dev/null && rm -rf /var/lib/apt/lists/*
COPY debs /tmp/debs
RUN for d in /tmp/debs/*.deb; do dpkg -x "$d" /; done && rm -rf /tmp/debs
COPY harness.py /harness.py
EOF
docker build -q -t brother-key ctx >/dev/null 2>&1
docker run --rm --platform linux/amd64 brother-key bash -c 'python3 /harness.py "$@" >&2; cat /out/keys.json' _ "$@" > "$HERE/keys.json"
echo "wrote $HERE/keys.json ($(wc -c < "$HERE/keys.json" | tr -d ' ') bytes)"
