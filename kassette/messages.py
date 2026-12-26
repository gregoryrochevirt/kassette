"""Messages d'erreur de l'API en français. Les messages sont écrits en anglais dans le code ; l'API les traduit
quand l'interface demande le français (en-tête X-Kassette-Lang: fr, sinon Accept-Language). Chaque entrée : motif
(expression régulière sur le message anglais complet) → modèle français ({0}, {1}… = groupes du motif).
tools/i18n-check.py vérifie que chaque message du code a une entrée.

Messages communs des appliances (compte, double authentification, enrôlement, console : règle
docs/socle-appliances-acces-admin.md du workspace, § 4) : MSG, clé commune → (français, anglais). L'API les renvoie
avec leur clé ({"detail": texte, "key": clé}) ; l'interface les affiche dans sa langue à partir de la clé."""
from __future__ import annotations

import re

MSG: dict[str, tuple[str, str]] = {
    'auth.refus': ('Identifiant, mot de passe ou code refusé.', 'Invalid user name, password or code.'),
    'auth.totp_requis': ('Saisir le code à 6 chiffres de l\'application d\'authentification.',
                         'Enter the 6-digit code from the authenticator app.'),
    'auth.totp_faux': ('Code incorrect : vérifier l\'heure du téléphone, puis réessayer.',
                       'Incorrect code: check the phone\'s clock, then try again.'),
    'auth.trop_essais': ('Trop d\'échecs : réessayer dans 5 minutes.', 'Too many failed attempts: try again in 5 minutes.'),
    'auth.session': ('Session expirée : se reconnecter.', 'Session expired: sign in again.'),
    'enrol.code_faux': ('Code d\'enrôlement incorrect (affiché sur la console de la VM).',
                        'Incorrect enrolment code (shown on the VM console).'),
    'enrol.deja_fait': ('Le compte administrateur existe déjà.', 'The administrator account already exists.'),
    'enrol.expire': ('Session d\'enrôlement expirée : recommencer.', 'Enrolment session expired: start again.'),
    'compte.identifiant': ('Identifiant : 3 à 32 caractères, minuscule en tête, puis minuscules, chiffres, « _ » ou « - ».',
                           'User name: 3 to 32 characters, lowercase letter first, then lowercase letters, digits, "_" or "-".'),
    'compte.mdp_court': ('Mot de passe : 12 caractères minimum.', 'Password: at least 12 characters.'),
    'compte.mdp_differents': ('Les deux mots de passe diffèrent.', 'The two passwords differ.'),
    'compte.mdp_actuel': ('Mot de passe actuel incorrect.', 'Current password is incorrect.'),
    'compte.mdp_change': ('Mot de passe changé.', 'Password changed.'),
    'totp.active': ('Double authentification activée.', 'Two-factor authentication enabled.'),
    'totp.desactive': ('Double authentification désactivée.', 'Two-factor authentication disabled.'),
    'totp.secret': ('À saisir dans l\'application si le QR code ne peut pas être scanné.',
                    'Enter it in the app if the QR code cannot be scanned.'),
    'console.reset': ('Compte administrateur réinitialisé ; nouveau code d\'enrôlement : {code}',
                      'Administrator account reset; new enrolment code: {code}'),
    'console.ovf_refuse': ('Mot de passe de l\'OVF refusé ({raison}) : code d\'enrôlement affiché ci-dessous.',
                           'OVF password rejected ({reason}): enrolment code shown below.'),
    # socle d'administration des applis locales (docs/socle-administration-applis.md)
    'auth.reauth': ('Confirmer avec le mot de passe ou le code TOTP.', 'Confirm with your password or TOTP code.'),
    'acces.role': ('Droits insuffisants : rôle {role} requis.', 'Insufficient rights: {role} role required.'),
    'acces.pas_local': ('Réservé aux comptes locaux.', 'Local accounts only.'),
    'acces.compte_inconnu': ('Compte local inconnu.', 'Unknown local account.'),
    'acces.compte_existe': ('Ce compte local existe déjà.', 'This local account already exists.'),
    'acces.dernier_admin': ('Le compte administrateur principal ne peut pas être supprimé.',
                            'The main administrator account cannot be deleted.'),
    'acces.aucun_groupe': ('{utilisateur} : aucun groupe ne donne de rôle sur kassette.',
                           '{utilisateur}: no group grants a role on kassette.'),
    'acces.oidc_inactif': ('Connexion Keycloak désactivée.', 'Keycloak sign-in is disabled.'),
    'acces.oidc_incomplet': ('Keycloak : renseigner l\'issuer.', 'Keycloak: enter the issuer.'),
    'acces.oidc_erreur': ('Keycloak : {raison}', 'Keycloak: {reason}'),
    'acces.ad_incomplet': ('Active Directory : renseigner les serveurs et la base de recherche.',
                           'Active Directory: enter the servers and the search base.'),
    'acces.ad_erreur': ('Active Directory : {raison}', 'Active Directory: {reason}'),
    'alertes.incomplet': ('Alertes : renseigner le serveur d\'envoi et au moins un destinataire.',
                          'Alerts: enter the sending server and at least one recipient.'),
    'alertes.envoi': ('Envoi de l\'e-mail impossible : {raison}', 'Cannot send the e-mail: {reason}'),
    'alertes.oauth_absent': ('OAuth 2.0 : enregistrer le serveur Microsoft (client, locataire) puis autoriser le compte.',
                             'OAuth 2.0: save the Microsoft server (client, tenant), then authorise the account.'),
    'maj.source': ('Source des mises à jour injoignable : {raison}', 'Update source unreachable: {reason}'),
    'maj.url': ('Renseigner l\'URL de la source.', 'Enter the URL of the source.'),
    'maj.aucune': ('Aucune mise à jour disponible.', 'No update available.'),
    'maj.empreinte': ('Empreinte SHA-256 du paquet absente ou fausse : installation refusée.',
                      'SHA-256 checksum of the package missing or wrong: installation refused.'),
    'sauvegarde.phrase_absente': ('Phrase de passe des sauvegardes à saisir (12 caractères au moins).',
                                  'Enter the backup passphrase (at least 12 characters).'),
    'sauvegarde.en_cours': ('Une sauvegarde ou une restauration est déjà en cours.',
                            'A backup or a restore is already running.'),
    'sauvegarde.destination_absente': ('Aucune destination de sauvegarde réglée.', 'No backup destination set.'),
    'sauvegarde.introuvable': ('Fichier de sauvegarde introuvable.', 'Backup file not found.'),
    'maj.fichier': ('Fichier attendu : kassette_<version>_all.deb.', 'Expected file: kassette_<version>_all.deb.'),
}


