"""Flux réseau de l'appliance kassette : source unique de la page « Ports » de l'interface (/api/ports), de
docs/ports.md, de la page autonome docs/kassette-ports.html, des schémas de déploiement et des règles de pare-feu
(tools/docs/ports.py). Relevé sur l'appliance (ss -tulpn, nftables, configuration des services) ; les tests
vérifient l'accord avec le pare-feu livré (packaging/debian/kassette.nft)."""
from __future__ import annotations

# chaque flux : textes en anglais puis en français
FLOWS: list[dict] = [
    {'id': 'https', 'port': '443', 'proto': 'TCP', 'dir': 'in', 'required': True, 'encrypted': True,
     'src': ['Administrator browser', "Navigateur de l'administrateur"],
     'dst': ['kassette appliance', 'appliance kassette'],
     'service': ['Web interface and REST API (HTTPS, TLS 1.2+)', 'Interface web et API REST (HTTPS, TLS 1.2+)'],
     'change': ['/etc/kassette/api.env: KASSETTE_PORT, KASSETTE_LISTEN (then open the new port in the firewall)',
                '/etc/kassette/api.env : KASSETTE_PORT, KASSETTE_LISTEN (puis ouvrir le nouveau port dans le pare-feu)']},
    {'id': 'iscsi', 'port': '3260', 'proto': 'TCP', 'dir': 'in', 'required': True, 'encrypted': False,
     'src': ['Backup server (iSCSI initiator)', 'Serveur de sauvegarde (initiateur iSCSI)'],
     'dst': ['kassette appliance', 'appliance kassette'],
     'service': ['iSCSI target (changer and drives); CHAP authentication per initiator, data not encrypted',
                 'Cible iSCSI (changeur et lecteurs) ; authentification CHAP par initiateur, données non chiffrées'],
     'change': ['Web interface, System > iSCSI: portals (address:port) and allowed networks',
                "Interface web, Système > iSCSI : portails (adresse:port) et réseaux autorisés"]},
    {'id': 'ssh', 'port': '22', 'proto': 'TCP', 'dir': 'in', 'required': False, 'encrypted': True,
     'src': ['Administrator workstation', "Poste de l'administrateur"],
     'dst': ['kassette appliance', 'appliance kassette'],
     'service': ['SSH (maintenance account kassette-ops, keys only: Administration > Access & security)',
                 'SSH (compte de maintenance kassette-ops, clés seulement : Administration > Accès & sécurité)'],
     'change': ['/etc/ssh/sshd_config (Port), then the firewall', '/etc/ssh/sshd_config (Port), puis le pare-feu']},
    {'id': 'dns', 'port': '53', 'proto': 'UDP+TCP', 'dir': 'out', 'required': False, 'encrypted': False,
     'src': ['kassette appliance', 'appliance kassette'], 'dst': ['DNS server', 'Serveur DNS'],
     'service': ['Name resolution (NTP server names)', 'Résolution de noms (noms des serveurs NTP)'],
     'change': ['Web interface, System > network: DNS (static mode), or DHCP',
                'Interface web, Système > réseau : DNS (mode fixe), ou DHCP']},
    {'id': 'ntp', 'port': '123', 'proto': 'UDP', 'dir': 'out', 'required': False, 'encrypted': False,
     'src': ['kassette appliance', 'appliance kassette'], 'dst': ['NTP server', 'Serveur NTP'],
     'service': ['Time synchronisation (chrony; default 2.debian.pool.ntp.org) — TOTP codes need the right time',
                 "Synchronisation de l'heure (chrony ; par défaut 2.debian.pool.ntp.org) — les codes TOTP exigent l'heure juste"],
     'change': ['Web interface, System: NTP servers', 'Interface web, Système : serveurs NTP']},
    {'id': 'dhcp', 'port': '68 → 67', 'proto': 'UDP', 'dir': 'out', 'required': False, 'encrypted': False,
     'src': ['kassette appliance', 'appliance kassette'], 'dst': ['DHCP server', 'Serveur DHCP'],
     'service': ['IPv4 address by DHCP (default of the OVA; client 68, server 67)',
                 "Adresse IPv4 par DHCP (défaut de l'OVA ; client 68, serveur 67)"],
     'change': ['Web interface, System > network: static mode', 'Interface web, Système > réseau : mode fixe']},
    {'id': 'dhcpv6', 'port': '546 → 547', 'proto': 'UDP', 'dir': 'out', 'required': False, 'encrypted': False,
     'src': ['kassette appliance', 'appliance kassette'], 'dst': ['DHCPv6 server', 'Serveur DHCPv6'],
     'service': ['IPv6 address by DHCPv6, if the network offers it', "Adresse IPv6 par DHCPv6, si le réseau l'offre"],
     'change': ['Web interface, System > network: static mode', 'Interface web, Système > réseau : mode fixe']},
    {'id': 'https-out', 'port': '443', 'proto': 'TCP', 'dir': 'out', 'required': False, 'encrypted': True,
     'src': ['kassette appliance', 'appliance kassette'],
     'dst': ['Keycloak, update source (GitHub, GitLab, HTTP server), Microsoft identity platform',
             'Keycloak, source des mises à jour (GitHub, GitLab, serveur HTTP), plateforme d\'identité Microsoft'],
     'service': ['Keycloak (OIDC) sign-in, update check and download (on request), OAuth 2.0 tokens for e-mail alerts',
                 'Connexion Keycloak (OIDC), vérification et téléchargement des mises à jour (sur demande), jetons OAuth 2.0 des alertes'],
     'change': ['Web interface, Administration > Access & security / Updates / Alerts',
                'Interface web, Administration > Accès & sécurité / Mises à jour / Alertes']},
    {'id': 'ldaps', 'port': '636', 'proto': 'TCP', 'dir': 'out', 'required': False, 'encrypted': True,
     'src': ['kassette appliance', 'appliance kassette'], 'dst': ['Active Directory domain controllers',
                                                             'Contrôleurs de domaine Active Directory'],
     'service': ['Active Directory sign-in (LDAPS)', 'Connexion Active Directory (LDAPS)'],
     'change': ['Web interface, Administration > Access & security > Active Directory (servers ldaps://host:port)',
                'Interface web, Administration > Accès & sécurité > Active Directory (serveurs ldaps://hôte:port)']},
    {'id': 'smtp', 'port': '25 / 465 / 587', 'proto': 'TCP', 'dir': 'out', 'required': False, 'encrypted': True,
     'src': ['kassette appliance', 'appliance kassette'], 'dst': ['Mail server (relay, Gmail, Microsoft 365)',
                                                             "Serveur d'envoi (relais, Gmail, Microsoft 365)"],
     'service': ['E-mail alerts and scheduled report (STARTTLS or TLS; 25 without encryption only towards a relay)',
                 'Alertes par e-mail et rapport programmé (STARTTLS ou TLS ; 25 sans chiffrement seulement vers un relais)'],
     'change': ['Web interface, Administration > Alerts', 'Interface web, Administration > Alertes']},
    {'id': 'syslog', 'port': '514 / 6514', 'proto': 'UDP+TCP', 'dir': 'out', 'required': False, 'encrypted': False,
     'src': ['kassette appliance', 'appliance kassette'], 'dst': ['Syslog server', 'Serveur syslog'],
     'service': ['Log forwarding (RFC 5424): 514 UDP or TCP, 6514 TCP with TLS',
                 'Envoi des journaux (RFC 5424) : 514 UDP ou TCP, 6514 TCP avec TLS'],
     'change': ['Web interface, Administration > Logs', 'Interface web, Administration > Journaux']},
]

