# Ports et flux réseau de kassette

Document généré par `tools/docs/ports.py` depuis `kassette/ports.py` (source unique, aussi affichée dans la page « Ports » de l'interface). Relevé sur l'appliance : `ss -tulpn`, pare-feu nftables livré, configuration des services. Page autonome avec sélecteurs de langue et de thème : [`kassette-ports.html`](kassette-ports.html).

| Source | Destination | Port | Protocole | Sens | Service | Obligatoire | Chiffré | Où le changer |
|---|---|---|---|---|---|---|---|---|
| Navigateur de l'administrateur | appliance kassette | 443 | TCP | entrant | Interface web et API REST (HTTPS, TLS 1.2+) | oui | oui | /etc/kassette/api.env : KASSETTE_PORT, KASSETTE_LISTEN (puis ouvrir le nouveau port dans le pare-feu) |
| Serveur de sauvegarde (initiateur iSCSI) | appliance kassette | 3260 | TCP | entrant | Cible iSCSI (changeur et lecteurs) ; authentification CHAP par initiateur, données non chiffrées | oui | non | Interface web, Système > iSCSI : portails (adresse:port) et réseaux autorisés |
| Poste de l'administrateur | appliance kassette | 22 | TCP | entrant | SSH (compte de maintenance kassette-ops, clés seulement : Administration > Accès & sécurité) | facultatif | oui | /etc/ssh/sshd_config (Port), puis le pare-feu |
| appliance kassette | Serveur DNS | 53 | UDP+TCP | sortant | Résolution de noms (noms des serveurs NTP) | facultatif | non | Interface web, Système > réseau : DNS (mode fixe), ou DHCP |
| appliance kassette | Serveur NTP | 123 | UDP | sortant | Synchronisation de l'heure (chrony ; par défaut 2.debian.pool.ntp.org) — les codes TOTP exigent l'heure juste | facultatif | non | Interface web, Système : serveurs NTP |
| appliance kassette | Serveur DHCP | 68 → 67 | UDP | sortant | Adresse IPv4 par DHCP (défaut de l'OVA ; client 68, serveur 67) | facultatif | non | Interface web, Système > réseau : mode fixe |
| appliance kassette | Serveur DHCPv6 | 546 → 547 | UDP | sortant | Adresse IPv6 par DHCPv6, si le réseau l'offre | facultatif | non | Interface web, Système > réseau : mode fixe |
| appliance kassette | Keycloak, source des mises à jour (GitHub, GitLab, serveur HTTP), plateforme d'identité Microsoft | 443 | TCP | sortant | Connexion Keycloak (OIDC), vérification et téléchargement des mises à jour (sur demande), jetons OAuth 2.0 des alertes | facultatif | oui | Interface web, Administration > Accès & sécurité / Mises à jour / Alertes |
| appliance kassette | Contrôleurs de domaine Active Directory | 636 | TCP | sortant | Connexion Active Directory (LDAPS) | facultatif | oui | Interface web, Administration > Accès & sécurité > Active Directory (serveurs ldaps://hôte:port) |
| appliance kassette | Serveur d'envoi (relais, Gmail, Microsoft 365) | 25 / 465 / 587 | TCP | sortant | Alertes par e-mail et rapport programmé (STARTTLS ou TLS ; 25 sans chiffrement seulement vers un relais) | facultatif | oui | Interface web, Administration > Alertes |
| appliance kassette | Serveur syslog | 514 / 6514 | UDP+TCP | sortant | Envoi des journaux (RFC 5424) : 514 UDP ou TCP, 6514 TCP avec TLS | facultatif | non | Interface web, Administration > Journaux |

- ICMP et ICMPv6 (ping, MTU du chemin) sont acceptés.
- Les mises à jour ne sont vérifiées que sur demande (Administration > Mises à jour) ; les mises à jour APT automatiques sont désactivées.
- Locaux seulement, injoignables depuis le réseau : kassette-agent (socket Unix /run/kassette/agent.sock), port de contrôle de chronyd 323/UDP sur 127.0.0.1 et ::1.
- Tout le reste est refusé par le pare-feu nftables de l'appliance (politique drop).

## Façons de déployer

### Appliance et serveur de sauvegarde sur le même réseau

![Appliance et serveur de sauvegarde sur le même réseau](schemas/ports-meme-reseau.svg)

### Réseau de sauvegarde (iSCSI) dédié

![Réseau de sauvegarde (iSCSI) dédié](schemas/ports-reseau-dedie.svg)

### Pare-feu entre la zone d'administration et la zone de sauvegarde

![Pare-feu entre la zone d'administration et la zone de sauvegarde](schemas/ports-pare-feu.svg)

Légende : TCP en trait plein bleu, UDP en tirets orange ; la flèche va de celui qui ouvre la connexion à celui qui écoute.

## Règles de pare-feu

### Pare-feu de l'appliance (livré)

Fichier `/usr/share/kassette/kassette.nft`, chargé par `kassette-firewall.service` :

```
#!/usr/sbin/nft -f
# kassette: incoming traffic limited to HTTPS (443), SSH (22, closed accounts by default) and iSCSI (3260).
# The table mhvtl_fabrics (mhvtl-fabrics, "Allowed network") filters the iSCSI sources on top of this one.
table inet kassette
delete table inet kassette
table inet kassette {
  chain input {
    type filter hook input priority 0; policy drop;
    iif lo accept
    ct state established,related accept
    ct state invalid drop
    meta l4proto { icmp, ipv6-icmp } accept
    udp sport 67 udp dport 68 accept
    udp sport 547 udp dport 546 accept
    tcp dport { 22, 443, 3260 } accept
  }
}
```

### Pare-feu entre les zones (exemple nftables)

```
# kassette — example nftables rules for a firewall between the zones and the appliance
# administration: 192.0.2.0/24 · backup: 198.51.100.0/24 · appliance: $KASSETTE
define KASSETTE = 192.0.2.20
table inet kassette_zones {
  chain forward {
    type filter hook forward priority 0; policy drop;
    ct state established,related accept
    ip saddr 192.0.2.0/24 ip daddr $KASSETTE tcp dport { 443, 22 } accept   # web interface, SSH (optional)
    ip saddr 198.51.100.0/24 ip daddr $KASSETTE tcp dport 3260 accept         # iSCSI
    ip saddr $KASSETTE udp dport { 53, 123 } accept                       # DNS, NTP
    ip saddr $KASSETTE tcp dport 53 accept                                  # DNS (long answers)
  }
}
```

### Serveur de sauvegarde Windows (Veeam)

Le pare-feu Windows autorise le trafic sortant par défaut ; la règle n'est utile que si le profil bloque les sorties :

```powershell
New-NetFirewallRule -DisplayName 'kassette iSCSI' -Direction Outbound -Protocol TCP -RemoteAddress 192.0.2.20 -RemotePort 3260 -Action Allow
```

### Tableau générique

| Règle | Source | Destination | Port / protocole |
|---|---|---|---|
| Interface web | postes d'administration | appliance | 443/TCP |
| SSH (facultatif) | postes d'administration | appliance | 22/TCP |
| iSCSI | serveurs de sauvegarde | appliance | 3260/TCP |
| DNS | appliance | serveurs DNS | 53/UDP, 53/TCP |
| NTP | appliance | serveurs NTP | 123/UDP |
| DHCP (si DHCP) | appliance | serveur DHCP | 68→67/UDP |
