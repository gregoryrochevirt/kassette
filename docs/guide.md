# Guide de kassette 0.1

kassette est une bandothèque virtuelle LTO livrée en appliance (OVA Debian 13). Chaque bibliothèque est une cible
iSCSI : un changeur (LUN 0) et ses lecteurs (LUN 1 à n), réservés aux initiateurs déclarés, avec CHAP. Le moteur SCSI
est mhVTL 1.8.0 (backend TCMU, sans module noyau hors arbre).

Sommaire : 1. Déploiement · 2. Première connexion · 3. Bibliothèques · 4. Porte d'import / export · 5. Journal des
commandes · 6. Fichier de configuration · 7. Système et sécurité · 8. Clients (Linux, Bareos, Windows, Veeam) ·
9. Architecture · 10. Limites de la version 0.1 · 11. Construction.

## 1. Déploiement

1. Importer `kassette-<version>.ova` dans vSphere (Déployer un modèle OVF). La VM a deux disques :
   - disque 1 (16 Go) : système ;
   - disque 2 (100 Go, provisionnement fin) : cartouches. Il peut être agrandi ou remplacé avant le premier démarrage ;
     tout disque vierge supplémentaire est formaté en ext4 (étiquette `kassette-data`) au premier démarrage et monté sur
     `/var/lib/kassette/cartridges`. Sans second disque, les cartouches restent sur le disque système.
2. Propriétés OVF facultatives :
   - `kassette.config` : fichier de configuration complet (YAML, ou `base64:` suivi du fichier encodé) ;
   - `kassette.passphrase` : phrase de passe des secrets chiffrés du fichier.
   Sans propriété, l'appliance démarre en DHCP avec le nom `kassette`. Le fichier peut aussi être fourni par la
   propriété guestinfo `kassette.config` (vSphere) ou déposé dans `/boot/kassette-config.yaml`. Le résultat de sa
   lecture (source, appliqué ou erreur) est affiché sur la page de connexion ; un fichier qui
   fournit le compte administrateur termine l'installation (pas de code d'installation). Au premier démarrage, les
   bibliothèques du fichier sont prêtes quelques secondes après l'apparition de l'interface (mesuré : 2 s, interface
   26 s après la mise sous tension) : leurs démons sont mis en file pendant la lecture du fichier et démarrent avant
   l'export iSCSI ; tant qu'ils démarrent, la vue du robot affiche « Démarrage de la bibliothèque… » avec une barre de
   progression. `tools/measure-firstboot.py URL ID` refait la mesure.
3. Démarrer la VM. La console affiche l'adresse de l'interface et un **code d'installation** :

```
  kassette — virtual LTO tape library

  Web interface: https://192.0.2.20/   (ens192)
  Setup code:    D0C0-2877-364D
```