# ce qui n'ouvre aucun port vers l'extérieur (affiché sous le tableau)
NOTES: list[list[str]] = [
    ['ICMP and ICMPv6 (ping, path MTU) are accepted.', 'ICMP et ICMPv6 (ping, MTU du chemin) sont acceptés.'],
    ['Updates are checked only on request (Administration > Updates); automatic APT updates are disabled.',
     'Les mises à jour ne sont vérifiées que sur demande (Administration > Mises à jour) ; les mises à jour APT '
     'automatiques sont désactivées.'],
    ['Local only, not reachable from the network: kassette-agent (Unix socket /run/kassette/agent.sock), '
     'chronyd control port 323/UDP on 127.0.0.1 and ::1.',
     'Locaux seulement, injoignables depuis le réseau : kassette-agent (socket Unix /run/kassette/agent.sock), '
     'port de contrôle de chronyd 323/UDP sur 127.0.0.1 et ::1.'],
    ['Everything else is dropped by the nftables firewall of the appliance (policy drop).',
     "Tout le reste est refusé par le pare-feu nftables de l'appliance (politique drop)."],
]


def inbound_tcp() -> set[int]:
    return {int(f['port']) for f in FLOWS if f['dir'] == 'in' and f['proto'] == 'TCP'}


def nftables_rules(admin_net: str = '192.0.2.0/24', backup_net: str = '198.51.100.0/24') -> str:
    """Règles nftables d'exemple pour un pare-feu placé devant l'appliance (zones administration et sauvegarde)."""
    return f"""# kassette — example nftables rules for a firewall between the zones and the appliance
# administration: {admin_net} · backup: {backup_net} · appliance: $KASSETTE
define KASSETTE = 192.0.2.20
table inet kassette_zones {{
  chain forward {{
    type filter hook forward priority 0; policy drop;
    ct state established,related accept
    ip saddr {admin_net} ip daddr $KASSETTE tcp dport {{ 443, 22 }} accept   # web interface, SSH (optional)
    ip saddr {backup_net} ip daddr $KASSETTE tcp dport 3260 accept         # iSCSI
    ip saddr $KASSETTE udp dport {{ 53, 123 }} accept                       # DNS, NTP
    ip saddr $KASSETTE tcp dport 53 accept                                  # DNS (long answers)
  }}
}}
"""


def windows_rules(appliance: str = '192.0.2.20') -> str:
    """Règle du pare-feu Windows du serveur de sauvegarde (Veeam) : le trafic sortant est autorisé par défaut ;
    la règle est utile si le profil bloque les sorties."""
    return (f"New-NetFirewallRule -DisplayName 'kassette iSCSI' -Direction Outbound -Protocol TCP "
            f"-RemoteAddress {appliance} -RemotePort 3260 -Action Allow\n")