def text(key: str, lang: str = 'fr', **params) -> str:
    """Texte d'un message commun dans la langue demandée ({raison} et {reason} désignent le même paramètre)."""
    fr, en = MSG[key]
    s = en if lang == 'en' else fr
    p = dict(params)
    if 'raison' in p:
        p.setdefault('reason', p['raison'])
    if 'reason' in p:
        p.setdefault('raison', p['reason'])
    return s.format(**p)


def bilingue(key: str, **params) -> str:
    """« français / anglais » (console, journaux)."""
    return f"{text(key, 'fr', **params)} / {text(key, 'en', **params)}"


FR: list[tuple[str, str]] = [
    # authentification, installation : messages communs (MSG ci-dessus)
    (r'password: 12 characters at least', 'mot de passe : 12 caractères au moins'),
    # administration (accès, système, journaux, mises à jour)
    (r'rsyslog is not installed', 'rsyslog n\'est pas installé'),
    (r'no remote syslog server configured', 'aucun serveur syslog distant réglé'),
    (r'maintenance account not found', 'compte de maintenance introuvable'),
    (r'PEM certificate and private key expected', 'certificat et clé privée PEM attendus'),
    (r'the private key does not match the certificate', 'la clé privée ne correspond pas au certificat'),
    (r'invalid package name', 'nom de paquet invalide'),
    (r'invalid package version', 'version de paquet invalide'),
    (r'package not found', 'paquet introuvable'),
    (r'not a kassette package', 'ce n\'est pas un paquet kassette'),
    (r'invalid host', 'hôte invalide'),
    (r'token not found', 'jeton introuvable'),
    (r'invalid group: (.+)', 'groupe invalide : {0}'),
    (r'invalid LDAPS server: (.+)', 'serveur LDAPS invalide : {0}'),
    (r'invalid SSH public key', 'clé publique SSH invalide'),
    (r'invalid e-mail address: (.+)', 'adresse e-mail invalide : {0}'),
    # bibliothèques et cartouches
    (r'library not found', 'bibliothèque introuvable'),
    (r'license file not found', 'fichier de licence introuvable'),
    (r'version not available', 'version non disponible'),
    (r'a library with this name already exists', 'une bibliothèque porte déjà ce nom'),
    (r'nine libraries at most', 'neuf bibliothèques au plus'),
    (r'more cartridges than storage slots', 'plus de cartouches que d\'emplacements'),
    (r'barcodes already used: (.+)', 'codes-barres déjà utilisés : {0}'),
    (r'invalid change: (.+)', 'modification refusée : {0}'),
    (r'type the library name to confirm', 'saisir le nom de la bibliothèque pour confirmer'),
    (r'only (\d+) free slots', 'seulement {0} emplacements libres'),
    (r'invalid barcode', 'code-barres invalide'),
    (r'type the barcode to confirm', 'saisir le code-barres pour confirmer'),
    (r'cartridge not found', 'cartouche introuvable'),
    (r'barcode required', 'code-barres requis'),
    (r'(\S+) belongs to library (\S+)', '{0} appartient à la bibliothèque {1}'),
    (r'(\S+) is already in the library \(slot (.+)\)', '{0} est déjà dans la bibliothèque (emplacement {1})'),
    (r'invalid settings: (.+)', 'réglages refusés : {0}'),
    (r'duplicate barcode: (\S+)', 'code-barres en double : {0}'),
    (r'(\S+): slot (\d+) beyond (\d+)', '{0} : emplacement {1} au-delà de {2}'),
    (r'slot (\d+) used twice', 'emplacement {0} occupé deux fois'),
    (r'(\S+): a cleaning cartridge starts with CLN', '{0} : une cartouche de nettoyage commence par CLN'),
    (r'(\S+): suffix (\S+) does not match (\S+) \((\w+), expected (\S+)\)',
     '{0} : suffixe {1} incompatible avec {2} ({3}, attendu {4})'),
    (r'duplicate initiator: (\S+)', 'initiateur en double : {0}'),
    (r'capacity beyond the native capacity of (\S+) \((\d+) MB\)', 'capacité au-delà de la capacité native {0} ({1} Mo)'),
    (r'invalid CHAP key: (.+)', 'clé CHAP invalide : {0}'),
    (r'CHAP secret: 12 to 255 printable characters without spaces', 'secret CHAP : 12 à 255 caractères imprimables sans blanc'),
    (r'missing CHAP secret for (\S+) \((.+)\)', 'secret CHAP manquant pour {0} ({1})'),
    (r'duplicate library identifier: (\d+)', 'identifiant de bibliothèque en double : {0}'),
    (r'duplicate library name: (\S+)', 'nom de bibliothèque en double : {0}'),
    (r'barcode (\S+) in two libraries \((.+)\)', 'code-barres {0} dans deux bibliothèques ({1})'),
    (r'prefix: 1 to 5 capital letters', 'préfixe : 1 à 5 lettres majuscules'),
    (r'range out of bounds \((\d+) numbers at most with this prefix\)', 'plage hors limites ({0} numéros au plus avec ce préfixe)'),
    (r'a cleaning cartridge has the CLN prefix', 'une cartouche de nettoyage a le préfixe CLN'),
    (r'initiators connected \((.+)\): disconnect them or force', 'initiateurs connectés ({0}) : déconnectez-les ou forcez'),
    (r'library required to create the cartridge', 'bibliothèque requise pour créer la cartouche'),
    (r'invalid cartridge type', 'type de cartouche invalide'),
    (r'library still configured: (.+)', 'bibliothèque encore configurée : {0}'),
    (r'identifier out of bounds', 'identifiant hors limites'),
    (r'invalid work folder', 'dossier de travail invalide'),
    (r'changer not found on the local loopback \(library stopped\?\)', 'changeur absent du bouclage local (bibliothèque arrêtée ?)'),
    # système, réseau
    (r'invalid NTP server: (.+)', 'serveur NTP invalide : {0}'),
    (r'invalid search domain: (.+)', 'domaine de recherche invalide : {0}'),
    (r'address required in static mode', 'adresse requise en mode fixe'),
    (r'IPv4 address with prefix expected \(e\.g\. 192\.0\.2\.10/24\)', 'adresse IPv4 avec préfixe attendue (ex. 192.0.2.10/24)'),
    (r'the gateway must be in the network of the address', 'la passerelle doit être dans le réseau de l\'adresse'),
    (r'invalid port: (.+)', 'port invalide : {0}'),
    (r'network card not found: (.+)', 'carte réseau absente : {0}'),
    (r'no network card', 'aucune carte réseau'),
    (r'action: reboot or poweroff', 'action : reboot ou poweroff'),
    # fichier de configuration
    (r'file too large \(4 MiB max\)', 'fichier trop gros (4 Mio au plus)'),
    (r'unreadable file: (.+)', 'fichier illisible : {0}'),
    (r'a mapping is expected at the top level', 'un dictionnaire est attendu au premier niveau'),
    (r'format: kassette-config expected', 'format : kassette-config attendu'),
    (r'invalid configuration: (.+)', 'configuration invalide : {0}'),
    (r'unknown section: (.+)', 'section inconnue : {0}'),
    (r'passphrase: 12 characters at least', 'phrase de passe : 12 caractères au moins'),
    (r'the file holds encrypted secrets: passphrase required', 'le fichier contient des secrets chiffrés : phrase de passe requise'),
    (r'wrong passphrase or altered secrets', 'phrase de passe incorrecte ou secrets altérés'),
    # moteur
    (r'kassette-agent unreachable: (.+)', 'kassette-agent injoignable : {0}'),
    (r'invalid answer from kassette-agent', 'réponse invalide de kassette-agent'),
    (r'agent error', 'erreur du moteur'),
    (r'program not found: (.+)', 'programme absent : {0}'),
    (r'timeout: (.+)', 'délai dépassé : {0}'),
    (r'configuration refused: (.+)', 'configuration refusée : {0}'),
    (r'chap: mapping of strings expected', 'chap : dictionnaire de chaînes attendu'),
    (r'unknown action: (.+)', 'action inconnue : {0}'),
    (r'unknown operation: (.+)', 'opération inconnue : {0}'),
    (r'args: object expected', 'args : objet attendu'),
    (r'since: timestamp in microseconds expected', 'since : horodatage en microsecondes attendu'),
    # messages de validation de pydantic (champ : message)
    (r'Field required', 'champ requis'),
    (r'Value error, (.+)', '{0}'),
    (r'String should match pattern \'(.+)\'', 'le texte doit correspondre au motif {0}'),
    (r'String should have at least (\d+) characters?', '{0} caractère(s) au moins'),
    (r'String should have at most (\d+) characters?', '{0} caractère(s) au plus'),
    (r'Input should be greater than or equal to (\S+)', 'valeur supérieure ou égale à {0} attendue'),
    (r'Input should be less than or equal to (\S+)', 'valeur inférieure ou égale à {0} attendue'),
    (r'Input should be a valid integer.*', 'nombre entier attendu'),
    (r'Input should be a valid string', 'texte attendu'),
    (r'Input should be a valid boolean.*', 'oui / non attendu'),
    (r'Input should be (.+)', 'valeur attendue : {0}'),
    (r'Extra inputs are not permitted', 'champ inconnu'),
    (r'List should have at most (\d+) items? after validation.*', '{0} élément(s) au plus'),
    (r'List should have at least (\d+) items? after validation.*', '{0} élément(s) au moins'),
]
_COMPILED = [(re.compile(p + r'\Z'), m) for p, m in FR]


