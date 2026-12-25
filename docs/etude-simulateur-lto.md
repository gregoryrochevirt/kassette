# kassette : étude d'une bandothèque virtuelle LTO en appliance

Version de l'étude : 2026-12-25. Statut : étude préalable, aucun code.

**kassette** (nom de travail) est une appliance livrée en OVA qui simule des lecteurs et des bibliothèques de bandes
LTO (VTL, *Virtual Tape Library*). Elle est administrée par une interface web HTTPS et se présente, sur le réseau, comme
une vraie bibliothèque iSCSI : un changeur de médias (robot) et des lecteurs de bandes. Les logiciels de sauvegarde
(kastel, Veeam Backup & Replication, Commvault, Bacula, Bareos…) la pilotent avec leurs pilotes et leurs commandes
habituels, sans savoir qu'il n'y a ni robot ni bande.

Usages visés :
- **cible de test et de qualification** des flux bande d'un logiciel de sauvegarde, sans matériel ;
- **formation** aux procédures bande (inventaire, import / export, coffre, rotation, nettoyage, pannes) ;
- **cible de production légère** pour un logiciel qui impose un protocole bande, en gardant en tête que la VTL reste un
  disque (pas d'air gap physique).

Convention de citation : chaque fait sourcé est suivi d'un renvoi `[S1]`, `[S2]`… vers la section 9. La section 8
liste ce qui n'a pas pu être vérifié. Les chiffres et noms de modèles sont ceux des sources à la date de l'étude.

---

## Sommaire

1. Ce qui existe
2. Comment fonctionne une VTL
3. Compatibilité avec les logiciels de sauvegarde et les systèmes
4. Proposition d'appliance
5. Idées : reprises et nouvelles
6. Découpage en phases
7. Risques et décisions à prendre
8. Ce qui n'a pas pu être vérifié
9. Sources

---

## 1. Ce qui existe

### 1.1 Synthèse

| Produit | Nature | Protocoles exposés | Interface | Licence | État |
|---|---|---|---|---|---|
| **mhVTL** | Logiciel libre Linux : démons utilisateur + module noyau ou backend LIO/TCMU | SCSI local (pseudo-HBA), iSCSI par LIO avec le backend TCMU (expérimental) | Ligne de commande (`vtlcmd`, `mktape`, fichiers de configuration) ; ancienne interface web PHP séparée | GPL-2.0 | Très actif (commits jusqu'au 2026-12-22) [S1][S2][S3] |
| **QUADStor VTL** | Logiciel Linux (RHEL, Debian, SLES) | FC, iSCSI, InfiniBand, SCSI local | Navigateur web | Abonnement (non publié en clair) | Site à jour, pas de date de version lue [S7][S8] |
| **StarWind VTL** | Logiciel (Windows, ISO Linux) ou appliance matérielle | iSCSI, FC | Web (version payante), console en lecture seule pour la gratuite selon l'éditeur | Commerciale, édition gratuite limitée | Validé « Veeam Ready » v11 et v12 [S9][S10] |
| **FalconStor StorSafe VTL** | Logiciel sur serveurs standard ou cloud | FC, iSCSI (et NDMP, NFS, SMB, OST) | Console éditeur | Commerciale | Datasheet de 2025 [S11][S12] |
| **HPE StoreOnce (mode VTL)** | Appliance de déduplication | FC, iSCSI | Web StoreOnce | Commerciale | Émulations validées par IBM avec StoreOnce 5.2.0 [S13] |
| **Dell PowerProtect DD (ex-Data Domain) en VTL** | Appliance de déduplication | FC | Console DD | Commerciale | Documentation d'intégration Commvault [S14] |
| **AWS Storage Gateway, Tape Gateway** | Appliance virtuelle + stockage S3 / Glacier | iSCSI | Console AWS | Service payant à l'usage | Actif [S15][S16] |
| **Commvault VTL 2.0** | VTL de l'éditeur | FC, iSCSI | Console Commvault | Commerciale | Marquée « Deprecated » dans la documentation 11.46 [S17] |

### 1.2 mhVTL

**Ce que c'est.** mhVTL (Mark Harvey) est une bibliothèque de bandes virtuelle pour Linux. Le README la décrit comme
un module noyau qui joue le rôle de pseudo-HBA (« a stripped down scsi_debug kernel module ») et des démons en espace
utilisateur qui répondent aux commandes SCSI [S1]. Un démon `vtllibrary` par changeur, un démon `vtltape` par lecteur,
lancés par des unités systemd (`vtllibrary@.service`, `vtltape@.service`) [S2].

**Ce qui est émulé** (table `tape_drives` de `usr/cmd/vtltape.c`, et `customise_lu()` de `vtllibrary.c`) [S4][S5] :
- lecteurs **IBM ULT3580-TD1 à TD9 et TDA (LTO-10)**, en pleine hauteur (TD) et demi-hauteur (HH) ; **IBM ULTRIUM-TD1
  à TDA** ; **HP Ultrium 1-SCSI à 8-SCSI** (pas de LTO-9 ni LTO-10 côté HP dans la table) ; IBM 3592 J1A, E05, E06,
  E07 ; StorageTek T10000A/B/C, T9840B/C/D ; Sony AIT (SDX) ;
- changeurs **IBM 3584 (TS3500)** et **3573-TL (TS3100/TS3200)**, **StorageTek L700 / L180, L20 / L40 / L80, SL500**,
  **HP MSL** (et autochargeur 1x8 G3) et **HP EML**, **Spectra Logic** (Python, Gator, 215), Overland, Quantum Scalar ;
  fichiers de personnalité dans `usr/pm/` [S5] ;
- non pris en charge : Quantum DLT / SDLT et DDS, faute de guide de programmation SCSI public selon le projet [S6].

**Fonctions relevées dans le code, les pages de manuel et le journal des versions** [S2][S3][S18][S19][S20] :
- **cartouches** : une par code-barres (1 à 12 caractères), créées par `mktape` / `make_vtl_media` avec une densité
  (LTO1 à LTO10…), une taille en Mo, un type `data`, `clean` (nettoyage) ou `WORM` ; chaque cartouche est un dossier de
  trois fichiers `data`, `indx`, `meta` sous `MHVTL_HOME_PATH` ;
- **compression par bloc** zlib, LZO, LZ4 ou Zstandard, au choix à chaud (`vtlcmd … compression ZSTD`) ;
- **chiffrement** AES-256-GCM des blocs (commandes SECURITY PROTOCOL IN/OUT, comme un vrai lecteur LTO) ;
- **WORM** : une cartouche WORM ne redevient jamais une cartouche de données ;
- **LBP** (*Logical Block Protection*, CRC par bloc) pour les émulations LTO, mémoire de cartouche (MAM), pages LOG
  SENSE, TapeAlert ;
- **LTFS** : « A huge patch set to add LTFS support » dans la version 1.8 (2026-03-10), partitions comprises ;
- **porte d'import / export** (MAP) : `open map`, `close map`, `load map <code>`, `empty map`, refus si l'hôte a posé
  PREVENT ALLOW MEDIUM REMOVAL ;
- **pannes simulées** : délais de chargement, déchargement, rembobinage, positionnement ; **injection d'erreurs de
  lecture / écriture** dures ou douces à un octet donné, **données corrompues** (motif 0xdeadbeef), drapeaux TapeAlert
  arbitraires, bibliothèque hors ligne ; les erreurs injectées alimentent les compteurs LOG SENSE (pages 02h, 03h, 17h,
  30h) — fonctions ajoutées entre novembre et décembre 2026 ;
- **backend TCMU (expérimental)** : au lieu du module noyau hors arbre, les démons se présentent par le backstore
  utilisateur de LIO (`target_core_user`) via `mhvtl_tcmu_handler` ; **aucun module hors arbre n'est nécessaire** ;
- **export iSCSI natif** par `mhvtl-fabrics` (fichier `fabrics.conf`) : une cible par bibliothèque, changeur en LUN 0,
  chaque lecteur sur le LUN de son emplacement, ACL par nom d'initiateur, CHAP et CHAP mutuel par initiateur, réseaux
  sources autorisés (table nftables), paramètres iSCSI adaptés à la bande, mode démo (tout initiateur) ;
- **« raw bays »** (en cours, « Phase 2, Stage A ») : une cartouche stockée sur un disque physique formaté, inséré dans
  une baie liée à un emplacement d'import / export ;
- paquets `.deb` construits par le projet (`debian/`, `ci/build-deb.sh`) : `mhvtl`, `mhvtl-dkms`, `mhvtl-tcmu` ;
  **mhVTL n'est pas dans l'archive Debian 13** [S21] ; politiques AppArmor et SELinux fournies.

**Interface.** Aucune interface d'administration moderne : `vtlcmd` (dont le manuel dit lui-même « Needs to be made
user friendly »), fichiers `device.conf` et `library_contents.<id>` à éditer, démon à redémarrer pour relire le contenu
d'une bibliothèque [S18][S22]. Le dossier `webgui/` du dépôt ne contient qu'un `phpinfo()`. L'interface séparée
**mhvtl-gui** (PHP, GPL-2.0, exige `sudo` root pour le serveur web) n'a plus reçu de commit depuis 2024-08 [S23].

**Licence.** GPL-2.0 ; le fichier `COPYING` précise « v2 only » pour le noyau ; la spec RPM utilise GPL-2.0-or-later
(commit du 2026-12-06) [S2][S3].

**À reprendre.** Tout le moteur d'émulation SCSI : c'est le point le plus coûteux à écrire et à faire reconnaître par
les logiciels, et mhVTL l'a déjà, avec LTO-10, LTFS, chiffrement, WORM, injection d'erreurs et un export iSCSI propre.
Manque : l'interface, l'API, le stockage géré, les statistiques, l'appliance.

### 1.3 QUADStor VTL

- Émule des bibliothèques ADIC, HP, IBM et des lecteurs HP, IBM, Quantum ; FC, iSCSI, InfiniBand, SCSI local ;
  jusqu'à 128 VTL, 64 lecteurs par VTL, 60 000 cartouches [S7][S8].
- Déduplication en ligne, réplication vers d'autres VTL, export / import vers bande physique, migration vers S3, Google
  Cloud, Azure, chiffrement, LTFS, pools WORM, protection T10 LBP (certaines fonctions réservées à l'édition
  « Extended ») [S7][S8].
- Administration web ; paquets Debian 10 à 12, RHEL 7 à 9, SLES 15 [S8]. Le tutoriel Proxmox Backup Server montre le
  changeur et chaque lecteur exposés comme cibles iSCSI distinctes (`…quadstor.vtl.<bibliothèque>.drive1`) [S24].
- Licence : abonnement, conditions non lues sur le site officiel (le guide Thomas-Krenn indique un modèle de licence en
  révision) [S25].

**À reprendre.** Pools de cartouches (dont pool WORM), réplication entre VTL, export vers stockage objet, export vers
bande réelle. **À éviter** : une cible iSCSI par lecteur (lourd à connecter sous Windows, chaque cible demande une
session) ; mhVTL regroupe changeur et lecteurs dans une seule cible.

### 1.4 StarWind VTL

- Émulation logicielle propriétaire, sur disque, flash et cloud public ; FC et iSCSI ; web UI ; appliance matérielle
  proposée [S9].
- Validation Veeam Ready (fiche SYS249) : **HPE MSL 8096 émulée**, médias LTO-8, adresses « 1 transport slot, 4 drive
  slots, 3 import/export slots, 96 storage slots », **pilotes Windows HPE** pour le changeur et le lecteur
  (« HPE MSL Tape Libraries and 1/8 G2 Autoloader driver », « HPE LTO Tape Drive driver ») [S10].

**À reprendre.** La leçon de compatibilité : émuler **exactement** un modèle réel et ses plages d'adresses, pour que le
pilote officiel du constructeur s'installe sous Windows et que la validation s'appuie sur une configuration connue.

### 1.5 FalconStor StorSafe VTL

- Jusqu'à 128 VTL, 1 024 lecteurs et 1 000 000 de bandes par nœud selon la FAQ (la datasheet 2025 donne 64 lecteurs
  par VTL et 60 000 cartouches) ; FC, iSCSI ; déduplication en ligne, post-traitement ou « turbo » ; migration vers S3
  / Glacier avec bande « souche » en local ; export simultané de 5 bandes virtuelles vers bande physique ; grappe N+1 à
  4 nœuds actifs [S11][S12].

