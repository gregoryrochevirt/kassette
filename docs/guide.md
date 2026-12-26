# Guide de kassette 0.3

kassette est une bandothèque virtuelle LTO livrée en appliance (OVA Debian 13). Chaque bibliothèque est une cible
iSCSI : un changeur (LUN 0) et ses lecteurs (LUN 1 à n), réservés aux initiateurs déclarés, avec CHAP. Le moteur SCSI
est mhVTL 1.8.0 (backend TCMU, sans module noyau hors arbre).

Sommaire : 1. Déploiement · 2. Première connexion · 3. Bibliothèques · 4. Porte d'import / export · 5. Journal des
commandes · 6. Fichier de configuration · 7. Administration · 8. Clients (Linux, Bareos, Windows, Veeam) ·
9. Architecture · 10. Limites de la version 0.2 · 11. Construction.

## 1. Déploiement

1. Importer `kassette-<version>.ova` dans vSphere (Déployer un modèle OVF). La VM a deux disques :
   - disque 1 (16 Go) : système ;
   - disque 2 (100 Go, provisionnement fin) : cartouches. Il peut être agrandi ou remplacé avant le premier démarrage ;
     tout disque vierge supplémentaire est formaté en ext4 (étiquette `kassette-data`) au premier démarrage et monté sur
     `/var/lib/kassette/cartridges`. Sans second disque, les cartouches restent sur le disque système.
2. Propriétés OVF (toutes facultatives), présentées par le client vSphere en français ou en anglais selon la langue
   de la session (règle commune des appliances du projet : mêmes clés, mêmes libellés pour kstore, kassette, kastel,
   kbmc, kigrate) :

   | Catégorie | Clé | Rôle | Défaut |
   |---|---|---|---|
   | Système | `kassette.hostname` | nom d'hôte (FQDN conseillé : le domaine devient le domaine de recherche) ; aussi dans le certificat | `kassette` |
   | Système | `kassette.ntp` | serveurs NTP, séparés par des virgules | serveurs Debian |
   | Réseau | `kassette.ip` | adresse IPv4 / préfixe, ex. `192.0.2.20/24` ; vide : DHCP | DHCP |
   | Réseau | `kassette.gateway` | passerelle (adresse fixe) | — |
   | Réseau | `kassette.dns` | serveurs DNS, séparés par des virgules (adresse fixe ; en DHCP, ceux du DHCP) | — |
   | Réseau | `kassette.domain` | domaine de recherche DNS (adresse fixe) | — |
   | Compte administrateur | `kassette.admin_user` | identifiant : minuscules, 3 à 32 caractères, lettre en tête, puis lettres, chiffres, `_` ou `-` | `kassette-admin` |
   | Compte administrateur | `kassette.admin_password` | mot de passe, 12 caractères au moins ; aussi celui du compte console `kassette-ops`. Vide : code d'enrôlement sur la console | vide |
   | Compte administrateur | `kassette.admin_totp` | case « Activer la double authentification (TOTP) » | décochée |
   | Fichier de configuration | `kassette.config` | fichier de configuration complet (YAML, ou `base64:` suivi du fichier encodé) ; prioritaire sur les propriétés ci-dessus | — |
   | Fichier de configuration | `kassette.passphrase` | phrase de passe des secrets chiffrés du fichier | — |

   Les propriétés ne sont lues qu'au premier démarrage : les modifier ensuite dans les options vApp ne change plus
   rien (le mot de passe se change dans Mon compte, la réinitialisation passe par la console, § 7.10). Le mot de passe
   de l'OVF reste lisible dans les options vApp de la VM : l'appliance n'en garde qu'une empreinte scrypt et propose
   de le changer à la fin de l'assistant de premier démarrage. Un identifiant ou un mot de passe refusé (trop court, caractères interdits)
   ne crée pas de compte : la console l'indique et affiche un code d'enrôlement.

   Sans propriété, l'appliance démarre en DHCP avec le nom `kassette`. Le fichier peut aussi être fourni par la
   propriété guestinfo `kassette.config` (vSphere) ou déposé dans `/boot/kassette-config.yaml`. Le résultat de sa
   lecture (source, appliqué ou erreur) est affiché sur la page de connexion. Au premier démarrage, les
   bibliothèques du fichier sont prêtes quelques secondes après l'apparition de l'interface (mesuré : 2 s, interface
   26 s après la mise sous tension) : leurs démons sont mis en file pendant la lecture du fichier et démarrent avant
   l'export iSCSI ; tant qu'ils démarrent, la vue du robot affiche « Démarrage de la bibliothèque… » avec une barre de
   progression. `tools/measure-firstboot.py URL ID` refait la mesure.