def to_fr(msg: str) -> str:
    """Traduction française d'un message anglais ; « a ; b » et « champ : message » traduits par morceaux ;
    message inconnu (sortie d'un programme externe, par exemple) rendu tel quel."""
    if not isinstance(msg, str):
        return msg
    if '\n' in msg:
        return '\n'.join(to_fr(x) for x in msg.split('\n'))
    for rx, tpl in _COMPILED:
        m = rx.match(msg)
        if m:
            return tpl.format(*[to_fr(g) if g else g for g in m.groups()])
    if ': ' in msg:   # « champ : message » (validation) ou « contexte: message »
        head, tail = msg.split(': ', 1)
        t2 = to_fr(tail)
        if t2 != tail:
            return f'{head} : {t2}'
    return msg


def lang_of(headers) -> str:
    v = (headers.get('x-kassette-lang') or '').lower()
    if v in ('fr', 'en'):
        return v
    al = (headers.get('accept-language') or '').lower()
    return 'fr' if al.startswith('fr') else 'en'


def localize(detail, lang: str):
    if isinstance(detail, dict) and detail.get('key') in MSG:   # message commun : texte de la langue + clé
        return text(detail['key'], lang, **(detail.get('params') or {}))
    if lang != 'fr':
        return detail
    if isinstance(detail, str):
        return to_fr(detail)
    if isinstance(detail, list):   # erreurs de validation de FastAPI
        out = []
        for e in detail:
            if isinstance(e, dict) and 'msg' in e:
                e = dict(e, msg=to_fr(e['msg']))
            out.append(e)
        return out
    return detail
