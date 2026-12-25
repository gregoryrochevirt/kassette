#!/usr/bin/env bash
# ISO de réponses de la VM Windows de test (autounattend.xml + setup.ps1). Mot de passe Administrator généré une
# fois et gardé dans .local/secrets.env (KASSETTE_WIN_PASSWORD, non versionné).
# Usage : tools/win/build-answer-iso.sh <hostname> <ip/prefix> <passerelle> <dns> <sortie.iso>
set -euo pipefail
ICI="$(cd "$(dirname "$0")" && pwd)"; RACINE="$(cd "$ICI/../.." && pwd)"
NOM="$1"; IPP="$2"; GW="$3"; DNS="$4"; OUT="$5"
SEC="$RACINE/.local/secrets.env"; mkdir -p "$RACINE/.local"; touch "$SEC"; chmod 600 "$SEC"
PW="$(grep -s '^KASSETTE_WIN_PASSWORD=' "$SEC" | cut -d= -f2- || true)"
if [ -z "$PW" ]; then PW="Ks-$(openssl rand -hex 8)-$(openssl rand -hex 4 | tr a-f A-F)"; echo "KASSETTE_WIN_PASSWORD=$PW" >> "$SEC"; fi
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
sed -e "s|@@HOSTNAME@@|$NOM|" -e "s|@@PASSWORD@@|$PW|g" "$ICI/autounattend.xml.in" > "$T/autounattend.xml"
sed -e "s|@@IP@@|${IPP%/*}|" -e "s|@@PREFIX@@|${IPP#*/}|" -e "s|@@GW@@|$GW|" -e "s|@@DNS@@|$DNS|" "$ICI/setup.ps1.in" > "$T/setup.ps1"
xorriso -as mkisofs -quiet -J -r -V KASSETTE_WIN -o "$OUT" "$T"
echo "$OUT"