L'adresse affichée suit la carte réseau (mise à jour à chaque bail DHCP). Les clés SSH de l'hôte sont générées au
premier démarrage (elles ne sont pas dans l'OVA, chaque appliance a les siennes).

Ports ouverts : 443 (interface), 3260 (iSCSI), 22 (SSH ; aucun compte n'est ouvert dans l'OVA). Tout le reste est
refusé par le pare-feu nftables de l'appliance.

## 2. Première connexion

1. Ouvrir `https://<adresse>/` (certificat autosigné généré au premier démarrage, propre à chaque copie).
2. Saisir le code d'installation, l'identifiant (`kassette-admin` par défaut) et un mot de passe de 12 caractères au
   moins.
3. Scanner le QR code avec une application TOTP (ou saisir le secret affiché), entrer le code : le compte est créé.

Si le fichier de configuration fourni au premier démarrage contient déjà le compte (empreinte du mot de passe), la
console l'indique et l'interface demande ce mot de passe puis l'enrôlement TOTP.

Les actions sensibles (supprimer, afficher les secrets CHAP, appliquer un fichier, réseau, alimentation) redemandent un
code TOTP. Session : 8 h ; 8 échecs de connexion en 5 minutes bloquent temporairement l'adresse.

Langue et thème, en haut à droite de toutes les pages (connexion et assistant de premier démarrage compris) :

- Langue : EN / FR. À la première ouverture, langue du navigateur ; le choix est ensuite mémorisé dans le navigateur.
  Les messages d'erreur de l'API suivent la langue choisie (en-tête `X-Kassette-Lang`, sinon `Accept-Language`).
- Thème : Auto (système), Clair ou Sombre, mémorisé dans le navigateur. En Auto, le thème suit le réglage du système
  (`prefers-color-scheme`) et change en direct quand le système bascule. Le thème est posé avant le premier affichage
  (script `theme.js` chargé dans l'en-tête de la page) : pas d'éclair blanc à l'ouverture.

La page autonome des schémas (`docs/kassette-schemas.html`) a les mêmes sélecteurs de langue et de thème.

## 3. Bibliothèques

**Nouvelle bibliothèque** (tableau de bord ou onglet Bibliothèques) :

| Champ | Valeurs | Effet |
|---|---|---|
| Nom | minuscules, chiffres, tiret | nom de la cible : `<nom de base>.<nom>` |
| Profil | IBM TS3500 (03584L32) ou changeur générique | identité SCSI du changeur ; lecteurs IBM ULT3580 dans les deux cas |
| Génération | LTO-5 à LTO-10 | modèle des lecteurs (ULT3580-TD5 à TDA), suffixe des codes-barres |
| Lecteurs | 1 à 8 | LUN 1 à n |
| Emplacements | 4 à 500 | — |
| Places de la porte | 1 à 16 | éléments d'import / export |
| Capacité des cartouches | Mo, au plus la capacité native | taille maximale d'une cartouche |
| Compression | zstd, lz4, lzo, zlib, désactivée | compression des blocs par mhVTL |
| Codes-barres | préfixe (1 à 5 lettres), premier numéro, nombre | cartouches de données créées dans les premiers emplacements |
| Cartouches de nettoyage | 0 à 10 | `CLN001CU`… dans les derniers emplacements |
| Initiateurs iSCSI | IQN, nom CHAP (automatique sinon), CHAP oui / non | liste d'accès de la cible |

Suffixes : LTO-5 `L5`, LTO-6 `L6`, LTO-7 `L7`, LTO-8 `L8`, LTO-9 `L9`, LTO-10 `LA` ; WORM `LV`, `LW`, `LX`, `LY`, `LZ`,
`LH`. Un code-barres fait 8 caractères (`KAS001L9`).

À la création, les secrets CHAP générés (16 caractères) s'affichent une fois ; ils se réaffichent ensuite avec un code
TOTP (« Afficher les secrets CHAP »). Une bibliothèque sans initiateur n'est pas exportée.

**Page d'une bibliothèque** :
- vue du robot : lecteurs (voyant allumé si une cartouche est chargée, code-barres), bras robotisé, emplacements,
  porte ; rafraîchie toutes les 3 secondes, les déplacements sont animés ; la légende montre un vrai code-barres de
  la bibliothèque par type de cartouche présent (données, WORM, nettoyage ; un par préfixe) ; pendant le démarrage
  d'une bibliothèque, la vue affiche « Démarrage de la bibliothèque… » avec une barre de progression (démons actifs
  sur attendus, puis export iSCSI) ;
- identité (numéros de série du changeur et des lecteurs, uniques par appliance) ;
- export iSCSI : cible, LUN, initiateurs et état de leur session ;
- schéma de la bibliothèque et de l'export avec les valeurs réelles ;
- cartouches : emplacement réel (emplacement, lecteur, porte, hors bibliothèque), place occupée sur disque.

**Modifier** (lecteurs, emplacements, porte, compression, initiateurs) et **Ajouter des cartouches** redémarrent la
bibliothèque : refusé tant qu'un initiateur est connecté, sauf case « Redémarrer même si un initiateur est connecté ».
Les cartouches chargées retournent dans leur emplacement d'origine. Changer seulement les initiateurs ou les secrets
CHAP recharge l'export sans redémarrer la bibliothèque. Créer une nouvelle bibliothèque ne démarre que ses propres
démons et ajoute sa cible iSCSI : les autres bibliothèques et leurs sessions continuent sans coupure.

**Supprimer** une bibliothèque (nom + TOTP) détruit la cible et toutes ses cartouches. Supprimer une cartouche
détruit ses données.

## 4. Porte d'import / export

Pour ajouter ou retirer une cartouche sans arrêter la bibliothèque :

- **Insérer par la porte** : choisir un code-barres et un type ; kassette ouvre la porte, y dépose la cartouche
  (créée si elle n'existe pas) et la referme. Le logiciel de sauvegarde l'importe ensuite dans un emplacement
  (Bareos : `import`, Veeam : inventaire / import des bandes de la porte).
- **Retirer de la porte** : le logiciel de sauvegarde a sorti une cartouche vers la porte (Bareos : `export`, Veeam :
  « Eject » / export) ; kassette vide la porte (une cartouche ou toutes). La cartouche reste dans la liste, « hors
  bibliothèque », avec ses données, et peut être réinsérée.

Essai réel (bibliothèque LTO-9, client Bareos) : `KAS050L9` insérée dans la porte depuis l'interface → `import
srcslots=25 dstslots=11` et `label barcodes` dans Bareos → `export srcslots=11 dstslots=25` → retrait depuis
l'interface ; `mtx status` côté client montre chaque étape.

## 5. Journal des commandes

L'onglet présente le journal des démons mhVTL (`vtllibrary@<id>`, `vtltape@<id>`), du gestionnaire TCMU, de
`mhvtl-fabrics` et du moteur kassette : chaque CDB SCSI reçu, décodé par mhVTL (`READ ELEMENT STATUS`, `MOVE
MEDIUM`, `LOAD/UNLOAD`, `WRITE`, `READ`…), les codes de sens renvoyés (`Key/ASC/ASCQ`), les chargements.

- filtre texte ;
- « Commandes SCSI et mouvements seulement » ;
- « Masquer les lectures d'inventaire de kassette » : la vue du robot interroge le changeur par `mtx status` sur le
  bouclage local de l'appliance ; ces commandes sont retirées du journal d'après leurs fenêtres horaires. Une commande
  d'un client reçue dans la même fenêtre (quelques dixièmes de seconde) est aussi masquée : décocher pour tout voir.

## 6. Fichier de configuration

Un seul fichier YAML ou JSON décrit toute l'appliance : système (nom, fuseau, NTP), réseau, administrateur (empreinte
scrypt du mot de passe), export iSCSI (portails, réseaux autorisés, nom de base), bibliothèques, lecteurs, cartouches
avec codes-barres et emplacements, initiateurs.

- Format : `format: kassette-config`, `version: 1`. Schéma JSON : [`kassette-config.schema.json`](kassette-config.schema.json)
  (généré depuis le modèle de validation par `tools/config-schema.py`, aussi servi par `/api/config/file/schema`).
- Exemple complet commenté : [`exemples/kassette-config-exemple.yaml`](exemples/kassette-config-exemple.yaml)
  (phrase de passe de l'exemple : `exemple-phrase-de-passe`).
- Secrets (TOTP de l'administrateur, secrets CHAP) : absents du fichier, ou chiffrés avec une phrase de passe
  (12 caractères au moins) : scrypt (N = 2^15, r = 8, p = 1) puis AES-256-GCM, données associées
  `kassette-config-file-1`.

Onglet **Configuration** :
1. **Exporter** : format, commentaire, phrase de passe facultative ; le fichier est téléchargé.
2. **Importer** : coller ou choisir un fichier, phrase de passe si besoin, **Aperçu** : sections modifiées et détail par
   bibliothèque (ajoutée, supprimée, forme changée, cartouches ajoutées / retirées).
3. Cocher les sections à appliquer (réseau et administrateur décochés par défaut), code TOTP, **Appliquer**. Les
   bibliothèques dont la forme change redémarrent (même règle que la modification depuis l'interface).

API : `POST /api/config/file/export`, `POST /api/config/file/preview`, `POST /api/config/file/apply`. Chaque export
et chaque application sont inscrits au journal d'audit.

Au premier démarrage, le fichier est lu depuis la propriété OVF / guestinfo `kassette.config`, ou depuis
`/etc/kassette/install-config.yaml` ; il est appliqué sans confirmation (personne n'est encore connecté), puis
effacé. Le compte rendu est gardé dans `/var/lib/kassette/config-firstboot.json`.

## 7. Système et sécurité

Onglet **Système** : nom d'hôte, fuseau, NTP, réseau (DHCP ou adresse fixe, appliqué seulement si la case est cochée),
portails iSCSI, réseaux sources autorisés (filtre nftables de `mhvtl-fabrics`), nom de base des cibles ; redémarrage et
arrêt ; journal d'audit.

- `kassette-api` (interface et API) tourne sous l'utilisateur non privilégié `kassette`, avec seulement la capacité
  d'ouvrir le port 443, système de fichiers en lecture seule sauf `/var/lib/kassette`.
- `kassette-agent` (root) n'écoute que sur `/run/kassette/agent.sock` (0660 root:kassette), vérifie l'identité du
  processus appelant (SO_PEERCRED) et n'exécute qu'une liste fermée d'opérations ; les commandes sont lancées sans
  shell, arguments validés.
- Journal d'audit : `/var/lib/kassette/audit.jsonl`, chaque entrée porte l'empreinte SHA-256 de la précédente (chaîne
  vérifiée dans l'onglet Système) ; copie dans syslog (`kassette-audit`).
- En-têtes HTTP : CSP sans script ni style en ligne, HSTS, `no-store` sur l'API.
- Console : `kassette-ctl reset-admin` (root) efface le compte administrateur ; un nouveau code d'installation
  s'affiche. Dans l'OVA, aucun compte n'a de mot de passe : l'accès root à la console passe par le mode de secours de
  GRUB.

## 7bis. Ports et À propos

La page **Ports** liste tous les flux réseau de l'appliance (source → destination, port, TCP/UDP, sens, service,
obligatoire ou non, chiffré ou non, où le changer), trois schémas de déploiement (même réseau ; réseau de sauvegarde
iSCSI dédié ; pare-feu entre zone d'administration et zone de sauvegarde) et des règles de pare-feu prêtes à copier
(nftables de l'appliance, nftables entre zones, pare-feu Windows du serveur Veeam). Le même contenu est dans
[`ports.md`](ports.md) et dans la page autonome [`kassette-ports.html`](kassette-ports.html), générés par
`tools/docs/ports.py` depuis `kassette/ports.py`.

En entrée : 443/TCP (interface, TLS), 3260/TCP (iSCSI, CHAP, données non chiffrées), 22/TCP (SSH, facultatif).
En sortie : DNS 53/UDP+TCP, NTP 123/UDP, DHCP 68→67/UDP et DHCPv6 546→547/UDP en mode DHCP. Aucune connexion de mise
à jour.

La page **À propos** (bouton en haut à droite, accessible sans connexion) donne la version du paquet et de l'OVA
(date de scellement), les auteurs (Gregory Roche et Claude Code), la licence AGPL-3.0-or-later (texte servi à
`/LICENSE`), le lien de téléchargement du code source de la version en service (`/source/kassette-<version>.tar.gz`,
article 13 de l'AGPL), le moteur mhVTL (GPL-2.0, source dans `/usr/share/kassette/sources/`) et la devise :

> *L'intelligence artificielle est formidable, ne lui faites pas confiance.*
> kassette a été écrit avec l'aide d'une IA : malgré tous ses talents, elle se trompe parfois, exactement comme les
> humains. Vérifiez vos sauvegardes 😊

## 8. Clients

### 8.1 Linux (open-iscsi, mtx, mt, sg3_utils)

```
iscsiadm -m discovery -t st -p <appliance>
iscsiadm -m node -T <cible> -o update -n node.session.auth.authmethod -v CHAP
iscsiadm -m node -T <cible> -o update -n node.session.auth.username -v <nom CHAP>
iscsiadm -m node -T <cible> -o update -n node.session.auth.password -v <secret>
iscsiadm -m node -T <cible> -o update -n node.startup -v automatic
iscsiadm -m node -T <cible> -l
lsscsi -g                     # mediumx IBM 03584L32, tape IBM ULT3580-TD9
mtx -f /dev/sch0 status       # lecteurs, emplacements, porte (IMPORT/EXPORT)
```

Utiliser les chemins stables de `/dev/tape/by-id/` : `scsi-1IBM_03584L32_<série>L0_0400-changer` pour le changeur,
`scsi-0<série>D<n>-nst` pour le lecteur n (la numérotation `/dev/nstX` dépend de l'ordre de détection).

### 8.2 Bareos

Essai réel : Bareos 26 (dépôt communautaire `download.bareos.org`), Debian 13, bibliothèque créée dans l'interface
(IBM, LTO-9, 2 lecteurs, 24 emplacements, porte 4, 10 cartouches + 1 de nettoyage).

Stockage (bareos-sd) :

```
Autochanger {
  Name = kassette-autochanger
  Device = kassette-drive-0, kassette-drive-1
  Changer Device = /dev/tape/by-id/scsi-1IBM_03584L32_<série>L0_0400-changer
  Changer Command = "/usr/lib/bareos/scripts/mtx-changer %c %o %S %a %d"
}
Device {
  Name = kassette-drive-0
  Drive Index = 0
  Media Type = LTO9
  Device Type = Tape
  Archive Device = /dev/tape/by-id/scsi-0<série>D1-nst
  Autochanger = yes
  Automatic Mount = yes
  Always Open = yes
  Removable Media = yes
  Random Access = no
  AutoSelect = yes
  Maximum Block Size = 262144
}
```

(`Device Type = Tape` est nécessaire avec `Maximum Block Size`.) Directeur : un `Storage` `Auto Changer = yes`, un
`Pool` avec `Cleaning Prefix = "CLN"`, et un job dont `Pool`, `Full/Incremental/Differential Backup Pool` pointent sur
ce pool.

Résultats :
- `update slots` puis `label barcodes` : 10 volumes étiquetés, `CLN001CU` reconnue comme cartouche de nettoyage ;
- sauvegarde complète : `Backup OK`, 2 494 fichiers, 344,2 Mo sur `KAS002L9`, environ 25 Mo/s ;
- restauration : 2 494 fichiers ; empreintes SHA-256 des 2 032 fichiers réguliers identiques à l'original ;
- import / export par la porte (section 4).

Les lignes `Read error ... Input/output error` affichées par `label` sur une cartouche neuve sont normales : lecture
d'une bande vierge (`BLANK CHECK`).

### 8.3 Windows et Veeam Backup & Replication

Essai sur Windows Server 2025 (fr-FR) avec Veeam Backup & Replication 13.0.2 Community Edition, contre une appliance
déployée depuis l'OVA.

1. Dans kassette : bibliothèque (IBM, LTO-8, 1 lecteur, 12 emplacements, cartouches VEE001L8-VEE006L8) avec
   l'initiateur Windows (`iqn.1991-05.com.microsoft:<nom>`, affiché dans **Initiateur iSCSI** > **Configuration**)
   et CHAP.
2. Windows, **Initiateur iSCSI** : portail = adresse de l'appliance, cible `…:kassette.<bibliothèque>`, **Connexion**
   > **Avancé** > **Activer l'ouverture de session CHAP** (nom et secret affichés par **Afficher les secrets CHAP**),
   connexion persistante. Équivalent PowerShell :

```powershell
New-IscsiTargetPortal -TargetPortalAddress 192.0.2.20
Connect-IscsiTarget -NodeAddress iqn.2003-01.org.linux-iscsi.kassette:kassette.veeam `
  -AuthenticationType ONEWAYCHAP -ChapUsername <nom> -ChapSecret <secret> -IsPersistent $true
```

3. Gestionnaire de périphériques : « Unknown Medium Changer » (`mchgr.inf`) et « IBM ULT3580-TD8 SCSI Sequential
   Device » (`tape.inf`), pilotes Microsoft fournis avec Windows ; aucun pilote constructeur n'a été nécessaire.
4. Veeam (essai mené en PowerShell, mêmes opérations que dans la console, vue **Tape Infrastructure**) : serveur de
   bandes = serveur de sauvegarde lui-même (`Add-VBRTapeServer`), bibliothèque « IBM 03584L32 » en ligne avec son
   lecteur (`Get-VBRTapeLibrary`), inventaire (`Start-VBRTapeInventory`), pool de médias avec les cartouches
   (`Add-VBRTapeMediaPool`), tâche de fichiers vers bande (`New-VBRFileToTapeObject`, `Add-VBRFileToTapeJob`,
   `Start-VBRJob`), restauration dans un autre dossier depuis le catalogue des bandes (`Find-VBRTapeCatalogItem`,
   `Start-VBRTapeFileRestore -Server -Path -PreserveFolderHierarchy`).

Résultat : bibliothèque en ligne, inventaire réussi (6 cartouches), sauvegarde complète de 1 044 fichiers
(226,8 Mo) en 74 s puis incrémentale en 24 s sur VEE001L8, restauration des 1 044 fichiers dans un autre dossier en
78 s, empreintes SHA-256 toutes identiques. Script de l'essai (PowerShell 7, module Veeam 13) :
`tools/win/veeam-tape-test.ps1`.

Notes :
- le module PowerShell de Veeam 13 exige PowerShell 7 (`pwsh.exe`) ;
- une sauvegarde de fichiers vers bande demande que le serveur Windows soit déclaré comme serveur de fichiers
  (`Add-VBRNASFileServer -Server <serveur> -CacheRepository <dépôt>`) ;
- la documentation Veeam recommande les pilotes constructeur pour les lecteurs ; ceux de Windows ont suffi ici. Un
  serveur de bandes Linux (Debian) reste possible : Veeam y utilise les pilotes `st` / `sg` du noyau.

## 9. Architecture

Schémas (SVG générés par `tools/docs/schemas.py`, page autonome FR / EN, clair / sombre) :
[`kassette-schemas.html`](kassette-schemas.html), [`schemas/architecture.svg`](schemas/architecture.svg),
[`schemas/bibliotheque.svg`](schemas/bibliotheque.svg). Le tableau de bord et la page d'une bibliothèque affichent les
mêmes schémas avec les valeurs réelles.

| Élément | Rôle |
|---|---|
| `kassette-api` | FastAPI + interface (HTML / CSS / JS sans dépendance), HTTPS 443 |
| `kassette-agent` | moteur root : génère `device.conf`, `library_contents.<id>`, `fabrics.conf`, crée les cartouches (`mktape`), pilote la porte (`vtlcmd`), lit l'inventaire (`mtx` sur `tcm_loop`), l'état de l'export (`mhvtl-fabrics status`) et le journal |
| `kassette-firstboot` | disque des cartouches, certificat, fichier de configuration du premier démarrage, code d'installation |
| `kassette-firewall` | nftables : 22, 443, 3260 |
| mhVTL | `vtllibrary@<id>` (changeur), `vtltape@<id>` (lecteurs), `mhvtl-tcmu-handler`, `mhvtl-fabrics` (cibles LIO, ACL, CHAP) |

Correspondances : bibliothèque d'identifiant `10` → changeur mhVTL `10`, lecteurs `11` à `18` ; cible iSCSI
`<base>.<nom>` ; série du changeur `KS<4 hex de machine-id><n>L0`, lecteur `…D<n>`. Données d'état :
`/var/lib/kassette/config.json` (configuration sans secrets), `secrets.json` (0600), `audit.jsonl`, `tls/`.

## 10. Limites de la version 0.1

- Profils de changeur : IBM 03584L32 et générique ; lecteurs IBM seulement (profils HPE et STK : phase 2).
- Pas de coffre virtuel, de statistiques, d'injection de pannes, de délais mécaniques ni de LTFS (phases 2 à 4).
- Pas d'OIDC ni de jetons d'API ; un seul compte administrateur.
- Pas de mise à jour en ligne : nouvelle version = nouveau paquet ou nouvelle OVA (le fichier de configuration
  transporte la configuration).
- Une bibliothèque redémarre quand sa forme change ou quand des cartouches sont ajoutées hors porte (la création d'une
  autre bibliothèque ne la redémarre pas).

## 11. Construction

Voir le README (anglais). En résumé : `packaging/build-deb.sh`, paquets mhVTL construits par `dpkg-buildpackage`
depuis le dépôt amont (archive source copiée dans `build/sources/`), `iso/build-iso.sh --profile kassette`,
installation dans une VM à deux disques, `kassette-ctl seal --poweroff` (à la console, ou depuis SSH par
`systemd-run kassette-ctl seal --poweroff` : le scellement coupe le réseau), export OVA depuis l'hyperviseur, puis
`tools/ova-zerofree.py <exportée.ova> dist/kassette-<version>.ova` : hors ligne et sans root, les blocs libres de
`/boot` et du LV root (blocs réservés compris) et le swap sont remis à zéro (journaux et baux effacés illisibles),
`e2fsck -fn`, disque reconverti en VMDK streamOptimized, OVF et manifeste mis à jour.
Tests : `python3 -m pytest tests/unit` (modèle, générateurs mhVTL, fichier de configuration aller-retour avec et sans
secrets chiffrés, TOTP RFC 6238, analyse de `mtx status`, traductions).

Traductions : `python3 tools/i18n-check.py` (lancé aussi par les tests) vérifie que chaque clé de l'interface existe en
anglais et en français avec les mêmes paramètres, qu'aucune clé n'est inutilisée, qu'aucun texte n'est écrit en dur
dans `app.js`, `robot.js` ou `index.html` (exceptions techniques : `tools/i18n-allow.json`), que chaque texte des
schémas générés porte `data-fr` et `data-en`, et que chaque message d'erreur du code Python a sa traduction française
dans `kassette/messages.py`. Contrôle dans un vrai navigateur (thème posé avant l'affichage, suivi du système en
direct, choix mémorisés, erreur de l'API en français) : `tools/ui.py theme-check https://<appliance>`.
