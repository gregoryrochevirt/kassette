"""Fichier de sauvegarde .kbak (module commun appbackup) : aller-retour, phrase, altération, troncature,
compatibilité, SQLite à chaud, noms, rétention, échéances, validation des destinations."""
import datetime as dt
import hashlib
import io
import json
import os
import sqlite3
import tarfile

import pytest

from kassette import appbackup as ab

PHRASE = 'phrase de passe de test'


def _arbre(d):
    res = {}
    for racine, _, fichiers in os.walk(d):
        for n in fichiers:
            p = os.path.join(racine, n)
            res[os.path.relpath(p, d)] = hashlib.sha256(open(p, 'rb').read()).hexdigest()
    return res


def _preparer(src):
    def f(d):
        os.makedirs(os.path.join(d, 'etc'))
        open(os.path.join(d, 'etc', 'a.json'), 'w').write('{"x": 1}')
        open(os.path.join(d, 'gros.bin'), 'wb').write(os.urandom(3 * ab.BLOC + 123))   # plusieurs blocs
        ab.copier_sqlite(src, os.path.join(d, 'base.sqlite'))
        return {'options': {'donnees': False}}
    return f


@pytest.fixture
def base(tmp_path):
    p = str(tmp_path / 'app.sqlite')
    c = sqlite3.connect(p)
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT)')
    c.executemany('INSERT INTO t(v) VALUES (?)', [(f'ligne {i}',) for i in range(500)])
    c.commit()
    yield p, c
    c.close()


@pytest.mark.parametrize('cli', [False, True])
def test_aller_retour_identique(tmp_path, base, monkeypatch, cli):
    if cli:
        monkeypatch.setenv('KBAK_ZSTD_CLI', '1')
    p, c = base
    info = ab.sauvegarder(appli='kbmc', version='0.4.0', hote='kbmc-01a', phrase=PHRASE, preparer=_preparer(p),
                          dossier_sortie=str(tmp_path / 'sorties'))
    assert info['fichier'].startswith('kbmc-kbmc-01a-') and info['fichier'].endswith('-v0.4.0.kbak')
    e = ab.lire_entete(info['chemin'])
    assert e['app'] == 'kbmc' and e['version'] == '0.4.0' and e['host'] == 'kbmc-01a' and e['format'] == 1
    assert info['elements'] == 4          # 3 éléments + data/kbak-extra.json
    assert oct(os.stat(info['chemin']).st_mode & 0o777) == '0o600'
    dest = tmp_path / 'ext'
    entete, manifest = ab.ouvrir(info['chemin'], PHRASE, str(dest))
    assert manifest['extra'] == {'options': {'donnees': False}}
    rel = {m['chemin'] for m in manifest['elements']}
    assert rel == {'etc/a.json', 'gros.bin', 'base.sqlite'}
    # base restaurée = base d'origine (contenu complet, WAL compris)
    c2 = sqlite3.connect(str(dest / 'base.sqlite'))
    assert c2.execute('SELECT count(*), max(v) FROM t').fetchone() == c.execute('SELECT count(*), max(v) FROM t').fetchone()
    c2.close()


def test_remplacer_sqlite_connexion_ouverte(tmp_path, base):
    p, c = base
    copie = str(tmp_path / 'copie.sqlite')
    ab.copier_sqlite(p, copie)
    c.execute('DELETE FROM t')
    c.commit()
    ab.remplacer_sqlite(copie, p)
    assert c.execute('SELECT count(*) FROM t').fetchone()[0] == 500


def test_restaurer_etat_identique(tmp_path):
    etat = tmp_path / 'etat'
    (etat / 'sous').mkdir(parents=True)
    (etat / 'sous' / 'cle.pem').write_bytes(b'-----BEGIN-----\n' + os.urandom(64))
    (etat / 'conf.json').write_text(json.dumps({'bmc': ['a', 'b']}))
    avant = _arbre(etat)

    def preparer(d):
        import shutil
        shutil.copytree(etat, d, dirs_exist_ok=True)

    info = ab.sauvegarder(appli='kbmc', version='0.4.0', hote='h', phrase=PHRASE, preparer=preparer,
                          dossier_sortie=str(tmp_path / 'out'))
    import shutil
    shutil.rmtree(etat)
    etat.mkdir()
    (etat / 'parasite').write_text('x')
    appels = []

    def appliquer(d, manifest):
        shutil.rmtree(etat)
        shutil.copytree(d, etat, ignore=shutil.ignore_patterns('manifest.json'))

    r = ab.restaurer(info['chemin'], PHRASE, appli='kbmc', version_installee='0.4.1', appliquer=appliquer,
                     avant=lambda: appels.append('avant') or 'ok')
    assert appels == ['avant'] and r['avant'] == 'ok'
    assert _arbre(etat) == avant


