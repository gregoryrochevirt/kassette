"""Messages d'erreur de l'API en français. Les messages sont écrits en anglais dans le code ; l'API les traduit
quand l'interface demande le français (en-tête X-Kassette-Lang: fr, sinon Accept-Language). Chaque entrée : motif
(expression régulière sur le message anglais complet) → modèle français ({0}, {1}… = groupes du motif).
tools/i18n-check.py vérifie que chaque message du code a une entrée."""
from __future__ import annotations

import re

FR: list[tuple[str, str]] = [
    # authentification, installation
    (r'too many failed attempts, retry in a few minutes', 'trop d\'échecs, réessayez dans quelques minutes'),
    (r'invalid username, password or code', 'identifiant, mot de passe ou code incorrect'),
    (r'authentication required', 'connexion requise'),
    (r'a valid TOTP code is required for this action', 'un code TOTP valide est demandé pour cette action'),
    (r'already configured', 'déjà configurée'),
    (r'invalid setup code \(shown on the appliance console\)', 'code d\'installation incorrect (affiché sur la console de l\'appliance)'),
    (r'invalid username or password', 'identifiant ou mot de passe incorrect'),
    (r'no setup in progress', 'aucune installation en cours'),
    (r'invalid TOTP code', 'code TOTP incorrect'),
    (r'password: 12 characters at least', 'mot de passe : 12 caractères au moins'),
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
    (r'changer not found on the local loopback \(library stopped\?\)', 'changeur absent du bouclage local (bibliothèque arrêtée ?)'),
    # système, réseau
    (r'invalid NTP server: (.+)', 'serveur NTP invalide : {0}'),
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