**À reprendre.** La bande « souche » : la cartouche reste visible dans la bibliothèque alors que ses données ont migré
vers un stockage moins cher, et revient à la demande. La **destruction de bande** (*tape shredding*) pour les
cartouches obsolètes.

### 1.6 HPE StoreOnce et Dell PowerProtect DD en mode VTL

- StoreOnce : émulations **D2DBS** (générique), **MSL G3** (2x24, 4x48, 8x96), **IBM TS3500 (03584L32)**, lecteurs
  Ultrium LTO-2 à LTO-9 ; codes-barres obligatoires côté IBM Storage Protect ; l'émulation se choisit au niveau de la
  bibliothèque [S13].
- PowerProtect DD : détection automatique dans Commvault ; une bibliothèque laissée non configurée à la fermeture de
  l'assistant est supprimée [S14]. Une matrice Oracle Secure Backup cite Data Domain 6.0 émulant L180, TS3500, i2000,
  i6000 avec IBM LTO-1 à LTO-5 [S26].

**À reprendre.** Une émulation « générique » en plus des modèles réels, et le principe de **choisir l'émulation par
bibliothèque** en fonction du logiciel client.

### 1.7 AWS Storage Gateway, Tape Gateway

- Une appliance virtuelle expose en iSCSI un changeur **AWS-Gateway-VTL** ou **STK-L700** et des lecteurs
  **IBM-ULT3580-TD5** ; le type de changeur se change après activation [S15].
- Les bandes éjectées partent dans un **coffre** (S3 Glacier Flexible Retrieval ou Deep Archive) ; pour Veeam et DPM, AWS
  recommande d'installer sous Windows le pilote **Sony TSL-A500C Autoloader** pour le changeur ; pour l'affichage des
  codes-barres dans DPM, le pilote **Sun/StorageTek Library** [S15].
- Tape Gateway documente une procédure de test par logiciel (Veeam, Commvault…) [S16][S27].

**À reprendre.** Le **coffre virtuel** distinct de la bibliothèque (éjecter = archiver), la liste « logiciel →
changeur recommandé » à la création, le guide de test par logiciel.

### 1.8 Commvault VTL 2.0

Documentée comme bibliothèque émulée, FC et iSCSI optionnels, mais marquée « Deprecated » dans la documentation
11.46 [S17]. Signe que l'éditeur ne pousse plus sa propre VTL ; les VTL tierces restent prises en charge (section 3.2).

### 1.9 Autres projets libres utiles

- **tcmu-runner** (Apache-2.0) : démon qui sert les backstores utilisateur de LIO ; dernière version 1.6.0 (2022-10),
  dernier commit 2024-05 ; paquet `tcmu-runner` 1.5.4 dans Debian 13 [S28][S21]. mhVTL n'utilise que `libtcmu`.
- **LTFS** (implémentation de référence, BSD-3-Clause) : actif, version 2.4.9.1 publiée le 2026-11-11 ; **pas de
  paquet Debian 13** [S29][S21].
- **YATM** (BSD-2-Clause) : gestionnaire de bandes avec interface web, actif ; c'est un logiciel côté client (il écrit
  sur des bandes), pas une VTL [S30].

---

## 2. Comment fonctionne une VTL

### 2.1 Les normes T10

Une bibliothèque de bandes, vue de l'hôte, est un ensemble d'unités logiques SCSI :
- le **changeur de médias** (type de périphérique 08h), piloté par le jeu de commandes **SMC** (*SCSI Media Changer
  Commands*), dernière norme publiée **SMC-3, INCITS 484-2012** [S31][S32] ;
- les **lecteurs** (type 01h, périphérique séquentiel), pilotés par **SSC** (*SCSI Stream Commands*), dernière norme
  publiée **SSC-5, INCITS 503-2022** [S31][S32] ;
- les commandes communes **SPC** (INQUIRY, pages VPD, MODE SENSE / SELECT, LOG SENSE, REPORT LUNS, réservations
  persistantes, SECURITY PROTOCOL IN/OUT pour le chiffrement).

Commandes à émuler fidèlement :

