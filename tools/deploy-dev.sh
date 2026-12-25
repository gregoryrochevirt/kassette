#!/usr/bin/env bash
# Copie le code du dépôt sur une VM de développement kassette (accès SSH par clé, sudo) et redémarre les services.
# Usage : tools/deploy-dev.sh <hôte ssh>   (VM de test uniquement ; les livrables passent par packaging/build-deb.sh)
set -euo pipefail
H="${1:?hôte ssh}"
ICI="$(cd "$(dirname "$0")/.." && pwd)"
SSH_OPTS=(${KASSETTE_SSH_OPTS:-})
tar -C "$ICI" --exclude=__pycache__ --owner=0 --group=0 --mode=u+rwX,go+rX,go-w -czf - kassette | ssh "${SSH_OPTS[@]}" "$H" \
  'sudo tar --no-same-permissions -C /usr/lib/python3/dist-packages -xzf - && sudo chmod -R go+rX,go-w /usr/lib/python3/dist-packages/kassette && sudo systemctl restart kassette-agent kassette-api'
echo "déployé sur $H"
