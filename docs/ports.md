# kassette — Ports et flux réseau

Entrées : interface web 443/TCP, iSCSI 3260/TCP, SSH 22/TCP (facultatif). Le reste est sortant et dépend des réglages. Tout autre flux entrant est refusé par le pare-feu de l'appliance.

### Réseau unique

L'appliance, les postes et le serveur de sauvegarde sur le même réseau, une carte.

![Réseau unique](images/ports-reseau-unique-fr.svg)

### Pare-feu devant l'administration

Le pare-feu laisse passer 443, 22, DNS et NTP ; l'iSCSI 3260 reste dans la zone de sauvegarde.

![Pare-feu devant l'administration](images/ports-zones-fr.svg)

### Services externes (facultatifs)

Flux sortants ouverts seulement si le réglage correspondant est utilisé.

![Services externes (facultatifs)](images/ports-services-fr.svg)

_TCP ━━ · UDP ╍╍ · Autre (série, Bluetooth, local…) ┈┈ — la flèche part de qui ouvre la connexion ; pastille en tirets : optionnel._

## Flux

| Source → Destination | Port | Protocole |
|---|---|---|
| Navigateur de l'administrateur → appliance kassette — port modifiable : KASSETTE_PORT dans /etc/kassette/api.env | 443 | TCP |
| Serveur de sauvegarde (initiateur iSCSI) → appliance kassette — CHAP par initiateur, données non chiffrées | 3260 | TCP |
| Poste de l'administrateur → appliance kassette _(optionnel)_ — compte kassette-ops, clés seulement | 22 | TCP |
| appliance kassette → Serveur DNS _(optionnel)_ | 53 | UDP+TCP |
| appliance kassette → Serveur NTP _(optionnel)_ | 123 | UDP |
| appliance kassette → Serveur DHCP _(optionnel)_ | 68 → 67 | UDP |
| appliance kassette → Serveur DHCPv6 _(optionnel)_ | 546 → 547 | UDP |
| appliance kassette → Keycloak (OIDC) _(optionnel)_ | 443 | TCP |
| appliance kassette → Source des mises à jour (GitHub, GitLab, serveur HTTP) _(optionnel)_ | 443 | TCP |
| appliance kassette → Plateforme d'identité Microsoft _(optionnel)_ — jetons OAuth 2.0 des alertes par e-mail | 443 | TCP |
| appliance kassette → Contrôleurs de domaine Active Directory _(optionnel)_ | 636 | TCP |
| appliance kassette → Serveur d'envoi (relais, Gmail, Microsoft 365) _(optionnel)_ — 25 sans chiffrement seulement vers un relais | 25, 465, 587 | TCP |
| appliance kassette → Serveur syslog _(optionnel)_ | 514 | UDP+TCP |
| appliance kassette → Serveur syslog _(optionnel)_ — TLS | 6514 | TCP |
| appliance kassette → Destination des sauvegardes (NAS) _(optionnel)_ — sauvegarde de l'application, SMB 2/3 (smbclient) | 445 | TCP |
| appliance kassette → Destination des sauvegardes (NAS) _(optionnel)_ — sauvegarde de l'application, NFS v3 (libnfs, sans montage) | 2049 | TCP |
| appliance kassette → Destination des sauvegardes (NAS) _(optionnel)_ — portmapper puis service mountd du serveur NFS (port fixé sur le serveur) | 111, mountd | TCP |
| appliance kassette → Destination des sauvegardes (NAS) _(optionnel)_ — sauvegarde de l'application, SFTP (port réglable) | 22 | TCP |

**À savoir**

- ICMP et ICMPv6 (ping, MTU du chemin) sont acceptés.
- Les mises à jour ne sont vérifiées que sur demande ; les mises à jour APT automatiques sont désactivées.
- Locaux seulement : kassette-agent (socket Unix), contrôle de chronyd 323/UDP sur 127.0.0.1 et ::1.

_Logos : Simple Icons (CC0). Les noms et logos cités sont des marques de leurs propriétaires respectifs, utilisés pour désigner les produits._

_Généré par tools/docs/schema-ports.py à partir de tools/docs/ports_data.py._