def _fichier(tmp_path, **kw):
    d = tmp_path / 'src'
    d.mkdir(exist_ok=True)
    (d / 'x.txt').write_bytes(os.urandom(2 * ab.BLOC + 7))
    sortie = str(tmp_path / 'f.kbak')
    ab.creer(sortie, appli=kw.get('appli', 'kbmc'), version=kw.get('version', '0.4.0'), hote='h', phrase=PHRASE,
             dossier=str(d))
    return sortie


def test_mauvaise_phrase(tmp_path):
    f = _fichier(tmp_path)
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.ouvrir(f, 'une autre phrase de passe', str(tmp_path / 'o'))
    assert e.value.code == 'phrase'
    assert 'passphrase' in e.value.message('en')


def test_alteration_refusee(tmp_path):
    f = _fichier(tmp_path)
    data = bytearray(open(f, 'rb').read())
    data[-100] ^= 0x01
    open(f, 'wb').write(bytes(data))
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.ouvrir(f, PHRASE, str(tmp_path / 'o'))
    assert e.value.code in ('phrase', 'integrite')


def test_entete_alteree_refusee(tmp_path):
    f = _fichier(tmp_path)
    data = open(f, 'rb').read().replace(b'"version":"0.4.0"', b'"version":"0.3.0"', 1)
    assert b'"version":"0.3.0"' in data
    open(f, 'wb').write(data)
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.ouvrir(f, PHRASE, str(tmp_path / 'o'))
    assert e.value.code == 'phrase'


