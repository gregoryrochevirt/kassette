"""Mises à jour de kassette : version disponible selon la source (Releases GitHub, Releases GitLab, serveur HTTP,
fichier déposé), téléchargement du paquet kassette_<version>_all.deb vérifié par SHA-256, installation par le moteur
root (unité systemd transitoire). Aucune vérification automatique : seulement sur demande (bouton Vérifier)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import time
import urllib.parse
import urllib.request

from .. import __version__
from . import auth, store

GITHUB = 'https://api.github.com/repos/gregoryrochevirt/kassette/releases/latest'
DIR = 'updates'
DEB_RE = re.compile(r'^kassette_([0-9][0-9A-Za-z.+~-]{0,40})_all\.deb$')
MAX = 64 * 1024 * 1024


def _dir() -> str:
    d = os.path.join(store.DIR, DIR)
    os.makedirs(d, mode=0o750, exist_ok=True)
    return d


def vt(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r'[.+~-]', v.lstrip('v')))


def _get(url: str, binary: bool = False, limit: int = 2_000_000):
    req = urllib.request.Request(url, headers={'User-Agent': 'kassette/' + __version__,
                                               'Accept': '*/*' if binary else 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=60, context=ssl.create_default_context()) as r:
            data = r.read(limit + 1)
    except (OSError, ValueError) as e:
        raise auth.kerr(502, 'maj.source', raison=str(e)) from None
    if len(data) > limit:
        raise auth.kerr(502, 'maj.source', raison='file too large')
    return data if binary else json.loads(data)


def _sha_from(text: str, name: str) -> str | None:
    for l in text.splitlines():
        f = l.split()
        if len(f) >= 2 and f[-1].lstrip('*') == name and re.fullmatch(r'[0-9a-f]{64}', f[0]):
            return f[0]
        if len(f) == 1 and re.fullmatch(r'[0-9a-f]{64}', f[0]):
            return f[0]
    return None


def check() -> dict:
    u = store.load_config().updates
    out = {'current': __version__, 'source': u.source, 'checked': int(time.time()), 'latest': None,
           'available': False, 'notes': '', 'deb_url': None, 'sha256_url': None, 'sha256': None}
    if u.source == 'file':
        return out
    if u.source == 'github':
        r = _get(GITHUB)
        out['latest'], out['notes'] = str(r.get('tag_name', '')).lstrip('v'), r.get('body') or ''
        assets = {a['name']: a['browser_download_url'] for a in r.get('assets', [])}
    elif u.source == 'gitlab':
        if not u.url:
            raise auth.kerr(409, 'maj.url')
        p = urllib.parse.urlsplit(u.url)
        proj = urllib.parse.quote(p.path.strip('/'), safe='')
        r = _get(f'{p.scheme}://{p.netloc}/api/v4/projects/{proj}/releases/permalink/latest')
        out['latest'], out['notes'] = str(r.get('tag_name', '')).lstrip('v'), r.get('description') or ''
        assets = {l['name']: l.get('direct_asset_url') or l['url'] for l in (r.get('assets') or {}).get('links', [])}
    else:
        if not u.url:
            raise auth.kerr(409, 'maj.url')
        r = _get(u.url)
        out['latest'], out['notes'] = str(r.get('version', '')), r.get('notes') or ''
        assets = {}
        if r.get('url'):
            assets[os.path.basename(urllib.parse.urlsplit(r['url']).path)] = urllib.parse.urljoin(u.url, r['url'])
        out['sha256'] = r.get('sha256')
    deb = f'kassette_{out["latest"]}_all.deb'
    out['deb_url'] = assets.get(deb)
    out['sha256_url'] = assets.get(deb + '.sha256') or assets.get('SHA256SUMS')
    out['available'] = bool(out['latest']) and vt(out['latest']) > vt(__version__)
    st = store.read_json('updates-state.json', {}) or {}
    st['last'] = out
    store.write_json('updates-state.json', st)
    return out


def download(info: dict) -> str:
    """Télécharge le paquet de la version disponible ; empreinte SHA-256 obligatoire (fichier .sha256, SHA256SUMS ou
    champ sha256 du latest.json)."""
    if not info.get('available') or not info.get('deb_url'):
        raise auth.kerr(409, 'maj.aucune')
    name = f'kassette_{info["latest"]}_all.deb'
    want = info.get('sha256')
    if not want and info.get('sha256_url'):
        want = _sha_from(_get(info['sha256_url'], binary=True, limit=200_000).decode(errors='replace'), name)
    if not want:
        raise auth.kerr(502, 'maj.empreinte')
    data = _get(info['deb_url'], binary=True, limit=MAX)
    if hashlib.sha256(data).hexdigest() != want.lower():
        raise auth.kerr(502, 'maj.empreinte')
    p = os.path.join(_dir(), name)
    with open(p, 'wb') as f:
        f.write(data)
    return name


def save_upload(name: str, data: bytes) -> dict:
    m = DEB_RE.fullmatch(os.path.basename(name or ''))
    if not m:
        raise auth.kerr(422, 'maj.fichier')
    if len(data) > MAX or not data.startswith(b'!<arch>\n'):
        raise auth.kerr(422, 'maj.fichier')
    with open(os.path.join(_dir(), m.group(0)), 'wb') as f:
        f.write(data)
    st = store.read_json('updates-state.json', {}) or {}
    st['uploaded'] = {'name': m.group(0), 'version': m.group(1), 'sha256': hashlib.sha256(data).hexdigest(),
                      'ts': int(time.time())}
    store.write_json('updates-state.json', st)
    return st['uploaded']


def install_log() -> str:
    try:
        return open(os.path.join(_dir(), 'install.log'), encoding='utf-8', errors='replace').read()[-6000:]
    except FileNotFoundError:
        return ''
