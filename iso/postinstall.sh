#!/bin/bash
# Exécuté dans le système installé (preseed/late_command → in-target). Journal : /var/log/kassette-postinstall.log.
set -euxo pipefail
exec > >(tee -a /var/log/kassette-postinstall.log) 2>&1
D=/var/cache/kassette-install
PROFIL="$(cat "$D/PROFILE")"
NET="$(cat "$D/NET")"
export DEBIAN_FRONTEND=noninteractive

apt-get purge -y unattended-upgrades || true

# SSH : clés seulement
install -d -m 0755 /etc/ssh/sshd_config.d
printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\n' > /etc/ssh/sshd_config.d/10-kassette.conf
if [ -s "$D/authorized_keys" ]; then
  install -d -m 0700 -o kassette-ops -g kassette-ops /home/kassette-ops/.ssh
  install -m 0600 -o kassette-ops -g kassette-ops "$D/authorized_keys" /home/kassette-ops/.ssh/authorized_keys
  # accès par clé : sudo sans mot de passe pour le compte console (VM de développement, de test et de construction) ;
  # fichier distinct de /etc/sudoers.d/kassette-ops (paquet : kassette-ctl seulement), retiré par « kassette-ctl seal »
  printf 'kassette-ops ALL=(ALL) NOPASSWD:ALL\n' > /etc/sudoers.d/kassette-ops-build; chmod 0440 /etc/sudoers.d/kassette-ops-build
fi

sed -i 's|^deb cdrom:|# deb cdrom:|' /etc/apt/sources.list
apt-get update
if [ "$PROFIL" = kassette ]; then
  if ls "$D"/*.deb >/dev/null 2>&1; then
    apt-get install -y "$D"/*.deb
  fi
else
  apt-get install -y open-iscsi mtx mt-st sg3-utils lsscsi gnupg
fi

# Réseau : adresse de l'installateur sur la carte active, écrite en /etc/network/interfaces par netcfg (DHCP ou fixe)
# — rien à changer ici ; « dhcp » conserve le DHCP sur toutes les cartes en* (copies d'OVA).
if [ "$NET" = dhcp ]; then
  cat > /etc/network/interfaces <<'NETCONF'
source /etc/network/interfaces.d/*
auto lo
iface lo inet loopback
allow-hotplug ens33
iface ens33 inet dhcp
allow-hotplug ens192
iface ens192 inet dhcp
NETCONF
fi
rm -f "$D"/*.deb
