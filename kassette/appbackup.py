"""Sauvegarde de l'application : fichier .kbak (norme commune des applis, docs/norme-sauvegarde-applis.md).

Le fichier de sauvegarde n'est pas le fichier de configuration : la configuration décrit une installation (réglages
choisis), la sauvegarde remet l'appliance exactement dans son état (bases complètes, comptes, jetons, certificats,
clés, secrets, historique).

Format .kbak v1 (figé par la norme, commun à toutes les applis, octet pour octet) :
  1. b"KBAK1\\n" (6 octets) ;
  2. en-tête JSON sur une ligne UTF-8 terminée par \\n, clés dans cet ordre :
     {"format":1,"app":…,"version":…,"created":…,"host":…,"sha256":"<hex de l'archive tar.zst en clair>",
      "kdf":{"name":"scrypt","log_n":15,"r":8,"p":1,"salt":"<base64 16 octets>"},
      "cipher":{"name":"AES-256-GCM","nonce":"<base64 12 octets>"}}
  3. le reste : archive tar + zstd chiffrée AES-256-GCM en un seul message (étiquette de 16 octets en fin), clé =
     scrypt(phrase UTF-8, sel, N=2^15, r=8, p=1, 32 octets), données authentifiées = octets exacts de la ligne
     d'en-tête sans le \\n ;
  4. dans le tar : manifest.json en premier ({"app","version","created","host","files":[{"path","size","sha256"}]})
     puis les éléments sous data/….
Lecture : magique, app, version <= installée, déchiffrement (échec = phrase fausse ou fichier altéré), sha256 de
l'archive = en-tête, sha256 et taille de chaque élément = manifeste. Rien n'est extrait avant la vérification de
l'étiquette GCM et de l'empreinte de l'archive.

Destinations des sauvegardes planifiées : SMB 2/3 (smbclient), NFS v3 (libnfs, sans montage ni droit root), SFTP
(OpenSSH sftp + sshpass). Module autonome (bibliothèque standard, cryptography ; zstandard si présent, sinon la
commande zstd), commun à kbmc, kassette et kigrate.
"""
from __future__ import annotations

import base64
import ctypes
import ctypes.util
import datetime as _dt
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import threading
from typing import Callable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

try:                                    # paquet Debian python3-zstandard
    import zstandard as _zstd
except ImportError:                     # pragma: no cover - dépend de l'environnement
    _zstd = None

MAGIC = b'KBAK1\n'
FORMAT = 1
EXTENSION = '.kbak'
BLOC = 1 << 20                          # taille des lectures / écritures en flux
ETIQUETTE = 16                          # étiquette AES-256-GCM en fin de fichier
SCRYPT = {'log_n': 15, 'r': 8, 'p': 1}
DONNEES = 'data/'                       # préfixe des éléments dans l'archive
EXTRA = 'data/kbak-extra.json'          # informations propres à l'appli (options de la sauvegarde), facultatif
PHRASE_MIN = 12
RETENTION_DEFAUT = 14
HEURE_DEFAUT = '02:00'
PORTS_DESTINATION = {'smb': 445, 'nfs': 2049, 'sftp': 22}

MESSAGES = {
    'magic': ("Ce fichier n'est pas une sauvegarde .kbak.", 'This file is not a .kbak backup.'),
    'entete': ("En-tête de sauvegarde illisible.", 'Unreadable backup header.'),
    'phrase': ("Phrase de passe incorrecte, ou fichier altéré.", 'Wrong passphrase, or the file was altered.'),
    'tronque': ("Fichier de sauvegarde incomplet (tronqué).", 'Incomplete (truncated) backup file.'),
    'integrite': ("Contrôle d'intégrité en échec : {detail}.", 'Integrity check failed: {detail}.'),
    'appli': ("Cette sauvegarde vient de {appli}, pas de {attendu}.", 'This backup comes from {appli}, not {attendu}.'),
    'version': ("Sauvegarde de la version {version}, plus récente que la version installée {installee} : mettre "
                "l'appliance à jour d'abord.",
                'Backup made by version {version}, newer than the installed version {installee}: update the '
                'appliance first.'),
    'phrase_courte': ("Phrase de passe trop courte ({min} caractères au moins).",
                      'Passphrase too short (at least {min} characters).'),
    'champ': ("Valeur invalide : {champ}.", 'Invalid value: {champ}.'),
    'destination': ("Destination injoignable ou refusée : {detail}", 'Destination unreachable or refused: {detail}'),
    'outil': ("Outil absent de l'appliance : {outil}.", 'Tool missing on the appliance: {outil}.'),
    'nom': ("Nom de fichier de sauvegarde invalide.", 'Invalid backup file name.'),
}


class ErreurSauvegarde(Exception):
    """Erreur avec un code (clé de MESSAGES) et des paramètres ; message() la rend en français ou en anglais."""

    def __init__(self, code: str, **params):
        self.code = code
        self.params = params
        super().__init__(self.message('fr'))

    def message(self, langue: str = 'fr') -> str:
        fr, en = MESSAGES.get(self.code, ('{detail}', '{detail}'))
        modele = en if str(langue).lower().startswith('en') else fr
        try:
            return modele.format(**self.params)
        except (KeyError, IndexError):
            return modele


# ---------------------------------------------------------------------------------------------------------------
# Noms, dates, versions

def _maintenant() -> _dt.datetime:
    return _dt.datetime.now().astimezone()


def nom_fichier(appli: str, hote: str, version: str, quand: _dt.datetime | None = None) -> str:
    """<appli>-<nom d'hôte>-<AAAAMMJJ-HHMMSS>-v<version>.kbak (heure locale de l'appliance)."""
    quand = quand or _maintenant()
    h = re.sub(r'[^A-Za-z0-9.-]+', '-', hote or 'appliance').strip('-.') or 'appliance'
    return f'{appli}-{h}-{quand.strftime("%Y%m%d-%H%M%S")}-v{version}{EXTENSION}'


NOM_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.kbak$')


