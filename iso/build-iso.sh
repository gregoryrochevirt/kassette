#!/usr/bin/env bash
# Construit une ISO d'installation automatique (debian-installer + preseed) à partir de l'ISO netinst officielle
# Debian 13 « trixie », vérifiée par SHA256SUMS.
#
# Usage : iso/build-iso.sh --profile kassette|client --out <iso> [--deb <paquet.deb>]... [--ssh-key <fichier.pub>]
#                          [--password-hash <hash sha512>] [--hostname <nom>] [--net ip/cidr,passerelle,dns]
#
# - Profil « kassette » : Debian 13 + les paquets passés par --deb (kassette, mhvtl, mhvtl-tcmu) et leurs
#   dépendances, tirées de deb.debian.org pendant l'installation. Sans --deb : système de base (développement).
# - Profil « client » : Debian 13 + initiateur iSCSI et outils bande (open-iscsi, mtx, mt-st, sg3-utils, lsscsi) pour
#   les essais d'un logiciel de sauvegarde.
# Aucune question : « auto=true priority=critical preseed/file=/cdrom/preseed.cfg » est passé au noyau de
# l'installateur. La machine doit joindre deb.debian.org et security.debian.org.
set -euo pipefail

ICI="$(cd "$(dirname "$0")" && pwd)"
RACINE="$(cd "$ICI/.." && pwd)"
DEBIAN_VER="13.8.0"
ISO_NOM="debian-${DEBIAN_VER}-amd64-netinst.iso"
URLS="https://cdimage.debian.org/debian-cd/${DEBIAN_VER}/amd64/iso-cd https://cdimage.debian.org/cdimage/archive/${DEBIAN_VER}/amd64/iso-cd"
CACHE="${KASSETTE_BUILD_DIR:-$RACINE/build}/iso"

PROFIL="" ; RESEAU="" ; SORTIE="" ; CLE="" ; HASH="" ; NOM="" ; KEYMAP="fr" ; DEBS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --profile) PROFIL="$2"; shift 2 ;;
    --out) SORTIE="$2"; shift 2 ;;
    --deb) DEBS+=("$2"); shift 2 ;;
    --ssh-key) CLE="$2"; shift 2 ;;
    --password-hash) HASH="$2"; shift 2 ;;
    --hostname) NOM="$2"; shift 2 ;;
    --net) RESEAU="$2"; shift 2 ;;
    --keymap) KEYMAP="$2"; shift 2 ;;
    *) echo "option inconnue : $1" >&2; exit 2 ;;
  esac
done
case "$PROFIL" in kassette|client) ;; *) echo "--profile kassette|client requis" >&2; exit 2 ;; esac
[ -n "$SORTIE" ] || { echo "--out requis" >&2; exit 2; }
[ -z "$NOM" ] && NOM="$PROFIL"
[[ "$NOM" =~ ^[a-z][a-z0-9-]{0,14}$ ]] || { echo "hostname invalide (minuscules, 15 car. max)" >&2; exit 2; }
[[ "$KEYMAP" =~ ^[a-z]{2}$ ]] || { echo "--keymap : code de deux lettres attendu (fr, us)" >&2; exit 2; }
command -v xorriso >/dev/null || { echo "xorriso absent" >&2; exit 1; }
for d in "${DEBS[@]}"; do [ -f "$d" ] || { echo "paquet introuvable : $d" >&2; exit 1; }; done

mkdir -p "$CACHE"
SUMS="" ; BASE=""
for u in $URLS; do
  if SUMS="$(curl -fsSL "$u/SHA256SUMS" 2>/dev/null)"; then BASE="$u"; break; fi
done
[ -n "$BASE" ] || { echo "SHA256SUMS de Debian ${DEBIAN_VER} introuvable" >&2; exit 1; }
printf '%s\n' "$SUMS" | grep "  ${ISO_NOM}\$" > "$CACHE/SHA256SUMS.${DEBIAN_VER}"
if [ ! -f "$CACHE/$ISO_NOM" ]; then
  curl -fsSL -o "$CACHE/$ISO_NOM.part" "$BASE/${ISO_NOM}"
  mv "$CACHE/$ISO_NOM.part" "$CACHE/$ISO_NOM"
fi
(cd "$CACHE" && sha256sum -c "SHA256SUMS.${DEBIAN_VER}")

TRAVAIL="$(mktemp -d "${CACHE}/travail.XXXXXX")"
trap 'rm -rf "$TRAVAIL"' EXIT
mkdir -p "$TRAVAIL/kassette"

