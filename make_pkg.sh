#!/bin/bash
# Build a macOS installer package for the open Brother ink-tank driver.
# Output: dist/DriverForAnything-Brother-InkTank-0.2.pkg  (unsigned)
#
# What it installs:
#   /Library/Printers/DriverForAnything/Filter/rastertobrpwg   (Apple silicon + Intel)
#   /Library/Printers/DriverForAnything/uninstall.sh
#   /Library/Printers/DriverForAnything/README.txt
#   /Library/Printers/PPDs/Contents/Resources/Brother-<MODEL>-open.ppd   (34 models)
# This script only BUILDS the package. It does not install anything.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
VERSION=0.2
ID=org.driverforanything.brother-inktank
B="$(mktemp -d "${TMPDIR:-/tmp}"/driver-anything-pkg.XXXX)"; trap 'rm -rf "$B"' EXIT
ROOT="$B/root"
FDIR="$ROOT/Library/Printers/DriverForAnything"
PDIR="$ROOT/Library/Printers/PPDs/Contents/Resources"
FILTER=/Library/Printers/DriverForAnything/Filter/rastertobrpwg
mkdir -p "$FDIR/Filter" "$PDIR" "$HERE/dist"

cc -O2 -Wall -Wextra -Wno-deprecated-declarations -arch arm64 -arch x86_64 -mmacosx-version-min=11.0 \
   -o "$FDIR/Filter/rastertobrpwg" "$HERE/rastertobrpwg.c" -lcups -lcupsimage
chmod 755 "$FDIR/Filter/rastertobrpwg"

n=0
for p in "$HERE"/ppd/brother-*.ppd; do
  m=$(basename "$p" .ppd | sed 's/^brother-//' | tr '[:lower:]' '[:upper:]')
  sed "s|^\*cupsFilter: .*|*cupsFilter: \"application/vnd.cups-raster 0 $FILTER\"|" "$p" > "$PDIR/Brother-$m-open.ppd"
  n=$((n + 1))
done

cat > "$FDIR/uninstall.sh" <<'EOF'
#!/bin/bash
# Removes the open Brother ink-tank driver. Run with: sudo bash uninstall.sh
rm -f /Library/Printers/PPDs/Contents/Resources/Brother-*-open.ppd
rm -rf /Library/Printers/DriverForAnything
pkgutil --forget org.driverforanything.brother-inktank 2>/dev/null || true
echo "Removed. Delete any printer you added with it in System Settings > Printers & Scanners."
EOF
chmod 755 "$FDIR/uninstall.sh"

cat > "$FDIR/README.txt" <<EOF
Open driver for Brother ink-tank printers (Driver for Anything) $VERSION

Models: $(ls "$PDIR" | sed 's/Brother-\(.*\)-open.ppd/\1/' | tr '\n' ' ')

Add the printer in System Settings > Printers & Scanners, then under "Use"
choose "Select Software..." and pick "Brother <model>, open driver".

Status: tested only against Brother's own Linux driver, never on a real
printer. Every print setting gives byte-for-byte the same output as Brother's
driver. Remove with: sudo bash /Library/Printers/DriverForAnything/uninstall.sh
EOF

# macOS keeps a protected "provenance" tag on new files; pkgbuild stores it as
# ._ entries, which Installer turns back into file tags. Harmless.
xattr -cr "$ROOT" 2>/dev/null || true
COPYFILE_DISABLE=1 pkgbuild --root "$ROOT" --identifier "$ID" --version "$VERSION" --install-location / \
         "$HERE/dist/DriverForAnything-Brother-InkTank-$VERSION.pkg" >/dev/null
echo "built dist/DriverForAnything-Brother-InkTank-$VERSION.pkg with $n printer models (unsigned)"
