#!/usr/bin/env bash
# Construit kassette_<version>_all.deb (reproductible : horodatages fixés à SOURCE_DATE_EPOCH, tri des fichiers).
# Usage : packaging/build-deb.sh [dossier de sortie]   (version lue dans kassette/__init__.py)
set -euo pipefail
ICI="$(cd "$(dirname "$0")" && pwd)"; RACINE="$(cd "$ICI/.." && pwd)"
OUT="${1:-$RACINE/build/deb}"
VER="$(python3 -c 'import re,sys; print(re.search(r"__version__ = \"([^\"]+)\"", open(sys.argv[1]).read()).group(1))' "$RACINE/kassette/__init__.py")"
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git -C "$RACINE" log -1 --format=%ct 2>/dev/null || date +%s)}"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
P="$T/kassette_${VER}_all"
install -d "$P/DEBIAN" "$P/usr/lib/python3/dist-packages" "$P/usr/sbin" "$P/lib/systemd/system" "$P/usr/share/doc/kassette" \
  "$P/usr/share/kassette" "$P/etc/apt/apt.conf.d"
rsync -a --chmod=D0755,F0644 --exclude '__pycache__' --exclude '*.pyc' "$RACINE/kassette" "$P/usr/lib/python3/dist-packages/"
printf '#!/bin/sh\nexec /usr/bin/python3 -m kassette.cli "$@"\n' > "$P/usr/sbin/kassette-ctl"
chmod 0755 "$P/usr/sbin/kassette-ctl"
for u in kassette-agent kassette-api kassette-firstboot kassette-firewall kassette-sshkeys kassette-libraries; do install -m 0644 "$ICI/systemd/$u.service" "$P/lib/systemd/system/"; done
install -m 0644 "$ICI/debian/kassette.nft" "$P/usr/share/kassette/kassette.nft"
install -m 0644 "$RACINE/docs/kassette-config.schema.json" "$P/usr/share/kassette/kassette-config.schema.json"
install -m 0644 "$RACINE/README.md" "$P/usr/share/doc/kassette/README.md"
install -m 0644 "$ICI/debian/copyright" "$P/usr/share/doc/kassette/copyright"
install -m 0644 "$ICI/../LICENSE" "$P/usr/share/kassette/LICENSE"
# Source complet de mhVTL (GPL-2.0, section 3) livré avec l'appliance : build/sources/mhvtl-*.tar.gz
install -d "$P/usr/share/kassette/sources"
ls "$RACINE"/build/sources/mhvtl-*.tar.gz >/dev/null 2>&1 || { echo "source de mhVTL absent de build/sources/" >&2; exit 1; }
install -m 0644 "$RACINE"/build/sources/mhvtl-*.tar.gz "$P/usr/share/kassette/sources/"
install -d -m 0755 "$P/etc/sudoers.d"
install -m 0440 "$ICI/debian/kassette-ops.sudoers" "$P/etc/sudoers.d/kassette-ops"
install -d "$P/etc/network/if-up.d"
install -m 0755 "$ICI/debian/kassette-issue.ifup" "$P/etc/network/if-up.d/kassette-issue"
install -m 0644 "$ICI/debian/dhcpcd.exit-hook" "$P/etc/dhcpcd.exit-hook"
printf 'APT::Periodic::Unattended-Upgrade "0";\nAPT::Periodic::Update-Package-Lists "0";\n' > "$P/etc/apt/apt.conf.d/20kassette-no-auto-update"
sed "s/@VERSION@/$VER/" "$ICI/debian/control.in" > "$P/DEBIAN/control"
for s in postinst prerm; do install -m 0755 "$ICI/debian/$s" "$P/DEBIAN/$s"; done
printf '/etc/apt/apt.conf.d/20kassette-no-auto-update\n/etc/network/if-up.d/kassette-issue\n/etc/dhcpcd.exit-hook\n/etc/sudoers.d/kassette-ops\n' > "$P/DEBIAN/conffiles"
find "$P" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +
mkdir -p "$OUT"
dpkg-deb --root-owner-group -Zxz --build "$P" "$OUT/kassette_${VER}_all.deb" >/dev/null
sha256sum "$OUT/kassette_${VER}_all.deb" | awk '{print $1}' > "$OUT/kassette_${VER}_all.deb.sha256"
echo "$OUT/kassette_${VER}_all.deb"