| Unité | Commandes clés | Ce que le logiciel en attend |
|---|---|---|
| Changeur (SMC) | READ ELEMENT STATUS, MOVE MEDIUM, INITIALIZE ELEMENT STATUS, MODE SENSE page « Element Address Assignment », PREVENT ALLOW MEDIUM REMOVAL, READ ATTRIBUTE | Inventaire avec codes-barres (« volume tag »), adresses des éléments (bras, emplacements, porte d'import / export, lecteurs), numéro de série des lecteurs (DVCID) pour associer un lecteur à sa position |
| Lecteur (SSC) | READ / WRITE, WRITE FILEMARKS, SPACE, LOCATE, READ POSITION, REWIND, LOAD UNLOAD, ERASE, READ BLOCK LIMITS, REPORT DENSITY SUPPORT | Taille de bloc (Veeam prend 256 Ko si tous les lecteurs l'acceptent [S33]), fin de bande précoce (*early warning*) puis fin de bande, densités acceptées par génération |
| Lecteur (SPC/SSC) | LOG SENSE (TapeAlert, compteurs d'erreurs, usage), MODE SENSE (compression), SECURITY PROTOCOL (chiffrement), READ ATTRIBUTE (MAM) | Alertes « nettoyage requis », « fin de vie », lecture de la puce mémoire (obligatoire pour le WORM chez Veeam [S34]) |

### 2.2 Transport : du SCSI au réseau

Trois façons de présenter ces unités :
1. **Pseudo-HBA noyau** (module `mhvtl.ko`) : les unités apparaissent localement (`/dev/sgN`, `/dev/nstN`) ; pour les
   exporter, il faut ajouter un serveur cible en mode passthrough (LIO pscsi, SCST, STGT) — scripts fournis par
   mhVTL [S2]. Module hors arbre à recompiler à chaque noyau (DKMS).
2. **LIO + TCMU** : le noyau (cible LIO) reçoit les commandes iSCSI et les passe à un programme utilisateur par une zone
   mémoire partagée (boîte aux lettres, anneau de commandes sans verrou, zone de données) via UIO [S35]. Aucun module
   hors arbre. C'est le mode « backend TCMU » de mhVTL, avec `mhvtl-fabrics` pour créer cibles, LUN, ACL et CHAP [S19].
3. **Fibre Channel** : LIO sait jouer la cible FC avec certaines cartes (mode cible QLogic), ce qui demande une carte
   physique dédiée. **Hors sujet pour une OVA** : une VM n'a pas de port FC cible ; le FC ne vaudrait que pour une
   installation sur serveur physique (phase tardive, optionnelle).

**Choix pour kassette : iSCSI par LIO + TCMU.** C'est aussi la voie de Veeam (« Remote connection: iSCSI ») [S33], de
Tape Gateway [S15] et de QUADStor [S24].

### 2.3 Modèles à émuler

Le logiciel de sauvegarde reconnaît une bibliothèque par l'INQUIRY (fabricant, modèle, révision) et, sous Windows,
par le pilote installé. Il faut donc émuler des **modèles réels répandus** et figés, pas un modèle inventé.

| Profil kassette | Changeur émulé | Lecteurs émulés | Pilotes Windows attendus | Pourquoi |
|---|---|---|---|---|
| **IBM** (par défaut) | IBM 3584 / TS3500 (`03584L32`) ou 3573-TL (TS3100 / TS3200) | IBM ULT3580-TD5 à TDA (LTO-5 à LTO-10) | IBM Tape Device Driver (changeur et lecteur) | Seul profil de mhVTL qui couvre LTO-9 et LTO-10 ; même couple que Tape Gateway et StoreOnce validés avec IBM Storage Protect [S4][S13][S15] |
| **HPE** | HP MSL (MSL 2024, 4048, 8096) | HP Ultrium 5 à 8 | HPE StoreEver / MSL | Couple validé Veeam Ready chez StarWind [S10] ; limité à LTO-8 dans mhVTL [S4] |
| **StorageTek** | STK L700 / L180 | IBM ULT3580-TD5 | Sun/StorageTek Library, ou pilote générique | Même émulation que Tape Gateway ; utile pour NetBackup et NetWorker selon mhVTL [S6][S15] |
| **Générique** | Changeur SMC générique | IBM ULT3580 | Aucun pilote changeur (« Unknown Medium Changer ») | Veeam en commandes SCSI natives, Linux, Bacula / Bareos |

Une bibliothèque ne mélange pas les générations : Veeam n'accepte qu'une génération LTO par partition de
bibliothèque [S33]. kassette l'impose à la création.

Les modèles **IBM TS4300** et **Quantum Scalar i3 / i6** cités souvent dans les listes de compatibilité ne sont pas
dans la table de mhVTL telle que lue (un fichier `scalar_pm.c` existe, sans liste de modèles précise relevée) : à
traiter en phase 3, après tests, en ajoutant une personnalité (fabricant, modèle, pages VPD, carte des éléments) et en
la proposant au projet amont.

### 2.4 Éléments de la bibliothèque

- **Emplacements de stockage** (*storage slots*), **lecteurs** (*data transfer elements*), **bras** (*medium
  transport element*), **porte d'import / export** (*import/export element*, « mail slot », MAP). Les adresses de
  départ de chaque type d'élément se lisent dans la page MODE « Element Address Assignment » et doivent correspondre au
  modèle émulé.
- **Codes-barres** : 6 caractères + suffixe de génération sur 2 caractères pour LTO (ex. `KAS001L9`, `CLN001CU` pour une
  cartouche de nettoyage universelle) ; mhVTL accepte 1 à 12 caractères [S22]. Les logiciels déduisent souvent la
  génération du suffixe : kassette valide le suffixe contre la génération de la bibliothèque.
- **Porte d'import / export** : ouverte, l'opérateur y dépose ou retire des cartouches ; fermée, le robot peut y prendre
  et y poser. Un hôte peut la verrouiller (PREVENT ALLOW MEDIUM REMOVAL) : l'interface doit afficher ce verrou et
  refuser l'ouverture, comme mhVTL [S18].

### 2.5 Stockage des cartouches virtuelles

| Aspect | Ce que fait mhVTL [S2][S20] | Proposition kassette |
|---|---|---|
| Format | Un dossier par code-barres, fichiers `data` (blocs), `indx` (index des blocs et marques de fichier), `meta` (en-tête, MAM) | Inchangé (format mhVTL) ; kassette ajoute à côté un `kassette.json` (propriétaire, pool, historique, empreinte) |
| Allocation | Taille de capacité déclarée, fichiers qui grossissent à l'écriture (pas de préallocation) | Capacité « logique » fidèle à la génération, consommation disque réelle affichée, alerte de surallocation |
| Compression | Par bloc, zlib, LZO, LZ4 ou ZSTD | ZSTD par défaut, coupée si le logiciel compresse déjà (affichage du taux réel) |
| Chiffrement | AES-256-GCM si l'hôte envoie une clé (SECURITY PROTOCOL OUT), comme un vrai lecteur | Inchangé ; **en plus**, chiffrement du volume des cartouches au repos (LUKS) avec clé détenue par l'appliance |
| Déduplication | Aucune | Pas dans le moteur ; laissée au stockage sous-jacent (ZFS sur kstore) — voir 4.5 |
| WORM | Type de cartouche `WORM`, irréversible | Idem + verrou côté système de fichiers (attribut `chattr +a` « ajout seul » sur le fichier `data` tant que la cartouche est inscriptible, `chattr +i` une fois pleine ou finalisée), journalisé ; compatibilité de ces attributs avec le chemin d'écriture de mhVTL à vérifier |
| Intégrité | CRC32C par bloc, LBP | Contrôle périodique (« scrub ») qui relit les CRC et marque la cartouche en défaut |

### 2.6 Capacités et débits LTO

| Génération | Natif | Compressé (ratio) | Débit natif | Compatibilité | Source |
|---|---|---|---|---|---|
| LTO-5 | 1,5 To | 3 To (2:1) | 140 Mo/s | lit LTO-3, écrit LTO-4 | non vérifié sur lto.org (section 8) |
| LTO-6 | 2,5 To | 6,25 To (2,5:1) | 160 Mo/s | lit LTO-4, écrit LTO-5 | non vérifié sur lto.org |
| LTO-7 | 6 To | 15 To (2,5:1) | 300 Mo/s | lit LTO-5, écrit LTO-6 | non vérifié sur lto.org |
| LTO-8 | 12 To | 30 To (2,5:1) | 360 Mo/s | lit et écrit LTO-7 et LTO-7 type M (M8) seulement | [S36][S37] (capacité, compatibilité) |
| LTO-9 | 18 To | 45 To (2,5:1) | 400 Mo/s | lit et écrit LTO-8 | [S38][S37] |
| LTO-10 | 30 To ou 40 To (deux cartouches) | 75 ou 100 To (2,5:1) | 400 Mo/s natif | **LTO-10 seulement** | [S39][S40][S37] |

Règle générale du programme LTO : les générations 1 à 7 lisent deux générations en arrière et écrivent une génération
en arrière [S41]. kassette applique ces règles de compatibilité au chargement d'une cartouche (une LTO-6 dans un
lecteur LTO-8 est refusée, comme mhVTL le fait déjà [S3]).

**Débit simulé.** Par défaut, kassette écrit aussi vite que le disque le permet. En option, par lecteur, un
**plafond de débit** (natif de la génération) et les **délais mécaniques** (chargement, enfilage, rembobinage,
positionnement ; mhVTL accepte 0 à 20 s, 30 s pour le rembobinage [S18]) pour reproduire les durées réelles en
formation ou mesurer l'effet du *shoe-shining*. Le plafond n'existe pas dans mhVTL : il se fait côté kassette
(limitation du débit dans le handler TCMU, ou contrôle de bande passante sur le flux iSCSI par `tc`).

**Capacité réelle vs capacité simulée.** Une cartouche LTO-10 virtuelle de 40 To n'exige pas 40 To de disque. kassette
propose trois réglages : capacité réelle de la génération (fin de bande au bon endroit), capacité réduite (ex. 50 Go
« LTO-9 réduite » pour tester la fin de bande en quelques minutes), capacité libre.

### 2.7 Erreurs et états à simuler

| Situation | Moyen technique | Disponible dans mhVTL |
|---|---|---|
| Bande pleine (fin de bande précoce puis fin de bande) | Capacité de la cartouche | Oui [S20] |
| Erreur de lecture / d'écriture, dure ou récupérée | `vtlcmd inject [hard\|soft] read_error\|write_error n` | Oui (2026-11) [S18] |
| Données corrompues sans erreur | `vtlcmd inject bad_data n` | Oui [S18] |
| Alerte « nettoyage requis », « fin de vie de la cartouche », « lecteur en panne » | Drapeaux TapeAlert (64 bits) | Oui, à la main [S18] |
| Cartouche de nettoyage | Type `clean` ; décompte d'usage | Type oui ; décompte et fin de vie : à vérifier |
| Lecteur lent / bloqué | Délais de chargement, rembobinage… | Oui [S18] |
| Bibliothèque hors ligne | `vtlcmd … offline` | Oui [S18] |
| Lecteur absent / retiré | Personnalité SMC « drive absent » | Partiel (tests `test_smc_drive_absent`) [S2] |
| Cartouche illisible, mauvais format, génération incompatible | Refus au chargement | Oui pour la génération [S3] |
| Porte d'import / export ouverte ou verrouillée | `open map`, PREVENT ALLOW | Oui [S18] |

### 2.8 Export, éjection et coffre virtuel

Éjecter une cartouche (MOVE MEDIUM vers la porte d'import / export, puis « vider la porte ») la sort de la
bibliothèque. Dans mhVTL, le fichier reste sur disque mais la cartouche n'est plus dans `library_contents`. kassette
ajoute un **coffre** : liste des cartouches hors bibliothèque, avec date de sortie, lieu fictif, date de retour prévue ;
on peut les remettre dans la porte d'import / export (« retour de coffre »), les déplacer vers un stockage froid (NFS,
S3), ou les détruire (*shredding*). Même principe que le coffre Glacier de Tape Gateway [S15] et que les coffres de
Veeam côté logiciel [S42].

### 2.9 LTFS

LTFS (norme SNIA, version 2.5.1 = ISO/IEC 20919:2021) découpe la bande en deux partitions, index XML et données [S43].
mhVTL gère les partitions et a reçu la prise en charge LTFS en 1.8 [S3]. kassette peut donc :
- formater une cartouche virtuelle en LTFS (`mkltfs` depuis l'appliance, via le loopback local) ;
- la monter en lecture pour **parcourir son contenu dans l'interface** ;
- l'exporter en fichier téléchargeable (section 5).

L'implémentation LTFS de référence n'est pas empaquetée par Debian 13 [S21] : à construire et empaqueter avec
l'appliance (BSD-3-Clause, compatible).

---

## 3. Compatibilité

### 3.1 Veeam Backup & Replication 13

Exigences relevées dans la documentation 13.2.0.193 :
- **Matériel** : bibliothèques (VTL comprises) et lecteurs seuls **LTO-3 à LTO-10** et IBM 3592 ; raccordement au
  serveur de sauvegarde ou à un serveur de bandes en **SAS, FC ou iSCSI** ; VMware ne prend pas en charge une
  bibliothèque connectée à ESXi en passthrough [S44].
- **Pilotes** : un périphérique sans pilote OEM Windows apparaît « Unknown » ou « Generic » et demande le mode
  **commandes SCSI natives** ; ce mode ne vaut que pour le changeur : « Only media changers can use SCSI commands. Tape
  drives must use native OEM drivers. » ; préférer les pilotes « non exclusifs » [S44][S45].
- **iSCSI** : connexion distante par l'initiateur iSCSI Microsoft [S45] ; détection automatique des bibliothèques toutes
  les 3 minutes [S45].
- **Serveur de bandes** : Windows Server 2016 à 2025, Windows 10 / 11, ou Linux 64 bits dont **Debian 12.15 et 13**,
  RHEL, Rocky, Ubuntu, SLES ; **root requis**, donc ni la Veeam Software Appliance, ni l'Infrastructure Appliance, ni le
  Hardened Repository ne peuvent être serveur de bandes [S46].
- **Partage** : Veeam verrouille périodiquement les lecteurs pour un nouvel inventaire et ne partage pas une
  bibliothèque avec un autre serveur ou un autre logiciel ; utiliser une **partition** dédiée [S33].
- **Format** : MTF (*Microsoft Tape Format*) ; une seule génération par partition [S33].
- **WORM** : la bibliothèque doit lire / écrire la mémoire de la cartouche (MAM) [S34].

Conséquences pour kassette :
- le **profil IBM** (ULT3580 + 3584) est la cible principale ; il faut vérifier par test que le pilote IBM Windows
  s'installe sur les lecteurs émulés (point non vérifié, section 8) ; à défaut, Veeam sur serveur de bandes **Linux
  Debian 13** (pilote `st` du noyau) est la voie la plus sûre ;
- une **bibliothèque par client** (Veeam ne partage pas), ce que l'interface rend simple : une bibliothèque = une cible
  iSCSI = une liste d'initiateurs autorisés ;
- la fiche Veeam Ready de StarWind montre qu'une VTL peut être validée par l'éditeur : démarche possible plus tard
  (programme « Veeam Ready Tape ») [S10].

### 3.2 Commvault

- Créer la bibliothèque avec l'outil de la VTL, vérifier que le MediaAgent voit le changeur et les lecteurs, choisir le
  type de bibliothèque (directe, directe partagée, SAN), cocher « Is a Virtual Library Tape » avec le fabricant
  « Generic » (qui ignore les seuils d'usure et de nettoyage) [S47].
- Sur MediaAgent Windows, pilotes de lecteur et de changeur installés ; le changeur apparaît souvent « unknown medium
  changer », ce que Commvault accepte [S48].
- Si la détection automatique échoue : ajout manuel puis « Exhaustive Detection » (procédure Tape Gateway) [S27].
- Commvault renvoie à ses matrices de compatibilité pour la liste des VTL prises en charge [S47].

### 3.3 Bacula et Bareos

- Changeur piloté par le script `mtx-changer` (commande `mtx`), qui doit savoir `loaded`, `load`, `unload`, `list`
  (« slot:barcode »), `slots` ; `Changer Device` = le `/dev/sgN` du changeur, `Archive Device` = le `/dev/nstN` du
  lecteur ; ressource Autochanger regroupant les lecteurs (Drive Index à partir de 0) [S49][S50].
- `label barcodes`, `update slots`, préfixe de nettoyage (`Cleaning Prefix`, ex. `CLN`) [S49].
- Test : commande `auto` de `btape` [S49].
- Aucune exigence de pilote : tout passe par les pilotes Linux `st` et `sg`. **Profil « générique » suffisant.**

### 3.4 Systèmes d'exploitation

- **Linux** : initiateur `open-iscsi`, pilotes noyau `st` (lecteurs `/dev/nstN`), `ch` (changeur `/dev/schN`) et `sg`
  (`/dev/sgN`) ; aucun pilote constructeur nécessaire.
- **Windows** : initiateur iSCSI Microsoft ; pilotes constructeur (IBM, HPE) pour les lecteurs, pilote changeur
  constructeur ou mode SCSI natif selon le logiciel ; pilotes de contournement documentés par AWS (Sony TSL-A500C,
  Sun/StorageTek Library) [S15].
- **Proxmox Backup Server** : bandes LTO prises en charge, tutoriel VTL officiel du wiki (avec QUADStor) [S24].

### 3.5 Outils de test (dans l'appliance et sur le client)

| Outil | Paquet Debian 13 | Usage |
|---|---|---|
| `mtx` | `mtx` 1.3.12 [S21] | `status` (inventaire, codes-barres), `load` / `unload`, `transfer`, `eepos` (porte d'import / export) [S51] |
| `mt` | `mt-st` 1.8 [S21] | `status`, `rewind`, `eof`, `fsf`, `setblk`, `erase` sur `/dev/nstN` |
| `sg_inq`, `sg_logs`, `sg_vpd`, `sg_map`, `sg_raw` | `sg3-utils` 1.48 [S21] | INQUIRY, pages LOG (TapeAlert, compteurs), pages VPD, envoi de CDB arbitraires |
| `lsscsi -g` | `lsscsi` | Correspondance lecteur / changeur / `sg` |
| `ltfs`, `mkltfs`, `ltfsck` | non empaqueté [S21][S29] | Formatage, montage, contrôle LTFS |
| `tapeexerciser`, `dump_tape`, `edit_tape` | fournis par mhVTL [S2] | Exercice du lecteur, vidage du contenu d'une cartouche |
| `targetcli` | `targetcli-fb` 2.1.53 [S21] | Lecture de l'état LIO (diagnostic uniquement, kassette ne l'utilise pas pour configurer) |

kassette embarque une **page « Diagnostic »** qui lance ces outils sur le loopback local (`tcm_loop`) et affiche le
résultat : inventaire `mtx status`, écriture / relecture d'1 Go avec contrôle d'empreinte, lecture des pages TapeAlert.

---

## 4. Proposition d'appliance

### 4.1 Vue d'ensemble

```
                 navigateur (HTTPS 443)            logiciels de sauvegarde (iSCSI 3260)
                         |                                      |
  +----------------------|--------------------------------------|----------------------+
  | kassette (Debian 13) |                                      |                      |
  |   kassette-api  (FastAPI + SPA, utilisateur kassette)       |                      |
  |        | socket Unix, liste fermée d'opérations              |                      |
  |   kassette-agent (root) -- écrit device.conf, library_contents, fabrics.conf       |
  |        |                   pilote vtlcmd, mktape, mhvtl-fabrics, systemd           |
  |        v                                                    v                      |
  |   démons mhVTL (vtllibrary@, vtltape@) <-- libtcmu --> LIO (target_core_user, iSCSI)|
  |        |                                                                           |
  |   /var/lib/kassette/cartouches  (disque local XFS / ZFS, ou NFS / iSCSI kstore)    |
  +------------------------------------------------------------------------------------+
```

Même découpage que kstore : un moteur root sans port réseau, une API web non privilégiée, une console root pour le
premier démarrage et la réinitialisation [S52].

### 4.2 Système et livraison

- **Debian 13 « trixie »**, comme kstore ; même chaîne de construction : ISO netinst Debian vérifiée par `SHA256SUMS`,
  preseed, `.deb` kassette, VM temporaire installée puis scellée (`kassette-ctl seal`), export OVA, propriétés OVF
  (`guestinfo`) pour la configuration initiale (nom, IP, mot de passe), régénération des clés SSH et du `machine-id` à
  chaque copie de l'OVA [S52].
- Livrables : `.deb`, ISO, OVA, empreintes, fichier `kassette-latest.json` pour la recherche de mise à jour.
- Paquets intégrés : `mhvtl` + `mhvtl-tcmu` construits depuis l'amont (version figée, recette `ci/build-deb.sh` du
  projet), `libtcmu2`, `targetcli-fb` (diagnostic), `mtx`, `mt-st`, `sg3-utils`, `lsscsi`, LTFS construit par
  kassette, `nftables`.
- **Pas de module noyau hors arbre** : backend TCMU uniquement (modules `target_core_user`, `tcm_loop`,
  `iscsi_target_mod` du noyau Debian). Les mises à jour du noyau Debian ne cassent donc rien.
- Dimensionnement de départ : 2 vCPU, 4 Go de RAM, disque système 16 Go, disque de cartouches séparé (second VMDK),
  carte réseau dédiée iSCSI conseillée.

### 4.3 Moteur d'émulation : réutiliser mhVTL

Trois options comparées :

| Critère | A. mhVTL (backend TCMU) piloté par kassette | B. Handler tcmu-runner écrit pour kassette | C. Émulateur complet écrit pour kassette (Rust, libtcmu) |
|---|---|---|---|
| Émulation SSC / SMC | Existe, 20 ans de retours, modèles IBM / HP / STK / Spectra, LTO-10, LTFS, WORM, chiffrement, LBP, MAM, TapeAlert | Tout à écrire | Tout à écrire |
| Export iSCSI | `mhvtl-fabrics` : ACL, CHAP, réseaux autorisés, paramètres adaptés | tcmu-runner n'exporte rien, il faut `targetcli` ou rtslib | Comme B |
| Injection d'erreurs | Existe (`vtlcmd inject …`) | À écrire | À écrire |
| Maintenance | Projet amont très actif (déc. 2026), corrections récentes du handler TCMU | tcmu-runner peu actif (dernier commit 2024-05) [S28] | Charge entière |
| Risque | Backend TCMU marqué « experimental » [S19] ; configuration par fichiers texte et redémarrage de démons | Gros effort, aucune reconnaissance acquise par les logiciels | Effort maximal, même risque que B |
| Licence | GPL-2.0 : utilisé comme programme séparé, aucune contrainte sur le code AGPL de kassette | Apache-2.0 | Libre choix |
| Délai MVP | Semaines | Mois | Mois à année |

**Recommandation : option A.** kassette **n'écrit pas de moteur SCSI** ; il pilote mhVTL (backend TCMU) comme un
programme externe, exactement comme kstore pilote LIO, mdadm ou ZFS : il génère `device.conf`, `library_contents.<id>`
et `fabrics.conf`, appelle `mktape`, `vtlcmd`, `mhvtl-fabrics check|apply|status` et systemd, lit les journaux et les
compteurs. Les corrections et ajouts dans le moteur (personnalités TS4300 / Scalar, plafond de débit, rechargement à
chaud du contenu d'une bibliothèque, journal structuré des commandes SCSI) sont **proposés à l'amont** sous GPL-2.0
plutôt que maintenus en fourche.

Conditions de sortie de cette recommandation : si, en phase 0, Veeam ou Windows refusent durablement les unités
servies par le backend TCMU alors qu'ils acceptent le backend noyau, on bascule sur le module `mhvtl.ko` (DKMS) +
LIO pscsi, au prix d'un module hors arbre. L'option C ne se justifie que si le projet amont s'arrêtait.

Points d'intégration à prévoir :
- **rechargement** : `vtllibrary` doit être redémarré pour relire `library_contents` [S22] ; kassette passe donc par la
  porte d'import / export (`load map`, `empty map`) pour ajouter et retirer des cartouches sans redémarrer, et ne
  redémarre une bibliothèque que pour changer sa forme (nombre d'emplacements, de lecteurs), après avoir vérifié
  qu'aucune session iSCSI n'est active ;
- **journal des commandes SCSI** : mhVTL journalise en mode verbeux (niveaux 1 à 3) dans syslog ; kassette lit ces
  lignes (journald) et les structure ; à terme, un format structuré (JSON par commande : CDB, LUN, durée, statut, sense)
  serait proposé à l'amont ;
- **compteurs** : LOG SENSE lu localement par `sg_logs` sur le loopback, ou fichiers `meta` des cartouches.

### 4.4 Interface web HTTPS

Charte et pile identiques à kstore (FastAPI + SPA vanilla JS, thème sombre inspiré NSX / Clarity, français et
anglais) [S52]. Pages :

| Page | Contenu |
|---|---|
| **Tableau de bord** | Bibliothèques, état des lecteurs (vide, chargé, en écriture, en nettoyage, en erreur), sessions iSCSI actives, place disque, débit en cours, dernières alertes |
| **Bibliothèques** | Assistant de création : profil (IBM, HPE, STK, générique), génération LTO, nombre de lecteurs, d'emplacements, de places dans la porte d'import / export, préfixe et plage de codes-barres, logiciel client (préremplit le profil conseillé), initiateurs autorisés et CHAP ; modification et suppression avec plan / application et retour arrière comme kstore |
| **Vue du robot** | Représentation graphique de la bibliothèque : colonnes d'emplacements, lecteurs, porte d'import / export, bras ; **mouvements animés** quand l'hôte envoie un MOVE MEDIUM (cartouche qui passe de l'emplacement 12 au lecteur 2), voyants d'activité des lecteurs, codes-barres lisibles ; glisser-déposer pour les gestes d'opérateur (déposer dans la porte d'import / export) |
| **Cartouches** | Liste filtrable (code-barres, génération, type données / nettoyage / WORM, pool, taux de remplissage, compression, état, emplacement ou coffre), création en lot (plage `KAS000L9`–`KAS099L9`), effacement, destruction, contenu (marques de fichier, blocs ; arborescence si LTFS) |
| **Porte d'import / export** | Ouvrir, fermer, déposer, retirer ; verrou de l'hôte affiché |
| **Coffre** | Cartouches sorties : lieu, date de sortie, retour prévu, alertes de retard ; retour vers la porte d'import / export ; déplacement vers un stockage froid |
| **Journal SCSI** | Flux en direct des commandes reçues par unité (heure, initiateur, commande décodée, LUN, durée, statut, sense décodé), filtres, export ; indispensable pour comprendre pourquoi un logiciel refuse la bibliothèque |
| **Statistiques** | Par lecteur et par cartouche : octets lus / écrits, chargements, erreurs, durée d'occupation, débit ; par bibliothèque : taux d'occupation des emplacements |
| **Pannes** (section 5) | Scénarios d'injection d'erreurs |
| **Diagnostic** | Outils de la section 3.5 sur le loopback, paquet de support |
| **Système** | Réseau, NTP, certificat TLS (autosigné ou importé, rechargé à chaud), stockage des cartouches, comptes, OIDC, jetons d'API, mises à jour, sauvegarde / restauration de la configuration, journal d'audit, À propos |

### 4.5 Stockage et intégration avec kstore

- **Par défaut** : second disque virtuel de l'OVA, XFS (ou ZFS si on veut la compression et les instantanés), monté
  sur `/var/lib/kassette/cartouches`.
- **Sur kstore** : les cartouches vivent sur un volume kstore, deux modes :
  - **LUN iSCSI kstore** monté par kassette, formaté XFS : performances proches d'un disque local, un seul kassette
    par LUN ;
  - **partage NFS kstore** : simple, permet des instantanés ZFS côté kstore (cartouches « gelées » consultables), mais
    sensible à la latence ; mhVTL écrit les blocs au fil de l'eau et met à jour l'index [S3], donc montage NFS en
    `hard`, `sync` déconseillé pour le débit, à mesurer en phase 2.
- La **déduplication** se fait côté kstore (ZFS) si elle est voulue, pas dans kassette.
- **Ne pas installer kassette sur un kstore** : les deux gèrent LIO (kstore a sa propre surcharge de
  `rtslib-fb-targetctl` et sauvegarde la configuration LIO [S52]) ; deux propriétaires de configfs se marcheraient
  dessus. Deux VM distinctes.
- kassette affiche dans **Système > Stockage** l'espace réel restant et refuse de créer des cartouches au-delà d'un
  seuil (surallocation contrôlée).

### 4.6 Intégration avec kastel

- kastel voit kassette comme n'importe quelle bibliothèque iSCSI (son serveur de bandes Linux, section 4.7 de l'étude
  kastel) : aucun chemin de contournement, pour que les tests sur kassette vaillent pour du vrai matériel.
- **API kassette appelée par les tests de kastel** : créer une bibliothèque jetable, déclencher une panne, vérifier
  le contenu d'une cartouche, détruire la bibliothèque ; permet une intégration continue des flux bande de kastel.
- **Bande autoportante** de kastel (LTFS + manifeste) : kassette sait la monter en LTFS et afficher le manifeste, ce qui
  vérifie de bout en bout la promesse « une bande se lit sans le catalogue ».
- Coffre kassette et coffre kastel indépendants : kassette simule le transport physique, kastel suit ses bandes.

### 4.7 Comptes, sécurité, API

- **Comptes locaux** avec **TOTP**, compte admin de secours toujours disponible ; **OIDC** (Keycloak ou autre)
  configurable dans l'interface, rôles admin / opérateur / lecteur par groupes ; jetons d'API par rôle ; journal
  d'audit de toutes les actions (comme kstore [S52]).
- **iSCSI** : CHAP (et CHAP mutuel) par initiateur, ACL par bibliothèque, réseaux sources autorisés par nftables, tout
  porté par `mhvtl-fabrics` [S19] ; mode démo (tout initiateur) refusé hors du profil « formation ».
- **API REST** documentée (OpenAPI) : bibliothèques, cartouches, porte d'import / export, coffre, pannes, journal,
  statistiques ; flux d'événements (WebSocket ou SSE) pour la vue animée et pour les outils externes.
- Moteur root accessible seulement par socket Unix, liste fermée d'opérations, contrôle `SO_PEERCRED` ; aucune
  commande shell construite par concaténation ; validation stricte des codes-barres, noms IQN, tailles.

### 4.8 Mises à jour et licence

- Mises à jour apt (Debian) et kassette depuis l'interface, avec retour arrière, comme kstore [S52] ; version de mhVTL
  figée par version de kassette, testée ensemble.
- **Licence AGPL-3.0-or-later** pour kassette. mhVTL (GPL-2.0), LTFS (BSD-3-Clause), libtcmu (Apache-2.0 ; LGPL selon
  les fichiers, à vérifier) restent des composants séparés livrés avec leurs licences dans
  `/usr/share/doc/*/copyright` ; kassette ne lie pas leur code.

---

## 5. Idées : reprises et nouvelles

### 5.1 Reprises de l'existant

- Moteur et modèles émulés, compression, chiffrement, WORM, injection d'erreurs, export iSCSI avec CHAP : **mhVTL**
  [S2][S18][S19].
- Pools de cartouches (dont WORM), réplication entre VTL, export vers objet : **QUADStor** [S7].
- Bande souche après migration, destruction de bande : **FalconStor** [S11][S12].
- Coffre séparé de la bibliothèque, liste « logiciel → changeur conseillé », guides de test par logiciel :
  **Tape Gateway** [S15][S16].
- Émulation fidèle d'un modèle validé et de ses plages d'adresses : **StarWind** (MSL 8096) [S10].
- Émulation générique en plus des modèles réels, choix par bibliothèque : **StoreOnce** [S13].

### 5.2 Nouvelles (non trouvées dans les produits étudiés)

1. **Scénarios de pannes pour la formation et les tests de procédure** : catalogue de scénarios nommés (« bande
   pleine au milieu du job », « lecteur 2 demande un nettoyage », « cartouche CLN001 en fin de vie », « erreur de
   lecture à 60 % de la restauration », « robot hors ligne 5 min », « porte d'import / export bloquée »), déclenchés à
   la main, à une heure donnée, ou sur événement (au N-ième MOVE MEDIUM, au N-ième Go écrit). Chaque scénario dit ce
   que le logiciel **devrait** faire et l'interface montre ce qu'il **a** fait (journal SCSI), avec un compte rendu
   exportable. mhVTL fournit les briques ; l'orchestration et le compte rendu sont nouveaux.
2. **Mode formation** : bibliothèque préremplie, robot animé, délais mécaniques réalistes, vue « ce que voit
   l'hôte » (commande SCSI décodée et expliquée en clair à côté de l'animation : « READ ELEMENT STATUS : le logiciel
   fait l'inventaire »), remise à zéro en un clic par instantané du stockage.
3. **Rotation GFS accélérée** : horloge simulée de la bibliothèque et du coffre (une « semaine » = 10 minutes) ;
   kassette joue l'opérateur (sortie des bandes vers le coffre, retour à échéance) selon un calendrier GFS, pour
   valider en une journée qu'un plan de rotation sur un an tient (bandes disponibles, retours à temps, aucune bande
   écrasée avant expiration). Les logiciels gardent leur propre horloge : l'idée vaut pour le cycle physique et les
   pools ; les rétentions côté logiciel ne s'accélèrent pas (limite à documenter).
4. **Export d'une cartouche virtuelle en fichier LTFS lisible** : une cartouche formatée LTFS est exportée en archive
   (arborescence + index LTFS XML) téléchargeable, ou rendue lisible par un pilote LTFS « fichier » ; inverse :
   importer une arborescence de fichiers comme cartouche LTFS. Utile pour échanger avec un prestataire ou pour
   archiver une bande simulée.
5. **Écriture vers une vraie bande** : si un lecteur physique est raccordé (installation sur serveur physique),
   recopier une cartouche virtuelle sur une vraie bande au bloc près, et l'inverse (images de bandes réelles pour
   rejouer un incident). Repris en partie de QUADStor / FalconStor (export physique), nouveau sur la copie bloc à bloc
   pour l'analyse.
6. **Rejeu d'une session SCSI** : enregistrer les commandes d'un job (CDB et réponses) et les rejouer contre une autre
   personnalité de bibliothèque ou une autre version de mhVTL : test de non-régression du moteur et preuve de
   compatibilité pour un logiciel donné.
7. **Banc de compatibilité publié** : pour chaque couple (logiciel, version, OS du serveur de bandes, profil émulé),
   un scénario automatique (inventaire, écriture, relecture, éjection, retour, WORM, chiffrement) et un tableau de
   résultats daté dans la documentation.
8. **Cartouches à preuve d'intégrité** : empreinte SHA-256 de chaque cartouche à chaque déchargement, historique
   signé ; détecte une modification du fichier sur disque en dehors du protocole bande (sabotage ou corruption).
9. **Air gap simulé honnête** : une cartouche au coffre est **réellement** détachée (fichiers déplacés vers un stockage
   non monté ou en lecture seule, accès réseau coupé), pour que les exercices de reprise après attaque soient réalistes ;
   l'interface rappelle qu'une VTL n'est pas une bande hors ligne.
10. **Profil « logiciel »** à la création : choisir « Veeam 13 sur Windows », « Veeam 13 sur Linux », « Commvault »,
    « Bareos »… préremplit profil émulé, taille de bloc, pilotes à installer côté client et génère la fiche de
    raccordement (IQN, CHAP, commandes `iscsiadm` ou PowerShell, pilote à choisir).

---

## 6. Découpage en phases

### Phase 0 : preuve de faisabilité (sans interface)

- Debian 13 + mhVTL (backend TCMU) + `mhvtl-fabrics`, configuration à la main.
- Tests : `mtx status`, `mt`, `sg_inq`, écriture / relecture depuis un client Linux ; puis Veeam 13 avec serveur de
  bandes Windows (pilote IBM, puis mode SCSI natif) et Linux Debian 13.
- **Critère de sortie** : une bibliothèque profil IBM (TS3500 + ULT3580-TD9) reconnue par Veeam 13 par iSCSI, un job de
  sauvegarde vers bande terminé, restauration réussie et vérifiée par empreinte ; liste écrite de ce qui a échoué
  (pilote, mode, backend) et décision noyau / TCMU.

### Phase 1 : MVP

- OVA Debian 13 (chaîne kstore), moteur root + API + interface HTTPS, compte admin local + TOTP.
- Créer / supprimer une bibliothèque (profils IBM et générique, LTO-5 à LTO-10), cartouches en lot avec codes-barres,
  porte d'import / export, initiateurs et CHAP, vue statique des emplacements, tableau de bord, journal brut, sauvegarde
  de la configuration.
- **Critère de sortie** : depuis l'OVA fraîchement déployée et sans ligne de commande, une bibliothèque créée dans
  l'interface est reconnue par Veeam 13 en iSCSI, une sauvegarde est écrite puis restaurée ; même chose avec Bareos
  (`btape auto`, `label barcodes`, sauvegarde, restauration) ; import / export d'une cartouche par la porte vu des deux
  côtés.

### Phase 2 : exploitation

- Coffre virtuel, statistiques, journal SCSI décodé, vue du robot animée, OIDC, jetons d'API, API documentée,
  mises à jour avec retour arrière, stockage sur volume kstore (iSCSI et NFS mesurés), profils HPE et STK.
- **Critère de sortie** : Commvault détecte et utilise la bibliothèque ; un cycle export → coffre → retour est suivi
  par Veeam (vault) et par kassette ; débit mesuré sur stockage local et sur kstore, documenté.

### Phase 3 : formation et pannes

- Scénarios de pannes, mode formation, délais mécaniques et plafond de débit, rotation GFS accélérée, cartouches de
  nettoyage avec usure, alertes TapeAlert pilotées.
- **Critère de sortie** : chaque scénario du catalogue produit dans Veeam et Bareos le message attendu (consigné dans
  le banc de compatibilité) ; un exercice complet « restauration avec lecteur en panne » se déroule de bout en bout.

### Phase 4 : LTFS, kastel, extensions

- Formatage / montage / export LTFS, intégration de l'API dans les tests de kastel, rejeu de sessions SCSI, banc de
  compatibilité publié, personnalités supplémentaires (TS4300, Scalar) proposées à mhVTL, copie vers bande réelle et
  FC en option sur serveur physique.
- **Critère de sortie** : une bande kastel écrite sur kassette est relue en LTFS sans le catalogue kastel ; le banc de
  compatibilité tourne automatiquement à chaque version.

---

## 7. Risques et décisions à prendre

| Risque | Effet | Mesure |
|---|---|---|
| Backend TCMU « expérimental » [S19] | Plantages, comportements différents du backend noyau | Phase 0 dédiée ; repli sur `mhvtl.ko` + LIO pscsi ; contributions amont |
| Pilotes Windows constructeur qui refusent un lecteur émulé | Veeam sous Windows inutilisable avec le profil choisi | Tester IBM et HPE en phase 0 ; documenter le serveur de bandes Linux comme voie de référence |
| mhVTL relu à chaque redémarrage de démon | Interruption des sessions lors d'un changement de forme | Passer par la porte d'import / export pour les cartouches ; changement de forme seulement sans session |
| Dépendance à un projet amont maintenu par peu de personnes | Arrêt du projet | Version figée et testée, contributions amont, option C documentée en dernier recours |
| Confusion VTL = air gap | Fausse sécurité | Avertissement dans l'interface et la documentation ; idée 5.2-9 |
| Stockage NFS lent ou coupé | Erreurs d'écriture côté logiciel | Mesure en phase 2, montage `hard`, alerte, LUN iSCSI conseillé pour la production |

Décisions à prendre :
1. Nom définitif et vérification d'homonymes (non fait, section 8).
2. Profil par défaut : IBM (LTO-10 possible) ou HPE (validé Veeam chez StarWind mais limité à LTO-8 dans mhVTL).
3. ZFS ou XFS pour le disque de cartouches par défaut.
4. Publication publique (GitHub) dès la phase 1 ou après la phase 2.

---

## 8. Ce qui n'a pas pu être vérifié

- **Reconnaissance réelle** de mhVTL (backend TCMU) par Veeam 13, Commvault, Bacula, Bareos : aucune source officielle
  ne l'atteste ; un fil du forum Veeam parle de mhVTL sans conclusion lue. À établir en phase 0.
- **Installation des pilotes IBM Tape Device Driver et HPE StoreEver** sous Windows sur des lecteurs émulés par mhVTL :
  non vérifié (la fiche StarWind montre que les pilotes HPE acceptent une MSL émulée par StarWind, pas par mhVTL).
- **Capacités, débits et compatibilités LTO-5 à LTO-7** et débit natif LTO-8 (360 Mo/s) : valeurs usuelles, non relues
  sur une page lto.org ; seules la règle générale de compatibilité, la capacité LTO-8 (12 To / 30 To) et les chiffres
  LTO-9 / LTO-10 ont été lus sur lto.org.
- **Liste précise des modèles Quantum Scalar** émulés par mhVTL (`scalar_pm.c` non lu) et absence d'IBM TS4300 : déduite
  de `vtllibrary.c`, à confirmer.
- **Gestion de l'usure des cartouches de nettoyage** (nombre de passages, fin de vie) dans mhVTL : non lue.
- **QUADStor** : licence et prix, date de la dernière version ; **StarWind VTL** : comparatif exact gratuit / payant
  (pages éditeur partiellement inaccessibles, 403) ; **FalconStor** : chiffrement et WORM non mentionnés dans la FAQ ;
  écart entre FAQ et datasheet sur le nombre de cartouches.
- **HPE StoreOnce** et **Dell PowerProtect DD** : émulations relevées dans des pages IBM et Oracle, pas dans la
  documentation actuelle des constructeurs.
- **Commvault** : liste des VTL certifiées (dans des matrices sur le portail support, non consultées).
- **Licence de libtcmu** (Apache-2.0 pour tcmu-runner selon GitHub ; licence des fichiers de la bibliothèque non lue).
- **Normes T10** : numéros SSC-5 (INCITS 503-2022) et SMC-3 (INCITS 484-2012) relevés via des pages T10 et ANSI
  résumées, pas dans les textes normatifs (payants).
- **Programme Veeam Ready Tape** : conditions d'entrée pour un produit libre non lues.
- **Nom « kassette »** : aucune recherche d'homonyme ou de marque faite dans cette étude.

---

## 9. Sources

Consultées le 2026-12-25.

- [S1] mhVTL, README — https://github.com/markh794/mhvtl
- [S2] mhVTL, arborescence du dépôt, `COPYING`, `debian/`, `tests/` — https://github.com/markh794/mhvtl/tree/master
- [S3] mhVTL, ChangeLog et historique des commits — https://github.com/markh794/mhvtl/blob/master/ChangeLog et https://github.com/markh794/mhvtl/commits/master
- [S4] mhVTL, `usr/cmd/vtltape.c` (table `tape_drives`) — https://github.com/markh794/mhvtl/blob/master/usr/cmd/vtltape.c
- [S5] mhVTL, `usr/cmd/vtllibrary.c` (`customise_lu`) et `usr/pm/` — https://github.com/markh794/mhvtl/blob/master/usr/cmd/vtllibrary.c
- [S6] mhVTL, ancienne page du projet (émulations, DLT / DDS non pris en charge) — https://sites.google.com/site/linuxvtl2
- [S7] QUADStor, Virtual Tape Library — https://www.quadstor.com/virtual-tape-library.html
- [S8] QUADStor, page d'accueil — https://www.quadstor.com/
- [S9] StarWind, Virtual Tape Library — https://www.starwindsoftware.com/starwind-virtual-tape-library
- [S10] Veeam, SYS249 StarWind Virtual Tape Library (Veeam Ready Tape) — https://www.veeam.com/sys249
- [S11] FalconStor, StorSafe FAQ — https://www.falconstor.com/products/storsafe/faq/
- [S12] FalconStor, StorSafe Datasheet — https://www.falconstor.com/wp-content/uploads/FalconStor-StorSafe-Datasheet.pdf
- [S13] IBM Support, validation HPE StoreOnce 5.2.0 avec IBM Storage Protect — https://www.ibm.com/support/pages/node/7271108
- [S14] Dell, PowerProtect DD et Commvault, configuration de la VTL — https://infohub.delltechnologies.com/en-US/l/dell-powerprotect-dd-series-appliances-and-commvault-integration-guide-1/configure-the-new-vtl-on-the-commvault-mediaagent-server-5/
- [S15] AWS, Working with VTL Devices — https://docs.aws.amazon.com/storagegateway/latest/tgw/resource_vtl-devices.html
- [S16] AWS, Testing your setup by using Veeam Backup & Replication — https://docs.aws.amazon.com/storagegateway/latest/tgw/backup-Veeam.html
- [S17] Commvault, Getting Started with Commvault VTL 2.0 (11.46) — https://documentation.commvault.com/11.46/software/getting_started_with_commvault_vtl_2_0.html
- [S18] mhVTL, `vtlcmd(1)` — https://github.com/markh794/mhvtl/blob/master/man/vtlcmd.1.in
- [S19] mhVTL, `INSTALL` (backend TCMU), `fabrics.conf(5)`, `mhvtl-fabrics(1)` — https://github.com/markh794/mhvtl/blob/master/INSTALL , https://github.com/markh794/mhvtl/blob/master/man/fabrics.conf.5.in , https://github.com/markh794/mhvtl/blob/master/man/mhvtl-fabrics.1.in
- [S20] mhVTL, compression par bloc, `mktape(1)`, `usr/vtlcart.c`, `usr/mhvtl_crypto.c` — https://github.com/markh794/mhvtl/blob/master/docs/design/compression.md , https://github.com/markh794/mhvtl/blob/master/man/mktape.1.in
- [S21] Debian, paquets trixie : tcmu-runner, targetcli-fb, mtx, sg3-utils, mt-st (présents) ; mhvtl, ltfs (absents) — https://packages.debian.org/trixie/
- [S22] mhVTL, `library_contents(5)` — https://github.com/markh794/mhvtl/blob/master/man/library_contents.5.in
- [S23] mhvtl-gui — https://github.com/markh794/mhvtl-gui
- [S24] Proxmox Backup Server wiki, Installing a Virtual Tape Library — https://pbs.proxmox.com/wiki/Installing_a_Virtual_Tape_Library
- [S25] Thomas-Krenn, Installation Virtual Tape Library — https://www.thomas-krenn.com/en/wiki/Installation_Virtual_Tape_Library
- [S26] Oracle Secure Backup 19.1, matrice des périphériques — https://oracle.com/technetwork/database/availability/documentation/device-matrixosb19-1-20240515-11883487.pdf
- [S27] AWS, Testing your setup by using Commvault — https://docs.aws.amazon.com/storagegateway/latest/tgw/backup-commvault.html
- [S28] tcmu-runner — https://github.com/open-iscsi/tcmu-runner
- [S29] LTFS, implémentation de référence — https://github.com/LinearTapeFileSystem/ltfs
- [S30] YATM — https://github.com/samuelncui/yatm
- [S31] T10, How to Get T10 Standards — https://www.t10.org/pubs.htm
- [S32] T10, Projects / Working Drafts — https://www.t10.org/drafts.htm
- [S33] Veeam B&R 13, Supported Devices and Configuration — https://helpcenter.veeam.com/docs/vbr/userguide/tape_supported_devices.html?ver=13
- [S34] Veeam B&R 13, WORM Tapes — https://helpcenter.veeam.com/docs/vbr/userguide/worm_tapes.html
- [S35] Linux kernel, TCMU Design — https://docs.kernel.org/target/tcmu-design.html
- [S36] LTO Program, LTO-8 — https://www.lto.org/lto-8/
- [S37] LTO Program, FAQ (compatibilité) — https://www.lto.org/faq/
- [S38] LTO Program, LTO-9 — https://www.lto.org/lto-9/
- [S39] LTO Program, LTO-10 — https://www.lto.org/lto-10/
- [S40] LTO Program, cartouche LTO-10 40 To (communiqué du 2025-11-12) — https://www.lto.org/2025/11/
- [S41] LTO Program, What is LTO technology — https://www.lto.org/what-is-lto-technology/
- [S42] Veeam B&R 13, Vaults — https://helpcenter.veeam.com/docs/vbr/userguide/tape_media_vaults.html
- [S43] SNIA, LTFS Format Specification — https://www.snia.org/tech_activities/standards/curr_standards/ltfs
- [S44] Veeam B&R 13, System Requirements, Tape Devices — https://helpcenter.veeam.com/docs/vbr/userguide/system_requirements_tape.html?ver=13
- [S45] Veeam B&R 13, Connecting Tape Devices — https://helpcenter.veeam.com/docs/vbr/userguide/connecting_tape_devices.html?ver=13
- [S46] Veeam B&R 13, System Requirements, Tape Servers — https://helpcenter.veeam.com/docs/vbr/userguide/system_requirements_tape_server.html?ver=13
- [S47] Commvault, Virtual Tape Libraries (CommCell Console v11) — https://documentation.commvault.com/v11/commcell-console/virtual_tape_libraries.html
- [S48] Commvault, Configure the Commvault VTL 2.0 as an Emulated Tape Library — https://documentation.commvault.com/11.46/software/configure_commvault_vtl_2_0_as_emulated_tape_library.html
- [S49] Bareos, Autochanger & Tape drive Support — https://docs.bareos.org/TasksAndConcepts/AutochangerSupport.html
- [S50] Bacula, Autochanger Resource — https://www.bacula.org/9.6.x-manuals/en/main/Autochanger_Resource.html
- [S51] mtx(1), Debian trixie — https://manpages.debian.org/trixie/mtx/mtx.1.en.html
- [S52] kstore, README (architecture, chaîne ISO / OVA, comptes, mises à jour) — `../kstore/README.md` (document interne)