3. Démarrer la VM. La console affiche, en français et en anglais, la version, l'adresse de l'interface, l'empreinte
   du certificat, le compte administrateur, le **code d'enrôlement** tant qu'aucun compte n'existe, et la procédure
   de secours :

```
kassette 0.2.0
Administration : https://192.0.2.20/
Empreinte du certificat / certificate fingerprint : 1A:C9:BC:…:34:C6
Compte administrateur / administrator account : kassette-admin
Code d'enrôlement / enrolment code : B074-E09C-8B2D-DE75
Mot de passe oublié / forgotten password : connexion console kassette-ops, puis « sudo kassette-ctl reset-admin »
```

L'adresse affichée suit la carte réseau (mise à jour à chaque bail DHCP). Les clés SSH de l'hôte sont générées au
premier démarrage (elles ne sont pas dans l'OVA, chaque appliance a les siennes).

Ports ouverts : 443 (interface), 3260 (iSCSI), 22 (SSH : clés seulement, aucune clé n'est installée dans l'OVA). Tout
le reste est refusé par le pare-feu nftables de l'appliance.

## 2. Première connexion et assistant de premier démarrage

Ouvrir `https://<adresse>/` (certificat autosigné généré au premier démarrage, propre à chaque copie ; comparer son
empreinte à celle de la console). Tant que l'assistant n'est pas fini, la page affiche la carte **Premier démarrage** :
frise des étapes à gauche (numéro, coche verte une fois l'étape passée), sélecteurs de langue (FR / EN) et de thème
(Automatique / Clair / Sombre) dans l'en-tête de la carte. Étapes : **Code d'enrôlement → Compte administrateur →
Double authentification → Machine → Accès centralisé → Sauvegarde planifiée → Terminé** ; seules les étapes utiles
au déploiement sont affichées, numérotées à la suite.

**Restaurer une sauvegarde** (remplacement d'une appliance) : le bouton est proposé dès le premier écran (code
d'enrôlement, ou identifiant et mot de passe de l'OVF) et, compte déjà ouvert, à l'étape **Machine**. Voir § 7.5 bis.

**Mot de passe fourni dans l'OVF, double authentification décochée** (cas par défaut) : se connecter avec
l'identifiant et le mot de passe ; l'assistant reprend à l'étape **Machine**.

**Mot de passe fourni dans l'OVF, double authentification cochée** : se connecter avec l'identifiant et le mot de
passe ; l'étape « Activer la double authentification » affiche le QR code, la clé secrète en clair (groupes de 4
caractères, à saisir dans l'application si le QR code ne peut pas être scanné) et, replié, l'URI `otpauth://`.
Scanner le QR code avec une application d'authentification (FreeOTP, Aegis, Google ou Microsoft Authenticator…),
saisir le code à 6 chiffres, **Activer**. Ensuite, chaque connexion demande le code.

**Mot de passe vide dans l'OVF** : saisir le code d'enrôlement affiché sur la console, puis l'identifiant (prérempli),
le mot de passe et sa confirmation. La case « Activer la double authentification (TOTP) » est décochée d'office
(recommandée) : cochée, l'étape du QR code suit ; décochée, le compte est créé tout de suite. Le code est effacé à la
création du compte et retiré de la bannière.

Étapes suivantes (compte administrateur connecté) :

- **Machine** : nom d'hôte, fuseau horaire et serveurs NTP reçus des propriétés OVF ; **Garder ces valeurs** ou
  **Enregistrer**.
- **Accès centralisé** (facultatif) : Keycloak (OIDC) et Active Directory (LDAPS), mêmes formulaires que la page
  Accès & sécurité (§ 7.1) ; **Passer** ou **Continuer**.
- **Sauvegarde planifiée** (facultatif) : destination (SMB, NFS ou SFTP), phrase de passe, quotidienne à 02:00 par
  défaut (heure, fréquence et rétention modifiables) ; **Tester la destination**, **Enregistrer** ou **Plus tard**.
- **Terminé** : récapitulatif (compte, double authentification, adresse, méthodes de connexion), puis le tableau de
  bord. Mot de passe venu de l'OVF : une fenêtre propose alors de le changer (« Plus tard » la ferme pour de bon).

Si le fichier de configuration fourni au premier démarrage contient déjà le compte (empreinte du mot de passe) avec
`totp: true` (valeur par défaut d'un fichier), l'interface demande ce mot de passe puis l'activation de la double
authentification ; avec `totp: false`, la connexion se fait par mot de passe.

**Écran de connexion** (assistant fini) : identifiant et mot de passe (comptes locaux, ou Active Directory s'il est
activé), code à 6 chiffres si le compte a la double authentification, bouton **Se connecter avec Keycloak** si
Keycloak est activé. Session : 8 h ; 5 échecs en 5 minutes depuis une adresse la bloquent 5 minutes (HTTP 429).

Les actions sensibles (supprimer, afficher les secrets CHAP, appliquer un fichier, réseau, alimentation, comptes,
certificat, mise à jour) redemandent une confirmation : code TOTP, ou mot de passe du compte local sans double
authentification, mot de passe Active Directory pour un compte AD ; un compte Keycloak doit s'être connecté depuis
moins de 15 minutes (sinon l'interface demande de se reconnecter, clé `auth.reauth`).

### Barre latérale, rôles et menu utilisateur

Une fois connecté, la navigation est dans la barre latérale :

| Groupe | Entrée | Rôle minimal |
|---|---|---|
| Bandothèque | Tableau de bord, Bibliothèques, Journal des commandes | Lecture |
| Administration | Accès & sécurité | Administrateur |
| | Réglages | Administrateur |
| | Système | Lecture (modifications : Administrateur) |
| | Mises à jour | Lecture (installer : Administrateur) |
| | Configuration | Administrateur |
| | Alertes | Administrateur |
| | Journaux | Administrateur |
| | Journal d'audit | Lecture |
| | Ports | Lecture |
| pied du menu | À propos | sans session |

Rôles : **Lecture** (consulter), **Opérateur** (en plus : créer, modifier, supprimer les bibliothèques, cartouches,
porte d'import / export), **Administrateur** (tout). Une entrée ou un bouton hors du rôle n'est pas affiché ; l'API
refuse de toute façon (HTTP 403, clé `acces.role`).

Menu utilisateur (en haut à droite) : **Mon compte**, **Langue** (Français / English), **Thème** (Automatique / Clair
/ Sombre), **À propos**, **Déconnexion**. Langue et thème sont mémorisés dans le navigateur (`kassette.lang`,
`kassette.theme`) ; à la première ouverture, langue du navigateur et thème du système, suivi en direct
(`prefers-color-scheme`). Le thème est posé avant le premier affichage (`theme.js` dans l'en-tête) : pas d'éclair
blanc. Les messages d'erreur de l'API suivent la langue choisie (en-tête `X-Kassette-Lang`, sinon
`Accept-Language`).

**Mon compte** (comptes locaux) : changer le mot de passe (mot de passe actuel demandé, toutes les sessions du compte
sont fermées), activer la double authentification (mot de passe, puis QR code et code) ou la désactiver (code valide
exigé). Comptes Keycloak et Active Directory : mot de passe et double authentification gérés par l'annuaire.

Les messages communs des appliances (connexion, enrôlement, compte, accès) sont renvoyés par l'API avec une clé
(`auth.refus`, `enrol.code_faux`, `compte.mdp_court`, `acces.role`…) et affichés par l'interface dans sa langue.

La page autonome des schémas (`docs/kassette-schemas.html`) a les mêmes sélecteurs de langue et de thème.

## 3. Bibliothèques

**Nouvelle bibliothèque** (tableau de bord ou page Bibliothèques) :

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

La page présente le journal des démons mhVTL (`vtllibrary@<id>`, `vtltape@<id>`), du gestionnaire TCMU, de
`mhvtl-fabrics` et du moteur kassette : chaque CDB SCSI reçu, décodé par mhVTL (`READ ELEMENT STATUS`, `MOVE
MEDIUM`, `LOAD/UNLOAD`, `WRITE`, `READ`…), les codes de sens renvoyés (`Key/ASC/ASCQ`), les chargements.

- filtre texte ;
- « Commandes SCSI et mouvements seulement » ;
- « Masquer les lectures d'inventaire de kassette » : la vue du robot interroge le changeur par `mtx status` sur le
  bouclage local de l'appliance ; ces commandes sont retirées du journal d'après leurs fenêtres horaires. Une commande
  d'un client reçue dans la même fenêtre (quelques dixièmes de seconde) est aussi masquée : décocher pour tout voir.

## 6. Fichier de configuration

Un seul fichier YAML ou JSON décrit toute l'appliance : système (nom, fuseau, NTP), réseau (dont domaines de recherche
`search`), administrateur (identifiant, empreinte scrypt du mot de passe, `totp` : double authentification exigée,
`true` par défaut), export iSCSI (portails, réseaux autorisés, nom de base), accès (Keycloak, Active Directory,
comptes locaux supplémentaires, clés SSH de maintenance), alertes, syslog, source des mises à jour, bibliothèques,
lecteurs, cartouches avec codes-barres et emplacements, initiateurs.

- Format : `format: kassette-config`, `version: 1`. Schéma JSON : [`kassette-config.schema.json`](kassette-config.schema.json)
  (généré depuis le modèle de validation par `tools/config-schema.py`, aussi servi par `/api/v1/config/schema`).
- Exemple complet commenté : [`exemples/kassette-config-exemple.yaml`](exemples/kassette-config-exemple.yaml)
  (phrase de passe de l'exemple : `exemple-phrase-de-passe`).
- Secrets (TOTP des comptes, secrets CHAP, secret du client Keycloak, mot de passe de liaison AD, mot de passe et
  jeton SMTP) : absents du fichier, ou chiffrés avec une phrase de passe
  (12 caractères au moins) : scrypt (N = 2^15, r = 8, p = 1) puis AES-256-GCM, données associées
  `kassette-config-file-1`.

Page **Configuration** :
1. **Exporter** : format, commentaire, phrase de passe facultative ; le fichier est téléchargé.
2. **Importer** : coller ou choisir un fichier, phrase de passe si besoin, **Aperçu** : sections modifiées et détail par
   bibliothèque (ajoutée, supprimée, forme changée, cartouches ajoutées / retirées).
3. Cocher les sections à appliquer (réseau et administrateur décochés par défaut), code TOTP (ou mot de passe du
   compte sans double authentification), **Appliquer**. Les
   bibliothèques dont la forme change redémarrent (même règle que la modification depuis l'interface).

API : `POST /api/v1/config/export`, `POST /api/v1/config/preview`, `POST /api/v1/config/apply` (anciens chemins
`/api/config/file/…` acceptés). Chaque export
et chaque application sont inscrits au journal d'audit.

Au premier démarrage, le fichier est lu depuis la propriété OVF / guestinfo `kassette.config`, ou depuis
`/etc/kassette/install-config.yaml` ; il est appliqué sans confirmation (personne n'est encore connecté), puis
effacé. Le compte rendu est gardé dans `/var/lib/kassette/config-firstboot.json`.

## 7. Administration

### 7.1 Accès & sécurité

- **Méthodes d'accès** : état de Keycloak (OIDC), Active Directory (LDAPS) et des comptes locaux (toujours actifs,
  secours).
- **Keycloak (OIDC)** : issuer (`https://…/realms/<realm>`), client (`kassette` par défaut), secret du client (client
  confidentiel), claim des groupes (`groups`), groupes → rôles (un groupe par ligne ; par défaut `dl-kassette-fc`
  Administrateur, `dl-kassette-rw` Opérateur, `dl-kassette-ro` Lecture). URI de redirection à déclarer dans le client
  Keycloak : `https://<adresse>/auth/callback`. Code d'autorisation avec PKCE, jeton d'identité vérifié (signature
  JWKS, audience, issuer, nonce). **Tester** lit la découverte `/.well-known/openid-configuration`.
- **Active Directory (LDAPS)** : serveurs `ldaps://…:636` (un par ligne, essayés dans l'ordre), base de recherche,
  compte de liaison et son mot de passe, attribut de l'identifiant (`sAMAccountName`), certificat de l'autorité (PEM,
  facultatif : sinon magasin du système), groupes → rôles. Les groupes sont lus récursivement
  (`LDAP_MATCHING_RULE_IN_CHAIN`). **Tester** se lie avec le compte de liaison, puis avec l'identifiant d'essai s'il
  est saisi et affiche le rôle obtenu. LDAP en clair refusé.
- **Comptes locaux** : liste (★ compte administrateur principal, celui de l'OVA / de l'enrôlement, réinitialisé depuis
  la console), rôle, double authentification, dernière connexion ; ajouter un compte (identifiant, rôle, mot de passe
  de 12 caractères au moins), supprimer (pas le compte principal), réinitialiser la double authentification d'un
  compte. Chaque utilisateur active sa double authentification depuis Mon compte.
- **Jetons d'API** : nom, rôle, durée (jours) ; la valeur (`kst_…`) n'est affichée qu'une fois, seule son empreinte
  SHA-256 est gardée ; révocation. Usage : `Authorization: Bearer kst_…`.
- **Accès SSH de maintenance** : clés autorisées du compte console `kassette-ops` (une par ligne, empreintes
  affichées). SSH : clés seulement.

### 7.2 Réglages

Export iSCSI : portails, réseaux sources autorisés (filtre nftables de `mhvtl-fabrics`), nom de base des cibles.

### 7.3 Système

**Machine** (nom d'hôte, système, version, durée de fonctionnement, charge, mémoire, heure et synchronisation NTP,
fuseau, serveurs NTP), **Réglages de la machine** (nom d'hôte, fuseau, NTP), **Réseau** (DHCP ou adresse fixe, carte,
passerelle, DNS, domaine de recherche ; confirmation demandée), **Certificat HTTPS** (sujet, émetteur, validité,
empreinte SHA-256, noms ; régénérer l'autosigné ou importer un certificat et sa clé PEM : la correspondance clé /
certificat est vérifiée, l'API redémarre deux secondes après), **Alimentation** (redémarrer, arrêter).

### 7.4 Mises à jour

Version installée, dernière version connue, notes. Quatre sources :

| Source | Lecture |
|---|---|
| GitHub (par défaut) | dernière release publique (`/repos/<propriétaire>/<dépôt>/releases/latest`), paquet `kassette_<v>_all.deb` et `SHA256SUMS` |
| GitLab | dernière release du projet (`/api/v4/projects/<chemin>/releases/permalink/latest`) |
| HTTP(S) | `latest.json` : `{"version", "url", "sha256", "notes"}` |
| Fichier | paquet `.deb` déposé depuis le poste (réseau isolé) |

**Vérifier** interroge la source (sur demande seulement : aucune connexion automatique). **Installer** télécharge le
paquet, contrôle son empreinte SHA-256 (refus sans empreinte), puis l'installe hors des services de kassette
(`systemd-run`, `apt-get install` du paquet, sans question : un fichier de configuration modifié sur place est gardé)
; journal d'installation affiché dans la page.

### 7.5 Configuration

Export / import du fichier de configuration (§ 6).

### 7.5 bis Sauvegarde de l'application

**Fichier de sauvegarde ≠ fichier de configuration.** Le fichier de configuration (§ 6) décrit une installation
(réglages choisis) pour la reproduire ou la documenter ; il ne porte ni historique, ni jetons, ni certificat, ni
journal d'audit. Le fichier de sauvegarde (`.kbak`) remet l'appliance **exactement** dans son état.

Contenu d'un fichier `kassette-<hôte>-<AAAAMMJJ-HHMMSS>-v<version>.kbak` :

| Élément | Détail |
|---|---|
| Configuration complète | bibliothèques, lecteurs, cartouches et codes-barres, emplacements recalés sur l'inventaire réel (porte d'import / export, lecteurs), numéros de série, initiateurs, export iSCSI (nom de base, portails, réseaux), système, réseau, accès, alertes, syslog, source des mises à jour |
| Secrets | TOTP des comptes, secrets CHAP, mot de passe AD, mot de passe SMTP, jeton OAuth 2.0, clé de signature des sessions |
| Comptes et jetons | comptes locaux, jetons d'API, état de l'assistant |
| Certificat HTTPS | certificat et clé |
| Historique | journal d'audit chaîné, état des alertes et des mises à jour, résultats des sauvegardes |
| Réglages de la sauvegarde | destination, planification, mot de passe de la destination, phrase de passe |
| mhVTL | `device.conf`, `library_contents.*`, `fabrics.conf` (cibles LIO, IQN, ACL, CHAP), `mhvtl.conf` : copie de contrôle, régénérée à la restauration |
| Données des cartouches | **exclues par défaut** (volumineuses, protégées par le logiciel de sauvegarde) ; option « Inclure les données des cartouches » |

Le journal des commandes SCSI est le journal système (journald) : il n'est pas dans le fichier.

Format commun des applis (norme du projet) : en-tête lisible (appli, version, date, hôte, empreinte), archive
tar + zstd chiffrée AES-256-GCM, clé scrypt (N=2^15, r=8, p=1) tirée d'une phrase de passe de 12 caractères au
moins, `manifest.json` et SHA-256 de chaque élément.

**Administration › Sauvegarde de l'application** :

- **État** : planification, prochaine exécution, dernière réussite, dernier échec (aussi au tableau de bord).
- **Sauvegarder maintenant** : fichier créé sur l'appliance (téléchargeable), envoyé aussi à la destination si
  coché.
- **Sauvegarde planifiée** : quotidienne (02:00 par défaut) ou hebdomadaire, rétention N fichiers (14 par défaut) sur
  la destination et sur l'appliance. Destinations : **SMB 2/3** (partage, dossier, compte, domaine facultatif),
  **NFS v3** (export, dossier ; sans montage), **SFTP** (port, compte, mot de passe). **Tester la destination** écrit,
  relit, liste puis efface un petit fichier. Le mot de passe de la destination et la phrase de passe sont gardés dans
  un fichier lisible du seul service kassette (`appbackup-secrets.json`, mode 0600, comme `secrets.json`) et ne sont
  jamais réaffichés. Une exécution manquée pendant un arrêt est faite une fois au redémarrage, sans rattrapage
  multiple.
- **Échec** : noté dans l'état, au journal d'audit (`appbackup.run.failed`), dans syslog (erreur) et remonté comme
  problème : courriel si les alertes sont réglées (§ 7.6), syslog distant s'il est réglé (§ 7.7).
- **Fichiers** : télécharger, restaurer, supprimer ; **Restaurer un fichier** envoyé depuis le poste ou pris sur un
  partage ; **Fichiers sur la destination** : liste et restauration.

**Restauration** : contrôle de l'appli, de la version (une sauvegarde d'une version plus récente est refusée : mettre
l'appliance à jour d'abord ; une version antérieure est relue par le modèle de la version installée), de la phrase de
passe et de l'intégrité ; **Aperçu** (hôte, version, date, bibliothèques, numéros de série) ; confirmation par le
code TOTP (ou le mot de passe du compte sans double authentification). L'état courant est d'abord sauvegardé
automatiquement (fichier `.kbak` sur l'appliance). Puis : services mhVTL arrêtés, état remis, cartouches recréées
(vierges, mêmes codes-barres, ou avec leurs données si le fichier les contient), bibliothèques et export iSCSI
redémarrés. Les initiateurs retrouvent les mêmes cibles : mêmes IQN (nom d'hôte de la sauvegarde), mêmes numéros de
série, codes-barres et secrets CHAP. Case **Reprendre aussi l'adresse réseau de la sauvegarde** : décochée, l'appliance
garde son adresse ; cochée, elle prend celle de l'appliance sauvegardée (éteindre celle-ci d'abord). Le certificat
restauré redémarre l'interface ; se reconnecter avec un compte de la sauvegarde.

**Depuis l'assistant** (appliance neuve) : **Restaurer une sauvegarde** sur le premier écran ; code d'enrôlement de la
console (ou compte de l'OVF), puis fichier du poste ou d'un partage (SMB, NFS, SFTP : **Lister les fichiers**), phrase
de passe, **Aperçu**, **Restaurer**.

API : `GET /api/v1/appbackup`, `GET|PUT /api/v1/appbackup/settings`, `POST /api/v1/appbackup/test`,
`GET|POST /api/v1/appbackup/destination`, `POST /api/v1/appbackup/run` (`{passphrase?, send, cartridges?, wait}`),
`GET|DELETE /api/v1/appbackup/files/<nom>`, `POST /api/v1/appbackup/upload?name=`, `POST /api/v1/appbackup/preview`,
`POST /api/v1/appbackup/restore` (`{source: local|destination, name, passphrase, network, totp|password}`) ;
assistant : `POST /api/v1/setup/restore/session|upload|destination|preview|apply`. Rôle administrateur ; chaque
action au journal d'audit.

Flux réseau sortants : 445/TCP (SMB), 111/TCP puis le port mountd du serveur puis 2049/TCP (NFS v3), 22/TCP (SFTP)
— page Ports.

### 7.6 Alertes

Courriel quand un problème apparaît et quand il est résolu (contrôle chaque minute), rapport quotidien ou
hebdomadaire. Problèmes surveillés : démons mhVTL arrêtés, export iSCSI en erreur, moteur injoignable, disque des
cartouches à moins de 10 % libres, chaîne d'audit rompue, dernière sauvegarde de l'application en échec, certificat expirant dans moins de 30 jours, mise à jour
disponible (dernier contrôle). Services d'envoi : relais SMTP (aucune authentification ou mot de passe), Gmail (mot de
passe d'application), Microsoft 365 et Outlook.com (mot de passe ou OAuth 2.0 : **Autoriser le compte** ouvre le flux
« code d'appareil » de Microsoft, le jeton de renouvellement est gardé chiffré dans `secrets.json`). Sécurité :
STARTTLS, TLS ou aucune. **Envoyer** un courriel d'essai.

### 7.7 Journaux

**Serveur syslog** : hôte, port, protocole UDP / TCP / TLS (certificat de l'autorité facultatif), sévérité minimale.
rsyslog envoie tous les messages de l'appliance au format RFC 5424 (`/etc/rsyslog.d/60-kassette-remote.conf`,
configuration contrôlée par `rsyslogd -N1` avant redémarrage) ; **Envoyer un message d'essai**. Le journal d'audit y
part aussi (`kassette-audit`). **Paquet de support** : archive `tar.gz` (configuration sans secrets, journal d'audit,
état, 5 000 dernières lignes du journal système) pour un diagnostic.

### 7.8 Journal d'audit

`/var/lib/kassette/audit.jsonl` ; chaque entrée porte l'acteur, la méthode (local, oidc, ad, jeton, console), le
résultat et l'empreinte SHA-256 de la précédente. Filtres **Tout / Réussis / Échecs / Changements / Connexions**,
**Vérifier la chaîne** (500 dernières entrées affichées).

### 7.9 Sécurité de l'appliance

- `kassette-api` (interface et API) tourne sous l'utilisateur non privilégié `kassette`, avec seulement la capacité
  d'ouvrir le port 443, système de fichiers en lecture seule sauf `/var/lib/kassette`.
- `kassette-agent` (root) n'écoute que sur `/run/kassette/agent.sock` (0660 root:kassette), vérifie l'identité du
  processus appelant (SO_PEERCRED) et n'exécute qu'une liste fermée d'opérations ; les commandes sont lancées sans
  shell, arguments validés.
- Secrets (TOTP, CHAP, secret du client Keycloak, mot de passe de liaison AD, mot de passe ou jeton SMTP) dans
  `secrets.json` (0600), jamais renvoyés par l'API (seulement « enregistré : oui / non »).
- En-têtes HTTP : CSP sans script ni style en ligne, HSTS, `no-store` sur l'API.
- API : `/api/v1/…` (les anciens chemins `/api/…` restent acceptés) ; erreurs `{"detail", "key"}`.

### 7.10 Mot de passe oublié : procédure de secours

La même pour toutes les appliances du projet :

1. Ouvrir la console de la VM, se connecter avec le **compte console** `kassette-ops`.
2. `sudo kassette-ctl reset-admin` : supprime le mot de passe et le secret TOTP du compte administrateur principal,
   ferme les sessions ouvertes, écrit un nouveau code d'enrôlement, réécrit la bannière et affiche le code ; entrée
   d'audit `admin.reset` (méthode `console`).
3. Ouvrir `https://<adresse>/` et reprendre la création du compte par code d'enrôlement (§ 2, « Mot de passe vide
   dans l'OVF »).

Le compte console `kassette-ops` prend au premier démarrage le mot de passe de la propriété `kassette.admin_password`.
Il ne peut pas se connecter par SSH avec un mot de passe (SSH : clés seulement, § 7.1) et n'a le droit `sudo` que sur
`/usr/sbin/kassette-ctl` (`/etc/sudoers.d/kassette-ops`, mot de passe du compte demandé). root reste verrouillé ;
aucun mot de passe n'est connu de l'éditeur. Mot de passe vide dans l'OVF : le compte console reste verrouillé (le
compte web créé par code d'enrôlement ne lui donne pas de mot de passe) ; pour garder un secours par la console,
renseigner `kassette.admin_password` au déploiement.

Autres commandes de la console : `sudo kassette-ctl enroll-code [--new]` (affiche ou renouvelle le code tant
qu'aucun compte n'existe), `sudo kassette-ctl version`, `sudo kassette-ctl status`.

## 7bis. Ports et À propos

La page **Ports** (section commune aux applis du projet) montre un schéma par façon de déployer — réseau unique ;
pare-feu devant l'administration (l'iSCSI reste dans la zone de sauvegarde) ; services externes facultatifs —, chaque
flux étant une flèche étiquetée « port/protocole » partant de qui ouvre la connexion (TCP trait plein, UDP tireté,
pastille en tirets : facultatif), puis le tableau Source → Destination | Port | Protocole avec un bouton **Copier**.
Le même contenu est dans [`ports.md`](ports.md) (anglais : [`ports.en.md`](ports.en.md)) et la page autonome
[`ports.html`](ports.html), générés par `tools/docs/schema-ports.py` depuis la source unique
`tools/docs/ports_data.py`. Le pare-feu nftables livré n'ouvre que les ports d'entrée ci-dessous.

En entrée : 443/TCP (interface, TLS), 3260/TCP (iSCSI, CHAP, données non chiffrées), 22/TCP (SSH de maintenance,
clés seulement, facultatif). En sortie : DNS 53/UDP+TCP, NTP 123/UDP, DHCP 68→67/UDP et DHCPv6 546→547/UDP en mode
DHCP ; selon les réglages : HTTPS 443/TCP (Keycloak, vérification et téléchargement des mises à jour, jetons
Microsoft), LDAPS 636/TCP (Active Directory), SMTP 25/465/587/TCP (alertes), syslog 514/UDP ou TCP, 6514/TCP (TLS).
Les mises à jour ne sont cherchées que sur demande.

La page **À propos** (pied de la barre latérale et menu utilisateur, accessible sans connexion ; bouton **Vérifier
les mises à jour** une fois connecté) donne la version du paquet et de l'OVA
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
| `kassette-api` | FastAPI + interface (HTML / CSS / JS sans dépendance, icônes Lucide ISC), HTTPS 443 ; sessions, rôles, jetons, Keycloak (PyJWT), Active Directory (ldap3), alertes (smtplib, thread de contrôle chaque minute), mises à jour |
| `kassette-agent` | moteur root : syslog distant (rsyslog), clés SSH de maintenance, certificat HTTPS, installation des mises à jour ; génère `device.conf`, `library_contents.<id>`, `fabrics.conf`, crée les cartouches (`mktape`), pilote la porte (`vtlcmd`), lit l'inventaire (`mtx` sur `tcm_loop`), l'état de l'export (`mhvtl-fabrics status`) et le journal |
| `kassette-firstboot` | disque des cartouches, fichier de configuration ou propriétés OVF du premier démarrage, certificat, bannière de la console (code d'enrôlement) |
| `kassette-firewall` | nftables : 22, 443, 3260 |
| mhVTL | `vtllibrary@<id>` (changeur), `vtltape@<id>` (lecteurs), `mhvtl-tcmu-handler`, `mhvtl-fabrics` (cibles LIO, ACL, CHAP) |

Correspondances : bibliothèque d'identifiant `10` → changeur mhVTL `10`, lecteurs `11` à `18` ; cible iSCSI
`<base>.<nom>` ; série du changeur `KS<4 hex de machine-id><n>L0`, lecteur `…D<n>`. Données d'état :
`/var/lib/kassette/config.json` (configuration sans secrets), `secrets.json` (0600), `auth.json` (état des sessions,
comptes : dernière connexion), `tokens.json` (empreintes des jetons), `alerts-state.json`, `updates-state.json`,
`audit.jsonl`, `tls/`.

## 10. Limites de la version 0.3

- Profils de changeur : IBM 03584L32 et générique ; lecteurs IBM seulement (profils HPE et STK : phase 2).
- Pas de coffre virtuel, de statistiques, d'injection de pannes, de délais mécaniques ni de LTFS (phases 2 à 4).
- Alertes Gmail : mot de passe d'application seulement (pas d'OAuth 2.0 Google ; OAuth 2.0 pour Microsoft 365 et
  Outlook.com).
- Keycloak : la confirmation des actions sensibles se fait par une connexion de moins de 15 minutes (pas de
  ré-authentification forcée dans la fenêtre Keycloak).
- Les messages communs des appliances (connexion, enrôlement, compte) sont traduits par l'interface à partir de leur
  clé ; les autres messages de l'API (bibliothèques, cartouches, réseau) restent écrits en anglais dans le code et
  traduits en français par l'API (`kassette/messages.py`).
- Sauvegarde de l'application : sans les données des cartouches (défaut), les cartouches sont recréées vierges ; la
  copie des données à chaud n'est cohérente que si aucun logiciel n'écrit sur les lecteurs pendant la sauvegarde.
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
secrets chiffrés, TOTP RFC 6238, analyse de `mtx status`, traductions, accès administrateur : propriétés OVF, premier
accès avec et sans double authentification, QR code, profil, messages communs, bannière ; administration : assistant
par étapes, rôles, comptes locaux, jetons d'API, rôles par groupes Keycloak / AD, connexion AD, alias `/api/v1`,
alertes, syslog, mises à jour). Captures et parcours réels dans un navigateur : `tools/ui.py acces` (enrôlement,
TOTP, mot de passe de l'OVF) et `tools/ui.py admin` (pages d'administration, menu utilisateur, Mon compte), en
français et anglais, clair et sombre.

Propriétés OVF : déclarées sur la VM de construction avant l'export (`tools/vsphere.py export-ova --version <v>`,
options vApp), puis la `ProductSection` du descripteur exporté est réécrite depuis la même table : libellés et
descriptions en français avec `ovf:msgid`, version anglaise dans `<Strings xml:lang="en-US">`, type booléen pour
`kassette.admin_totp`.

Traductions : `python3 tools/i18n-check.py` (lancé aussi par les tests) vérifie que chaque clé de l'interface existe en
anglais et en français avec les mêmes paramètres, qu'aucune clé n'est inutilisée, qu'aucun texte n'est écrit en dur
dans `app.js`, `robot.js` ou `index.html` (exceptions techniques : `tools/i18n-allow.json`), que chaque texte des
schémas générés porte `data-fr` et `data-en`, et que chaque message d'erreur du code Python a sa traduction française
dans `kassette/messages.py`. Contrôle dans un vrai navigateur (thème posé avant l'affichage, suivi du système en
direct, choix mémorisés, erreur de l'API en français) : `tools/ui.py theme-check https://<appliance>`.