[ -z "$HASH" ] && HASH='!'
if [ -n "$CLE" ]; then
  tr -d '\n' < "$CLE" > "$TRAVAIL/kassette/authorized_keys"; echo >> "$TRAVAIL/kassette/authorized_keys"
fi

python3 - "$ICI/preseed.cfg.in" "$TRAVAIL/preseed.cfg" "$TRAVAIL/kassette/NET" "$NOM" "$HASH" "$RESEAU" "$KEYMAP" <<'PY'
import ipaddress, re, sys
src, dst, netf, nom, hsh, reseau, keymap = sys.argv[1:8]
if any(c in hsh for c in '\n\r '):
    sys.exit('hash de mot de passe invalide')
t = open(src, encoding='utf-8').read()
if reseau:
    ip, gw, dns = reseau.split(',')
    itf = ipaddress.ip_interface(ip)
    ipaddress.ip_address(gw)
    ipaddress.ip_address(dns)
    net = ('d-i netcfg/disable_autoconfig boolean true\n'
           f'd-i netcfg/get_ipaddress string {itf.ip}\n'
           f'd-i netcfg/get_netmask string {itf.netmask}\n'
           f'd-i netcfg/get_gateway string {gw}\n'
           f'd-i netcfg/get_nameservers string {dns}\n'
           'd-i netcfg/confirm_static boolean true')
    open(netf, 'w').write(f'{itf},{gw},{dns}\n')
else:
    net = 'd-i netcfg/dhcp_timeout string 60'
    open(netf, 'w').write('dhcp\n')
t = t.replace('@@NETCFG@@', net).replace('@@HOSTNAME@@', nom).replace('@@PASSWORD_HASH@@', hsh)
t = t.replace('@@KEYMAP@@', keymap)
assert not re.search(r'@@[A-Z_]+@@', t), 'gabarit incomplet'
open(dst, 'w', encoding='utf-8').write(t)
PY

for d in "${DEBS[@]}"; do cp "$d" "$TRAVAIL/kassette/"; done
cp "$ICI/postinstall.sh" "$TRAVAIL/kassette/postinstall.sh"
printf '%s\n' "$PROFIL" > "$TRAVAIL/kassette/PROFILE"

ARGS="auto=true priority=critical preseed/file=/cdrom/preseed.cfg locale=en_US.UTF-8 keymap=${KEYMAP} hostname=${NOM} domain="
xorriso -osirrox on -indev "$CACHE/$ISO_NOM" -extract /boot/grub/grub.cfg "$TRAVAIL/grub.cfg" >/dev/null 2>&1
chmod u+w "$TRAVAIL/grub.cfg"
python3 - "$TRAVAIL/grub.cfg" "$PROFIL" "$ARGS" "$TRAVAIL/isolinux.cfg" <<'PY'
import sys
p, profil, args, isolinux = sys.argv[1:5]
t = open(p).read()
titre = 'Install kassette (%s, automatic, Debian 13)' % profil
g = ('set default=0\nset timeout=5\nmenuentry "%s" {\n    set background_color=black\n'
     '    linux    /install.amd/vmlinuz %s --- quiet\n    initrd   /install.amd/initrd.gz\n}\n') % (titre, args)
i = t.index('menuentry ')
open(p, 'w').write(t[:i] + g + t[i:])
open(isolinux, 'w').write('default auto\nprompt 1\ntimeout 50\nlabel auto\n  kernel /install.amd/vmlinuz\n'
                          '  append initrd=/install.amd/initrd.gz %s --- quiet\n' % args)
PY

rm -f "$SORTIE"
xorriso -indev "$CACHE/$ISO_NOM" -outdev "$SORTIE" \
  -map "$TRAVAIL/preseed.cfg" /preseed.cfg \
  -map "$TRAVAIL/kassette" /kassette \
  -map "$TRAVAIL/grub.cfg" /boot/grub/grub.cfg \
  -map "$TRAVAIL/isolinux.cfg" /isolinux/isolinux.cfg \
  -boot_image any replay -volid "KASSETTE_${PROFIL^^}" 2>&1 | grep -E "ISO image produced|FAILURE|SORRY" || true
[ -s "$SORTIE" ] || { echo "ISO non produite" >&2; exit 1; }
sha256sum "$SORTIE" > "$SORTIE.sha256"
echo "ISO : $SORTIE"