def test_troncature_refusee(tmp_path):
    f = _fichier(tmp_path)
    data = open(f, 'rb').read()
    for coupe in (len(data) - 1, len(data) // 2, data.index(b'\n', len(ab.MAGIC)) + 5):
        open(f, 'wb').write(data[:coupe])
        with pytest.raises(ab.ErreurSauvegarde) as e:
            ab.ouvrir(f, PHRASE, str(tmp_path / 'o'))
        assert e.value.code in ('tronque', 'phrase', 'integrite')


def test_compatibilite(tmp_path):
    f = _fichier(tmp_path, version='0.5.0')
    e = ab.lire_entete(f)
    with pytest.raises(ab.ErreurSauvegarde) as x:
        ab.verifier_compatibilite(e, 'kbmc', '0.4.0')
    assert x.value.code == 'version'
    with pytest.raises(ab.ErreurSauvegarde) as x:
        ab.verifier_compatibilite(e, 'kassette', '9.0.0')
    assert x.value.code == 'appli'
    ab.verifier_compatibilite(e, 'kbmc', '0.5.0')
    ab.verifier_compatibilite(e, 'kbmc', '0.10.0')
    with pytest.raises(ab.ErreurSauvegarde):
        ab.apercu(f, PHRASE, 'kbmc', '0.4.0')
    a = ab.apercu(f, PHRASE, 'kbmc', '0.5.0')
    assert a['elements'] == [{'chemin': 'x.txt', 'taille': 2 * ab.BLOC + 7}]


def test_pas_un_kbak(tmp_path):
    p = tmp_path / 'n.kbak'
    p.write_bytes(b'PK\x03\x04 pas une sauvegarde')
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.lire_entete(str(p))
    assert e.value.code == 'magic'


def _fabriquer(tmp_path, membres, *, app='kbmc', version='0.4.0', manifest=None):
    """Fichier .kbak fabriqué à la main selon la norme (octet pour octet), avec des membres tar choisis."""
    import base64
    import zstandard
    created = '2026-12-26T10:00:00+01:00'
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w', format=tarfile.PAX_FORMAT) as tar:
        files = [{'path': n, 'size': len(b), 'sha256': hashlib.sha256(b).hexdigest()} for n, b in membres]
        m = manifest or {'app': app, 'version': version, 'created': created, 'host': 'poste01', 'files': files}
        mb = json.dumps(m).encode()
        for n, b in [('manifest.json', mb)] + list(membres):
            ti = tarfile.TarInfo(n)
            ti.size = len(b)
            tar.addfile(ti, io.BytesIO(b))
    zst = zstandard.ZstdCompressor().compress(buf.getvalue())
    sel, nonce = os.urandom(16), os.urandom(12)
    ligne = ('{"format":1,"app":"%s","version":"%s","created":"%s","host":"poste01","sha256":"%s",'
             '"kdf":{"name":"scrypt","log_n":15,"r":8,"p":1,"salt":"%s"},'
             '"cipher":{"name":"AES-256-GCM","nonce":"%s"}}' % (
                 app, version, created, hashlib.sha256(zst).hexdigest(), base64.b64encode(sel).decode(),
                 base64.b64encode(nonce).decode())).encode()
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    cle = hashlib.scrypt(PHRASE.encode(), salt=sel, n=1 << 15, r=8, p=1, maxmem=1 << 30, dklen=32)
    f = tmp_path / 'fabrique.kbak'
    f.write_bytes(b'KBAK1\n' + ligne + b'\n' + AESGCM(cle).encrypt(nonce, zst, ligne))
    return f


def test_format_norme_lu_et_ecrit(tmp_path):
    """Interopérabilité : un fichier construit à la main selon la norme est lu ; un fichier écrit par le module a
    exactement la structure de la norme (clés de l'en-tête dans l'ordre, GCM en un message, AAD = ligne)."""
    import base64
    import zstandard
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    f = _fabriquer(tmp_path, [('data/files/a.json', b'{"a":1}'), ('data/b.bin', os.urandom(5000))])
    entete, manifest = ab.ouvrir(str(f), PHRASE, str(tmp_path / 'o'))
    assert entete['host'] == 'poste01' and (tmp_path / 'o' / 'files' / 'a.json').read_bytes() == b'{"a":1}'
    assert sorted(e['chemin'] for e in manifest['elements']) == ['b.bin', 'files/a.json']
    # écrit par le module, relu à la main
    g = _fichier(tmp_path)
    data = open(g, 'rb').read()
    assert data[:6] == b'KBAK1\n'
    fin = data.index(b'\n', 6)
    ligne = data[6:fin]
    e = json.loads(ligne)
    assert list(e) == ['format', 'app', 'version', 'created', 'host', 'sha256', 'kdf', 'cipher']
    assert list(e['kdf']) == ['name', 'log_n', 'r', 'p', 'salt'] and list(e['cipher']) == ['name', 'nonce']
    assert ligne.startswith(b'{"format":1,"app":"kbmc","version":"0.4.0","created":"')
    assert e['kdf'] == dict(e['kdf'], name='scrypt', log_n=15, r=8, p=1)
    sel, nonce = base64.b64decode(e['kdf']['salt']), base64.b64decode(e['cipher']['nonce'])
    assert len(sel) == 16 and len(nonce) == 12
    cle = hashlib.scrypt(PHRASE.encode(), salt=sel, n=1 << 15, r=8, p=1, maxmem=1 << 30, dklen=32)
    zst = AESGCM(cle).decrypt(nonce, data[fin + 1:], ligne)
    assert hashlib.sha256(zst).hexdigest() == e['sha256']
    tar = tarfile.open(fileobj=io.BytesIO(zstandard.ZstdDecompressor().decompress(zst, max_output_size=1 << 26)))
    noms = tar.getnames()
    assert noms[0] == 'manifest.json' and noms[1:] == ['data/x.txt']
    m = json.loads(tar.extractfile('manifest.json').read())
    assert list(m) == ['app', 'version', 'created', 'host', 'files'] and m['created'] == e['created']
    assert list(m['files'][0]) == ['path', 'size', 'sha256'] and m['files'][0]['path'] == 'data/x.txt'


def test_chemin_hors_dossier_refuse(tmp_path):
    """Une archive portant ../ ou hors de data/ (fabriquée à la main) n'est jamais extraite hors du dossier."""
    for nom in ('data/../../evade.txt', '../evade.txt', 'autre/x.txt'):
        f = _fabriquer(tmp_path, [(nom, b'abc')])
        with pytest.raises(ab.ErreurSauvegarde) as e:
            ab.ouvrir(str(f), PHRASE, str(tmp_path / 'o' / 'p'))
        assert e.value.code == 'integrite'
        assert not (tmp_path / 'o' / 'evade.txt').exists() and not (tmp_path / 'evade.txt').exists()


def test_manifeste_incoherent_refuse(tmp_path):
    f = _fabriquer(tmp_path, [('data/a', b'abc')], manifest={'app': 'kbmc', 'version': '0.4.0', 'created': 'x',
                                                             'host': 'poste01', 'files': []})
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.ouvrir(str(f), PHRASE, str(tmp_path / 'o'))
    assert e.value.code == 'integrite'


def test_phrase_courte():
    with pytest.raises(ab.ErreurSauvegarde) as e:
        ab.verifier_phrase('court')
    assert e.value.code == 'phrase_courte'


def test_nom_et_retention():
    q = dt.datetime(2026, 12, 26, 2, 0, 5)
    assert ab.nom_fichier('kbmc', 'kbmc 01a', '0.4.0', q) == 'kbmc-kbmc-01a-20261226-020005-v0.4.0.kbak'
    noms = [ab.nom_fichier('kbmc', 'h1', '0.4.0', q + dt.timedelta(days=i)) for i in range(5)]
    noms += ['kbmc-h2-20261201-020000-v0.4.0.kbak', 'autre.kbak', 'kassette-h1-20261201-020000-v0.3.0.kbak']
    partis = ab.a_supprimer(noms, 'kbmc', 'h1', 3)
    assert partis == noms[:2]
    assert ab.a_supprimer(noms, 'kbmc', 'h1', 14) == []
    with pytest.raises(ab.ErreurSauvegarde):
        ab.nom_valide('../x.kbak')
    with pytest.raises(ab.ErreurSauvegarde):
        ab.nom_valide('x"; rm -rf.kbak')


def test_echeances():
    r = ab.valider_reglages({'actif': True, 'destination': {'type': 'smb', 'hote': 'nas.lab', 'partage': 'b'}})
    assert r['heure'] == '02:00' and r['retention'] == 14 and r['frequence'] == 'quotidienne'
    t = dt.datetime(2026, 12, 26, 1, 0).astimezone()
    assert ab.prochaine_echeance(r, t).hour == 2 and ab.prochaine_echeance(r, t).day == 26
    t2 = dt.datetime(2026, 12, 26, 3, 0).astimezone()
    assert ab.prochaine_echeance(r, t2).day == 27
    hebdo = dict(r, frequence='hebdomadaire', jour=0)       # lundi
    assert ab.prochaine_echeance(hebdo, t2).weekday() == 0
    derniere = dt.datetime(2026, 12, 25, 2, 0, 3).astimezone().timestamp()
    assert ab.a_lancer(r, derniere, dt.datetime(2026, 12, 26, 2, 0, 30).astimezone())
    assert not ab.a_lancer(r, derniere, dt.datetime(2026, 12, 26, 1, 59).astimezone())
    assert not ab.a_lancer(dict(r, actif=False), derniere, dt.datetime(2026, 12, 27).astimezone())


def test_validation_destinations():
    d = ab.valider_destination({'type': 'nfs', 'hote': '192.0.2.5', 'export': '/srv/kbak', 'chemin': '/a/b/'})
    assert d['export'] == '/srv/kbak' and d['chemin'] == 'a/b'
    assert ab.Destination(d).decrire() == 'nfs://192.0.2.5/srv/kbak/a/b'
    s = ab.Destination({'type': 'sftp', 'hote': 'nas', 'utilisateur': 'sauve', 'port': 2222})
    assert s.port == 2222 and s.decrire() == 'sftp://sauve@nas:2222'
    assert ab.Destination({'type': 'smb', 'hote': 'nas', 'partage': 'kbak'}).port == 445
    for mauvais in ({'type': 'smb', 'hote': 'nas;rm', 'partage': 'x'},
                    {'type': 'smb', 'hote': 'nas', 'partage': 'x"y'},
                    {'type': 'smb', 'hote': 'nas', 'partage': 'x', 'chemin': '../etc'},
                    {'type': 'nfs', 'hote': 'nas', 'export': ''},
                    {'type': 'sftp', 'hote': 'nas', 'utilisateur': 'a b'},
                    {'type': 'ftp', 'hote': 'nas'}):
        with pytest.raises(ab.ErreurSauvegarde):
            ab.valider_destination(mauvais)
    with pytest.raises(ab.ErreurSauvegarde):
        ab.valider_reglages({'heure': '25:00'})
    with pytest.raises(ab.ErreurSauvegarde):
        ab.valider_reglages({'retention': 0})