def nom_valide(nom: str) -> str:
    if not isinstance(nom, str) or not NOM_RE.match(nom) or '..' in nom:
        raise ErreurSauvegarde('nom')
    return nom


def version_tuple(v: str) -> tuple:
    parts = []
    for morceau in re.split(r'[.+-]', str(v)):
        if morceau.isdigit():
            parts.append(int(morceau))
        else:
            break
    return tuple(parts) or (0,)


# ---------------------------------------------------------------------------------------------------------------
# Clé, chiffrement

def deriver_cle(phrase: str, sel: bytes, log_n: int = SCRYPT['log_n'], r: int = SCRYPT['r'],
                p: int = SCRYPT['p']) -> bytes:
    return hashlib.scrypt(phrase.encode('utf-8'), salt=sel, n=1 << log_n, r=r, p=p, maxmem=1 << 30, dklen=32)


def verifier_phrase(phrase: str) -> str:
    if not isinstance(phrase, str) or len(phrase) < PHRASE_MIN:
        raise ErreurSauvegarde('phrase_courte', min=PHRASE_MIN)
    return phrase


def ligne_entete(*, app: str, version: str, created: str, host: str, sha256: str, sel: bytes, nonce: bytes) -> bytes:
    """Ligne d'en-tête (sans le \\n) : clés dans l'ordre de la norme, JSON compact, UTF-8."""
    entete = {'format': FORMAT, 'app': app, 'version': version, 'created': created, 'host': host, 'sha256': sha256,
              'kdf': {'name': 'scrypt', 'log_n': SCRYPT['log_n'], 'r': SCRYPT['r'], 'p': SCRYPT['p'],
                      'salt': base64.b64encode(sel).decode()},
              'cipher': {'name': 'AES-256-GCM', 'nonce': base64.b64encode(nonce).decode()}}
    return json.dumps(entete, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def chiffrer_flux(entree, sortie, cle: bytes, nonce: bytes, aad: bytes):
    """AES-256-GCM en un seul message (flux), étiquette de 16 octets écrite à la fin."""
    enc = Cipher(algorithms.AES(cle), modes.GCM(nonce)).encryptor()
    enc.authenticate_additional_data(aad)
    for morceau in iter(lambda: entree.read(BLOC), b''):
        sortie.write(enc.update(morceau))
    sortie.write(enc.finalize())
    sortie.write(enc.tag)


def _dechiffrer_flux(entree, longueur: int, etiquette: bytes, sortie, cle: bytes, nonce: bytes, aad: bytes) -> str:
    """Déchiffre `longueur` octets vers `sortie` ; rend le sha256 du clair. L'appelant n'utilise le clair qu'après
    le retour (étiquette vérifiée par finalize)."""
    dec = Cipher(algorithms.AES(cle), modes.GCM(nonce, etiquette)).decryptor()
    dec.authenticate_additional_data(aad)
    h = hashlib.sha256()
    reste = longueur
    while reste > 0:
        morceau = entree.read(min(BLOC, reste))
        if not morceau:
            raise ErreurSauvegarde('tronque')
        reste -= len(morceau)
        clair = dec.update(morceau)
        h.update(clair)
        sortie.write(clair)
    try:
        fin = dec.finalize()
    except InvalidTag:
        raise ErreurSauvegarde('phrase') from None
    h.update(fin)
    sortie.write(fin)
    return h.hexdigest()


# ---------------------------------------------------------------------------------------------------------------
# Compression zstd (module zstandard, sinon commande zstd)

def _utiliser_module() -> bool:
    return _zstd is not None and not os.environ.get('KBAK_ZSTD_CLI')


class _ZstdEcriture(io.RawIOBase):
    def __init__(self, sortie):
        self._sortie = sortie
        if _utiliser_module():
            self._w = _zstd.ZstdCompressor(level=6).stream_writer(sortie, closefd=False)
            self._p = None
        else:
            if not shutil.which('zstd'):
                raise ErreurSauvegarde('outil', outil='zstd')
            self._p = subprocess.Popen(['zstd', '-q', '-6', '-c'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            self._t = threading.Thread(target=self._pomper, daemon=True)
            self._t.start()

    def _pomper(self):
        for morceau in iter(lambda: self._p.stdout.read(BLOC), b''):
            self._sortie.write(morceau)

    def writable(self):
        return True

    def write(self, b):
        if self._p is None:
            return self._w.write(b)
        self._p.stdin.write(b)
        return len(b)

    def close(self):
        if not self.closed:
            if self._p is None:
                self._w.flush(_zstd.FLUSH_FRAME)
                self._w.close()
            else:
                self._p.stdin.close()
                self._t.join()
                if self._p.wait() != 0:
                    raise ErreurSauvegarde('integrite', detail='zstd')
        super().close()


def _decompresser(source: str, cible: str):
    """Décompresse le fichier tar.zst `source` (déjà authentifié) vers le fichier tar `cible`."""
    if _utiliser_module():
        with open(source, 'rb') as e, open(cible, 'wb') as s:
            try:
                _zstd.ZstdDecompressor().copy_stream(e, s, read_size=BLOC, write_size=BLOC)
            except _zstd.ZstdError as x:
                raise ErreurSauvegarde('integrite', detail=f'zstd : {x}') from None
        return
    if not shutil.which('zstd'):
        raise ErreurSauvegarde('outil', outil='zstd')
    p = subprocess.run(['zstd', '-q', '-d', '-f', '-o', cible, source], capture_output=True)
    if p.returncode != 0:
        raise ErreurSauvegarde('integrite', detail='zstd')


# ---------------------------------------------------------------------------------------------------------------
# Éléments : copies cohérentes et empreintes

def copier_sqlite(source: str, cible: str):
    """Copie cohérente à chaud d'une base SQLite (API de sauvegarde SQLite)."""
    os.makedirs(os.path.dirname(cible) or '.', exist_ok=True)
    src = sqlite3.connect(f'file:{source}?mode=ro', uri=True)
    dst = sqlite3.connect(cible)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def remplacer_sqlite(sauvegarde: str, cible: str):
    """Remet le contenu d'une base (copie restaurée) dans la base cible, connexions ouvertes comprises."""
    os.makedirs(os.path.dirname(cible) or '.', exist_ok=True)
    src = sqlite3.connect(f'file:{sauvegarde}?mode=ro', uri=True)
    dst = sqlite3.connect(cible)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def sha256_fichier(chemin: str) -> str:
    h = hashlib.sha256()
    with open(chemin, 'rb') as f:
        for morceau in iter(lambda: f.read(BLOC), b''):
            h.update(morceau)
    return h.hexdigest()


def _elements(dossier: str) -> list[dict]:
    """Fichiers ordinaires de `dossier` (liens symboliques ignorés) : chemin relatif, taille, sha256."""
    res = []
    for racine, dossiers, fichiers in os.walk(dossier):
        dossiers.sort()
        for nom in sorted(fichiers):
            chemin = os.path.join(racine, nom)
            if os.path.islink(chemin) or not os.path.isfile(chemin):
                continue
            rel = os.path.relpath(chemin, dossier).replace(os.sep, '/')
            res.append({'chemin': rel, 'taille': os.path.getsize(chemin), 'sha256': sha256_fichier(chemin)})
    return res


def _chemin_archive_valide(p: str) -> bool:
    if p == 'manifest.json':
        return True
    if not p.startswith(DONNEES) or p.endswith('/') or '\\' in p or '\0' in p:
        return False
    return all(s not in ('', '.', '..') for s in p[len(DONNEES):].split('/'))


# ---------------------------------------------------------------------------------------------------------------
# Création, lecture, ouverture

def creer(sortie: str, *, appli: str, version: str, hote: str, phrase: str, dossier: str,
          extra: dict | None = None) -> dict:
    """Archive le contenu de `dossier` (préparé par l'appli) sous data/ dans le fichier chiffré `sortie`.
    `extra` (facultatif) est rangé dans data/kbak-extra.json. Rend l'en-tête complété (fichier, taille, elements)."""
    verifier_phrase(phrase)
    created = _maintenant().isoformat(timespec='seconds')
    if extra:
        with open(os.path.join(dossier, EXTRA[len(DONNEES):]), 'w', encoding='utf-8') as f:
            json.dump(extra, f, ensure_ascii=False, sort_keys=True)
    elements = _elements(dossier)
    manifest = {'app': appli, 'version': version, 'created': created, 'host': hote,
                'files': [{'path': DONNEES + e['chemin'], 'size': e['taille'], 'sha256': e['sha256']}
                          for e in elements]}
    m_octets = json.dumps(manifest, ensure_ascii=False, indent=1).encode('utf-8')
    os.makedirs(os.path.dirname(os.path.abspath(sortie)), exist_ok=True)
    tmp = sortie + '.partiel'
    archive = sortie + '.tar.zst.partiel'
    try:
        # 1. archive tar.zst en clair (fichier privé) : son sha256 entre dans l'en-tête, qui authentifie le chiffré
        with open(archive, 'wb') as a:
            os.fchmod(a.fileno(), 0o600)
            z = _ZstdEcriture(a)
            with tarfile.open(fileobj=z, mode='w|', format=tarfile.PAX_FORMAT) as tar:
                ti = tarfile.TarInfo('manifest.json')
                ti.size, ti.mtime, ti.mode = len(m_octets), int(_maintenant().timestamp()), 0o600
                tar.addfile(ti, io.BytesIO(m_octets))
                for e in elements:
                    ti = tar.gettarinfo(os.path.join(dossier, e['chemin']), arcname=DONNEES + e['chemin'])
                    ti.uid = ti.gid = 0
                    ti.uname = ti.gname = ''
                    with open(os.path.join(dossier, e['chemin']), 'rb') as f:
                        tar.addfile(ti, f)
            z.close()
        empreinte = sha256_fichier(archive)
        sel, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
        ligne = ligne_entete(app=appli, version=version, created=created, host=hote, sha256=empreinte,
                             sel=sel, nonce=nonce)
        cle = deriver_cle(phrase, sel)
        # 2. fichier .kbak : magique, en-tête, chiffré + étiquette
        with open(tmp, 'wb') as f, open(archive, 'rb') as a:
            os.fchmod(f.fileno(), 0o600)
            f.write(MAGIC + ligne + b'\n')
            chiffrer_flux(a, f, cle, nonce, ligne)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, sortie)
    finally:
        for p in (tmp, archive):
            if os.path.exists(p):
                os.unlink(p)
    entete = json.loads(ligne)
    return dict(entete, fichier=os.path.basename(sortie), taille=os.path.getsize(sortie), elements=len(elements),
                taille_donnees=sum(e['taille'] for e in elements))


def _lire_entete_flux(f) -> tuple[dict, bytes]:
    if f.read(len(MAGIC)) != MAGIC:
        raise ErreurSauvegarde('magic')
    ligne = f.readline(65536)
    if not ligne.endswith(b'\n'):
        raise ErreurSauvegarde('entete')
    l_octets = ligne[:-1]
    try:
        entete = json.loads(l_octets.decode('utf-8'))
        k, c = entete['kdf'], entete['cipher']
        assert entete.get('format') == FORMAT
        assert all(isinstance(entete.get(x), str) for x in ('app', 'version', 'created', 'host', 'sha256'))
        assert re.fullmatch(r'[0-9a-fA-F]{64}', entete['sha256'])
        assert k.get('name') == 'scrypt' and c.get('name') == 'AES-256-GCM'
        assert 10 <= int(k['log_n']) <= 20 and 1 <= int(k['r']) <= 32 and 1 <= int(k['p']) <= 16
        assert len(base64.b64decode(k['salt'], validate=True)) == 16
        assert len(base64.b64decode(c['nonce'], validate=True)) == 12
    except (ValueError, AssertionError, KeyError, TypeError, AttributeError):
        raise ErreurSauvegarde('entete') from None
    return entete, l_octets


def lire_entete(chemin: str) -> dict:
    """En-tête lisible sans la phrase de passe (app, version, created, host, sha256 de l'archive)."""
    with open(chemin, 'rb') as f:
        entete, _ = _lire_entete_flux(f)
    return dict(entete, fichier=os.path.basename(chemin), taille=os.path.getsize(chemin))


def verifier_compatibilite(entete: dict, appli: str, version_installee: str):
    if entete.get('app') != appli:
        raise ErreurSauvegarde('appli', appli=entete.get('app'), attendu=appli)
    if version_tuple(entete.get('version', '0')) > version_tuple(version_installee):
        raise ErreurSauvegarde('version', version=entete.get('version'), installee=version_installee)


def ouvrir(chemin: str, phrase: str, dossier: str) -> tuple[dict, dict]:
    """Déchiffre, vérifie (étiquette GCM, sha256 de l'archive, manifeste en premier, sha256 et taille de chaque
    élément) et extrait le contenu de data/ dans `dossier` (vide ou absent). Rend (en-tête, manifest) ; le
    manifest porte en plus 'extra' (data/kbak-extra.json, retiré du dossier) et 'elements' (chemins sans data/)."""
    os.makedirs(dossier, exist_ok=True)
    travail = tempfile.mkdtemp(prefix='kbak-ouvrir-', dir=os.path.dirname(os.path.abspath(dossier)))
    os.chmod(travail, 0o700)
    try:
        zst, tar_c = os.path.join(travail, 'a.tar.zst'), os.path.join(travail, 'a.tar')
        with open(chemin, 'rb') as f:
            entete, l_octets = _lire_entete_flux(f)
            debut = f.tell()
            total = os.fstat(f.fileno()).st_size
            longueur = total - debut - ETIQUETTE
            if longueur < 0:
                raise ErreurSauvegarde('tronque')
            f.seek(total - ETIQUETTE)
            etiquette = f.read(ETIQUETTE)
            f.seek(debut)
            k, c = entete['kdf'], entete['cipher']
            cle = deriver_cle(phrase, base64.b64decode(k['salt']), int(k['log_n']), int(k['r']), int(k['p']))
            with open(zst, 'wb') as s:
                empreinte = _dechiffrer_flux(f, longueur, etiquette, s, cle, base64.b64decode(c['nonce']), l_octets)
        if empreinte != entete['sha256'].lower():
            raise ErreurSauvegarde('integrite', detail="sha256 de l'archive")
        _decompresser(zst, tar_c)
        os.unlink(zst)
        manifest, vus = None, {}
        try:
            with tarfile.open(tar_c, mode='r:') as tar:
                for i, membre in enumerate(tar):
                    nom = membre.name
                    if not _chemin_archive_valide(nom) or not (membre.isfile() or membre.isdir()):
                        raise ErreurSauvegarde('integrite', detail=f'élément non autorisé {nom}')
                    if i == 0:
                        if nom != 'manifest.json' or not membre.isfile():
                            raise ErreurSauvegarde('integrite', detail="manifest.json n'est pas le premier élément")
                        manifest = json.loads(tar.extractfile(membre).read().decode('utf-8'))
                        continue
                    if nom == 'manifest.json' or membre.isdir():
                        if nom == 'manifest.json':
                            raise ErreurSauvegarde('integrite', detail='manifest.json en double')
                        continue
                    if nom in vus:
                        raise ErreurSauvegarde('integrite', detail=f'élément en double {nom}')
                    cible = os.path.join(dossier, *nom[len(DONNEES):].split('/'))
                    os.makedirs(os.path.dirname(cible), exist_ok=True)
                    h, n = hashlib.sha256(), 0
                    with tar.extractfile(membre) as e, open(cible, 'wb') as s:
                        os.fchmod(s.fileno(), membre.mode & 0o777 or 0o600)
                        for morceau in iter(lambda: e.read(BLOC), b''):
                            h.update(morceau)
                            n += len(morceau)
                            s.write(morceau)
                    os.utime(cible, (membre.mtime, membre.mtime))
                    vus[nom] = (n, h.hexdigest())
        except (tarfile.TarError, ValueError, UnicodeDecodeError) as x:
            raise ErreurSauvegarde('integrite', detail=str(x)) from None
        if not isinstance(manifest, dict) or not isinstance(manifest.get('files'), list):
            raise ErreurSauvegarde('integrite', detail='manifest.json absent ou illisible')
        if any(manifest.get(x) != entete[x] for x in ('app', 'version', 'created', 'host')):
            raise ErreurSauvegarde('integrite', detail='manifeste et en-tête ne correspondent pas')
        attendus = {}
        for e in manifest['files']:
            try:
                attendus[e['path']] = (int(e['size']), str(e['sha256']).lower())
            except (KeyError, TypeError, ValueError):
                raise ErreurSauvegarde('integrite', detail='manifest.json') from None
        if attendus != vus:
            manquants = sorted(set(attendus) ^ set(vus)) or sorted(p for p in attendus if attendus[p] != vus[p])
            raise ErreurSauvegarde('integrite', detail=manquants[0] if manquants else 'manifest.json')
    finally:
        shutil.rmtree(travail, ignore_errors=True)
    extra = {}
    if EXTRA in vus:
        chemin_extra = os.path.join(dossier, EXTRA[len(DONNEES):])
        with open(chemin_extra, encoding='utf-8') as f:
            extra = json.load(f)
        os.unlink(chemin_extra)
    manifest = dict(manifest, extra=extra,
                    elements=[{'chemin': e['path'][len(DONNEES):], 'taille': int(e['size']), 'sha256': e['sha256']}
                              for e in manifest['files'] if e['path'] != EXTRA])
    return entete, manifest


def apercu(chemin: str, phrase: str, appli: str, version_installee: str) -> dict:
    """Vérifie tout (phrase, intégrité, compatibilité) sans rien appliquer ; rend en-tête + éléments."""
    entete = lire_entete(chemin)
    verifier_compatibilite(entete, appli, version_installee)
    with tempfile.TemporaryDirectory(prefix='kbak-apercu-') as t:
        entete, manifest = ouvrir(chemin, phrase, os.path.join(t, 'd'))
    return {'entete': entete, 'extra': manifest['extra'],
            'elements': [{'chemin': e['chemin'], 'taille': e['taille']} for e in manifest['elements']]}


def sauvegarder(*, appli: str, version: str, hote: str, phrase: str, preparer: Callable[[str], dict | None],
                dossier_sortie: str, quand: _dt.datetime | None = None) -> dict:
    """Prépare les éléments dans un dossier temporaire (preparer(dossier) rend l'extra) puis crée le fichier .kbak
    dans dossier_sortie. Rend l'en-tête complété (fichier, chemin, taille)."""
    verifier_phrase(phrase)
    os.makedirs(dossier_sortie, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='kbak-', dir=dossier_sortie) as t:
        os.chmod(t, 0o700)
        source = os.path.join(t, 'source')
        os.makedirs(source)
        extra = preparer(source) or {}
        sortie = os.path.join(dossier_sortie, nom_fichier(appli, hote, version, quand))
        info = creer(sortie, appli=appli, version=version, hote=hote, phrase=phrase, dossier=source, extra=extra)
    return dict(info, chemin=sortie)


def restaurer(chemin: str, phrase: str, *, appli: str, version_installee: str,
              appliquer: Callable[[str, dict], None], avant: Callable[[], object] | None = None) -> dict:
    """Contrôle (appli, version, phrase, intégrité), sauvegarde l'état courant (avant()), puis appliquer(dossier,
    manifest) remet l'état (dossier = contenu de data/). Rend {'entete', 'avant'}."""
    entete = lire_entete(chemin)
    verifier_compatibilite(entete, appli, version_installee)
    with tempfile.TemporaryDirectory(prefix='kbak-restauration-', dir=os.path.dirname(os.path.abspath(chemin))) as t:
        os.chmod(t, 0o700)
        d = os.path.join(t, 'd')
        entete, manifest = ouvrir(chemin, phrase, d)
        avant_info = avant() if avant else None
        appliquer(d, manifest)
    return {'entete': entete, 'avant': avant_info}


# ---------------------------------------------------------------------------------------------------------------
# Réglages de la sauvegarde planifiée

HOTE_RE = re.compile(r'^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$|^\[?[0-9A-Fa-f:]+\]?$')
SEGMENT_RE = re.compile(r'^[A-Za-z0-9._ $-]{1,120}$')
UTIL_RE = re.compile(r'^[A-Za-z0-9._@\\-]{1,128}$')
DOMAINE_RE = re.compile(r'^[A-Za-z0-9.-]{0,128}$')


def reglages_defaut() -> dict:
    return {'actif': False, 'frequence': 'quotidienne', 'heure': HEURE_DEFAUT, 'jour': 0,
            'retention': RETENTION_DEFAUT,
            'destination': {'type': 'smb', 'hote': '', 'partage': '', 'export': '', 'chemin': '', 'port': 22,
                            'utilisateur': '', 'domaine': ''},
            'options': {}}


def _chemin_relatif(v: str, champ: str) -> str:
    v = (v or '').strip().strip('/')
    if not v:
        return ''
    segs = [s for s in v.replace('\\', '/').split('/') if s]
    for s in segs:
        if s in ('.', '..') or not SEGMENT_RE.match(s):
            raise ErreurSauvegarde('champ', champ=champ)
    return '/'.join(segs)


def valider_destination(d: dict) -> dict:
    t = d.get('type')
    if t not in ('smb', 'nfs', 'sftp'):
        raise ErreurSauvegarde('champ', champ='type')
    hote = str(d.get('hote', '')).strip()
    if not HOTE_RE.match(hote):
        raise ErreurSauvegarde('champ', champ='hote')
    res = {'type': t, 'hote': hote, 'chemin': _chemin_relatif(d.get('chemin', ''), 'chemin'),
           'partage': '', 'export': '', 'port': 22, 'utilisateur': '', 'domaine': ''}
    if t == 'smb':
        p = str(d.get('partage', '')).strip().strip('/\\')
        if not SEGMENT_RE.match(p):
            raise ErreurSauvegarde('champ', champ='partage')
        res['partage'] = p
        u = str(d.get('utilisateur', '')).strip()
        if u and not UTIL_RE.match(u):
            raise ErreurSauvegarde('champ', champ='utilisateur')
        dom = str(d.get('domaine', '')).strip()
        if not DOMAINE_RE.match(dom):
            raise ErreurSauvegarde('champ', champ='domaine')
        res.update(utilisateur=u, domaine=dom)
    elif t == 'nfs':
        e = '/' + _chemin_relatif(d.get('export', ''), 'export')
        if e == '/':
            raise ErreurSauvegarde('champ', champ='export')
        res['export'] = e
    else:
        try:
            port = int(d.get('port') or 22)
        except (TypeError, ValueError):
            raise ErreurSauvegarde('champ', champ='port') from None
        if not 1 <= port <= 65535:
            raise ErreurSauvegarde('champ', champ='port')
        u = str(d.get('utilisateur', '')).strip()
        if not UTIL_RE.match(u):
            raise ErreurSauvegarde('champ', champ='utilisateur')
        res.update(port=port, utilisateur=u)
    return res


def valider_reglages(d: dict) -> dict:
    """Réglages planifiés (sans secrets : mot de passe de destination et phrase de passe sont gérés à part, chiffrés
    par l'appli)."""
    r = reglages_defaut()
    r['actif'] = bool(d.get('actif'))
    f = d.get('frequence', 'quotidienne')
    if f not in ('quotidienne', 'hebdomadaire'):
        raise ErreurSauvegarde('champ', champ='frequence')
    r['frequence'] = f
    h = str(d.get('heure', HEURE_DEFAUT))
    m = re.match(r'^([01]\d|2[0-3]):([0-5]\d)$', h)
    if not m:
        raise ErreurSauvegarde('champ', champ='heure')
    r['heure'] = h
    try:
        r['jour'] = int(d.get('jour', 0))
        r['retention'] = int(d.get('retention', RETENTION_DEFAUT))
    except (TypeError, ValueError):
        raise ErreurSauvegarde('champ', champ='retention') from None
    if not 0 <= r['jour'] <= 6:
        raise ErreurSauvegarde('champ', champ='jour')
    if not 1 <= r['retention'] <= 365:
        raise ErreurSauvegarde('champ', champ='retention')
    dest = d.get('destination') or {}
    r['destination'] = valider_destination(dest) if (r['actif'] or dest.get('hote')) else reglages_defaut()['destination']
    r['options'] = {k: bool(v) for k, v in (d.get('options') or {}).items() if re.match(r'^[a-z_]{1,40}$', str(k))}
    return r


def prochaine_echeance(reglages: dict, apres: _dt.datetime) -> _dt.datetime | None:
    """Prochaine heure de lancement strictement après `apres` (heure locale)."""
    if not reglages.get('actif'):
        return None
    hh, mm = (int(x) for x in reglages.get('heure', HEURE_DEFAUT).split(':'))
    cand = apres.replace(hour=hh, minute=mm, second=0, microsecond=0)
    for _ in range(9):
        if cand > apres and (reglages.get('frequence') != 'hebdomadaire' or cand.weekday() == reglages.get('jour', 0)):
            return cand
        cand = cand + _dt.timedelta(days=1)
    return None   # pragma: no cover


def a_lancer(reglages: dict, derniere_tentative: float | None, maintenant: _dt.datetime) -> bool:
    """Vrai si une échéance est passée depuis la dernière tentative (sans rattrapage multiple après un arrêt)."""
    if not reglages.get('actif'):
        return False
    depuis = (_dt.datetime.fromtimestamp(derniere_tentative).astimezone(maintenant.tzinfo) if derniere_tentative
              else maintenant - _dt.timedelta(minutes=1))
    e = prochaine_echeance(reglages, depuis)
    return e is not None and e <= maintenant


def a_supprimer(noms: list[str], appli: str, hote: str, garder: int) -> list[str]:
    """Fichiers de CETTE appliance au-delà des `garder` plus récents (le nom porte la date)."""
    h = re.sub(r'[^A-Za-z0-9.-]+', '-', hote or 'appliance').strip('-.') or 'appliance'
    motif = re.compile(rf'^{re.escape(appli)}-{re.escape(h)}-(\d{{8}}-\d{{6}})-v[0-9A-Za-z.+-]+\.kbak$')
    miens = sorted((motif.match(n).group(1), n) for n in noms if motif.match(n))
    return [n for _, n in miens[:-garder]] if garder > 0 and len(miens) > garder else []


# ---------------------------------------------------------------------------------------------------------------
# Destinations

class Destination:
    """Partage distant des sauvegardes planifiées. Méthodes : envoyer, lister, recuperer, supprimer, tester."""

    def __init__(self, reglages: dict, mot_de_passe: str = '', dossier_etat: str = '/tmp', delai: int = 60):
        self.r = valider_destination(reglages)
        self.mdp = mot_de_passe or ''
        self.etat = dossier_etat
        self.delai = delai

    @property
    def port(self) -> int:
        return self.r['port'] if self.r['type'] == 'sftp' else PORTS_DESTINATION[self.r['type']]

    def decrire(self) -> str:
        r = self.r
        if r['type'] == 'smb':
            return f"smb://{r['hote']}/{r['partage']}/{r['chemin']}".rstrip('/')
        if r['type'] == 'nfs':
            return f"nfs://{r['hote']}{r['export']}/{r['chemin']}".rstrip('/')
        return f"sftp://{r['utilisateur']}@{r['hote']}:{r['port']}/{r['chemin']}".rstrip('/')

    def _impl(self):
        return {'smb': _Smb, 'nfs': _Nfs, 'sftp': _Sftp}[self.r['type']](self)

    def envoyer(self, local: str, nom: str):
        self._impl().envoyer(local, nom_valide(nom))

    def lister(self) -> list[dict]:
        return sorted(self._impl().lister(), key=lambda e: e['nom'])

    def recuperer(self, nom: str, local: str):
        self._impl().recuperer(nom_valide(nom), local)

    def supprimer(self, nom: str):
        self._impl().supprimer(nom_valide(nom))

    def tester(self) -> dict:
        """Écrit un petit fichier, le relit, le liste puis le supprime."""
        nom = f'kbak-test-{secrets.token_hex(4)}.kbak'
        with tempfile.TemporaryDirectory(prefix='kbak-test-') as t:
            a, b = os.path.join(t, 'a'), os.path.join(t, 'b')
            contenu = b'kbak destination test ' + secrets.token_bytes(16)
            with open(a, 'wb') as f:
                f.write(contenu)
            impl = self._impl()
            impl.envoyer(a, nom)
            try:
                impl.recuperer(nom, b)
                with open(b, 'rb') as f:
                    relu = f.read()
                if relu != contenu:
                    raise ErreurSauvegarde('destination', detail='fichier relu différent')
                vus = [e['nom'] for e in impl.lister()]
                if nom not in vus:
                    raise ErreurSauvegarde('destination', detail='fichier absent de la liste')
            finally:
                impl.supprimer(nom)
        return {'ok': True, 'destination': self.decrire(), 'fichiers': len(vus)}

    def appliquer_retention(self, appli: str, hote: str, garder: int) -> list[str]:
        partis = a_supprimer([e['nom'] for e in self.lister()], appli, hote, garder)
        for n in partis:
            self.supprimer(n)
        return partis


def _executer(cmd: list[str], *, entree: bytes | None = None, env: dict | None = None, delai: int = 60) -> str:
    try:
        p = subprocess.run(cmd, input=entree, capture_output=True, env=env, timeout=delai)
    except FileNotFoundError:
        raise ErreurSauvegarde('outil', outil=cmd[0]) from None
    except subprocess.TimeoutExpired:
        raise ErreurSauvegarde('destination', detail=f'délai dépassé ({delai} s)') from None
    sortie = (p.stdout + p.stderr).decode('utf-8', 'replace')
    if p.returncode != 0:
        lignes = [ln.strip() for ln in sortie.splitlines() if ln.strip()]
        raise ErreurSauvegarde('destination', detail=(lignes[-1] if lignes else f'code {p.returncode}')[:300])
    return sortie


class _Smb:
    LS = re.compile(r'^\s{2}(.+?)\s+([A-Z]{0,8})\s+(\d+)\s+\w{3} \w{3}\s+\d+ \d\d:\d\d:\d\d \d{4}\s*$')

    def __init__(self, d: Destination):
        self.d = d

    def _lancer(self, commandes: str, tolerer: tuple = ()) -> str:
        r = self.d.r
        with tempfile.NamedTemporaryFile('w', prefix='kbak-smb-', delete=False) as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(f"username = {r['utilisateur'] or 'guest'}\npassword = {self.d.mdp}\n")
            if r['domaine']:
                f.write(f"domain = {r['domaine']}\n")
            auth = f.name
        try:
            cmd = ['smbclient', f"//{r['hote']}/{r['partage']}", '-A', auth, '-t', str(self.d.delai),
                   '--option=client min protocol=SMB2', '--option=client max protocol=SMB3', '-c', commandes]
            try:
                p = subprocess.run(cmd, capture_output=True, timeout=self.d.delai + 10)
            except FileNotFoundError:
                raise ErreurSauvegarde('outil', outil='smbclient') from None
            except subprocess.TimeoutExpired:
                raise ErreurSauvegarde('destination', detail='délai dépassé') from None
        finally:
            os.unlink(auth)
        sortie = (p.stdout + p.stderr).decode('utf-8', 'replace')
        erreurs = [m for m in re.findall(r'NT_STATUS_[A-Z_]+', sortie) if m not in tolerer]
        if erreurs or p.returncode != 0:
            raise ErreurSauvegarde('destination', detail=(erreurs[0] if erreurs else sortie.strip()[-200:]))
        return sortie

    def _cd(self) -> str:
        c = self.d.r['chemin']
        return f'cd "{c}"; ' if c else ''

    def _creer_dossiers(self):
        c = self.d.r['chemin']
        if not c:
            return
        cumul = []
        for s in c.split('/'):
            cumul.append(s)
            self._lancer(f'mkdir "{"/".join(cumul)}"', tolerer=('NT_STATUS_OBJECT_NAME_COLLISION',))

    def envoyer(self, local, nom):
        self._creer_dossiers()
        self._lancer(f'{self._cd()}put "{local}" "{nom}.partiel"; rename "{nom}.partiel" "{nom}"')

    def lister(self):
        try:
            sortie = self._lancer(f'{self._cd()}ls')
        except ErreurSauvegarde as e:
            if 'NT_STATUS_OBJECT_NAME_NOT_FOUND' in str(e.params) or 'NT_STATUS_OBJECT_PATH_NOT_FOUND' in str(e.params):
                return []
            raise
        res = []
        for ln in sortie.splitlines():
            m = self.LS.match(ln)
            if m and 'D' not in m.group(2) and m.group(1).endswith(EXTENSION):
                res.append({'nom': m.group(1), 'taille': int(m.group(3))})
        return res

    def recuperer(self, nom, local):
        self._lancer(f'{self._cd()}get "{nom}" "{local}"')

    def supprimer(self, nom):
        self._lancer(f'{self._cd()}del "{nom}"')


class _LibNfs:
    _lib = None

    @classmethod
    def lib(cls):
        if cls._lib is None:
            chemin = os.environ.get('KBAK_LIBNFS') or ctypes.util.find_library('nfs') or 'libnfs.so.14'
            try:
                lib = ctypes.CDLL(chemin)
            except OSError:
                raise ErreurSauvegarde('outil', outil='libnfs (paquet libnfs14)') from None
            vp, cp, i, u64 = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_uint64
            for nom, res, args in (
                    ('nfs_init_context', vp, []), ('nfs_destroy_context', None, [vp]),
                    ('nfs_get_error', cp, [vp]), ('nfs_set_timeout', None, [vp, i]),
                    ('nfs_mount', i, [vp, cp, cp]), ('nfs_mkdir', i, [vp, cp]),
                    ('nfs_creat', i, [vp, cp, i, ctypes.POINTER(vp)]),
                    ('nfs_open', i, [vp, cp, i, ctypes.POINTER(vp)]), ('nfs_close', i, [vp, vp]),
                    ('nfs_read', i, [vp, vp, u64, vp]), ('nfs_write', i, [vp, vp, u64, vp]),
                    ('nfs_unlink', i, [vp, cp]), ('nfs_rename', i, [vp, cp, cp]),
                    ('nfs_opendir', i, [vp, cp, ctypes.POINTER(vp)]), ('nfs_closedir', None, [vp, vp]),
                    ('nfs_readdir', ctypes.POINTER(_NfsDirent), [vp, vp])):
                fn = getattr(lib, nom)
                fn.restype, fn.argtypes = res, args
            cls._lib = lib
        return cls._lib


class _NfsDirent(ctypes.Structure):
    pass


_NfsDirent._fields_ = [('next', ctypes.POINTER(_NfsDirent)), ('name', ctypes.c_char_p), ('inode', ctypes.c_uint64),
                       ('type', ctypes.c_uint32), ('mode', ctypes.c_uint32), ('size', ctypes.c_uint64)]


class _Nfs:
    def __init__(self, d: Destination):
        self.d = d

    def _session(self):
        lib = _LibNfs.lib()
        ctx = lib.nfs_init_context()
        if not ctx:
            raise ErreurSauvegarde('destination', detail='nfs_init_context')
        lib.nfs_set_timeout(ctx, self.d.delai * 1000)
        r = self.d.r
        if lib.nfs_mount(ctx, r['hote'].encode(), r['export'].encode()) != 0:
            err = self._err(lib, ctx)
            lib.nfs_destroy_context(ctx)
            raise ErreurSauvegarde('destination', detail=err)
        return lib, ctx

    @staticmethod
    def _err(lib, ctx) -> str:
        e = lib.nfs_get_error(ctx)
        return (e or b'erreur NFS').decode('utf-8', 'replace')[:300]

    def _p(self, nom: str = '') -> bytes:
        c = self.d.r['chemin']
        return ('/' + '/'.join(x for x in (c, nom) if x)).encode()

    def envoyer(self, local, nom):
        lib, ctx = self._session()
        try:
            cumul = ''
            for s in [x for x in self.d.r['chemin'].split('/') if x]:
                cumul += '/' + s
                lib.nfs_mkdir(ctx, cumul.encode())          # déjà présent : erreur ignorée
            fh = ctypes.c_void_p()
            tmp = self._p(nom + '.partiel')
            if lib.nfs_creat(ctx, tmp, 0o640, ctypes.byref(fh)) != 0:
                raise ErreurSauvegarde('destination', detail=self._err(lib, ctx))
            try:
                with open(local, 'rb') as f:
                    for morceau in iter(lambda: f.read(BLOC), b''):
                        tampon = ctypes.create_string_buffer(morceau, len(morceau))
                        fait = 0
                        while fait < len(morceau):
                            n = lib.nfs_write(ctx, fh, len(morceau) - fait, ctypes.byref(tampon, fait))
                            if n <= 0:
                                raise ErreurSauvegarde('destination', detail=self._err(lib, ctx))
                            fait += n
            finally:
                lib.nfs_close(ctx, fh)
            if lib.nfs_rename(ctx, tmp, self._p(nom)) != 0:
                raise ErreurSauvegarde('destination', detail=self._err(lib, ctx))
        finally:
            lib.nfs_destroy_context(ctx)

    def lister(self):
        lib, ctx = self._session()
        try:
            dh = ctypes.c_void_p()
            if lib.nfs_opendir(ctx, self._p() or b'/', ctypes.byref(dh)) != 0:
                return []
            res = []
            try:
                while True:
                    e = lib.nfs_readdir(ctx, dh)
                    if not e:
                        break
                    nom = e.contents.name.decode('utf-8', 'replace')
                    if nom.endswith(EXTENSION):
                        res.append({'nom': nom, 'taille': int(e.contents.size)})
            finally:
                lib.nfs_closedir(ctx, dh)
            return res
        finally:
            lib.nfs_destroy_context(ctx)

    def recuperer(self, nom, local):
        lib, ctx = self._session()
        try:
            fh = ctypes.c_void_p()
            if lib.nfs_open(ctx, self._p(nom), os.O_RDONLY, ctypes.byref(fh)) != 0:
                raise ErreurSauvegarde('destination', detail=self._err(lib, ctx))
            try:
                tampon = ctypes.create_string_buffer(BLOC)
                with open(local, 'wb') as f:
                    while True:
                        n = lib.nfs_read(ctx, fh, BLOC, tampon)
                        if n < 0:
                            raise ErreurSauvegarde('destination', detail=self._err(lib, ctx))
                        if n == 0:
                            break
                        f.write(tampon.raw[:n])
            finally:
                lib.nfs_close(ctx, fh)
        finally:
            lib.nfs_destroy_context(ctx)

    def supprimer(self, nom):
        lib, ctx = self._session()
        try:
            if lib.nfs_unlink(ctx, self._p(nom)) != 0:
                raise ErreurSauvegarde('destination', detail=self._err(lib, ctx))
        finally:
            lib.nfs_destroy_context(ctx)


class _Sftp:
    def __init__(self, d: Destination):
        self.d = d

    def _lancer(self, lot: str) -> str:
        r = self.d.r
        os.makedirs(self.d.etat, exist_ok=True)
        kh = os.path.join(self.d.etat, 'appbackup_known_hosts')
        # BatchMode=no AVANT -b : sftp ajoute -oBatchMode=yes en lisant -b, et la première valeur l'emporte (sinon
        # l'authentification par mot de passe n'est jamais tentée : « Permission denied (publickey,password) »)
        cmd = ['sshpass', '-e', 'sftp', '-o', 'BatchMode=no', '-b', '-', '-P', str(r['port']),
               '-o', 'StrictHostKeyChecking=accept-new', '-o', f'UserKnownHostsFile={kh}',
               '-o', 'PubkeyAuthentication=no', '-o', 'PreferredAuthentications=password,keyboard-interactive',
               '-o', f'ConnectTimeout={min(self.d.delai, 30)}',
               f"{r['utilisateur']}@{r['hote']}"]
        env = dict(os.environ, SSHPASS=self.d.mdp)
        try:
            return _executer(cmd, entree=lot.encode(), env=env, delai=self.d.delai + 30)
        except ErreurSauvegarde as e:
            if e.code == 'outil' and not shutil.which('sshpass'):
                raise ErreurSauvegarde('outil', outil='sshpass') from None
            raise

    def _cd(self) -> str:
        c = self.d.r['chemin']
        return f'cd "{c}"\n' if c else ''

    def envoyer(self, local, nom):
        lot = ''
        cumul = []
        for s in [x for x in self.d.r['chemin'].split('/') if x]:
            cumul.append(s)
            lot += f'-mkdir "{"/".join(cumul)}"\n'
        lot += f'{self._cd()}put "{local}" "{nom}.partiel"\n-rm "{nom}"\nrename "{nom}.partiel" "{nom}"\n'
        self._lancer(lot)

    def lister(self):
        try:
            sortie = self._lancer(f'{self._cd()}ls -ln\n')
        except ErreurSauvegarde as e:
            if 'No such file' in str(e.params):
                return []
            raise
        res = []
        for ln in sortie.splitlines():
            ch = ln.split(None, 8)
            if len(ch) == 9 and ch[0].startswith('-') and ch[8].endswith(EXTENSION) and ch[4].isdigit():
                res.append({'nom': ch[8], 'taille': int(ch[4])})
        return res

    def recuperer(self, nom, local):
        self._lancer(f'{self._cd()}get "{nom}" "{local}"\n')

    def supprimer(self, nom):
        self._lancer(f'{self._cd()}rm "{nom}"\n')
