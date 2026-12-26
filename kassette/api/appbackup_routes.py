"""API /api/v1/appbackup : sauvegarde de l'application (administrateur) et restauration depuis l'assistant de
premier démarrage (/api/v1/setup/restore/…, avant la création du compte : code d'enrôlement de la console ou compte
reçu par les propriétés OVF)."""
from __future__ import annotations

import os
import time

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import appbackup as ab
from . import appbackup_svc as svc
from . import auth, store

router = APIRouter()
UPLOAD_MAX = 64 << 30


def ip(request: Request) -> str:
    return request.client.host if request.client else '?'


# ---------------------------------------------------------------- administration

@router.get('/api/appbackup')
def appbackup_get(user: auth.User = Depends(auth.need('admin'))):
    return {'settings': svc.public_settings(), 'state': svc.summary(), 'local': svc.local_files(),
            'ports': ab.PORTS_DESTINATION, 'hostname': svc.hostname()}


@router.get('/api/appbackup/settings')
def settings_get(user: auth.User = Depends(auth.need('admin'))):
    return svc.public_settings()


@router.put('/api/appbackup/settings')
def settings_put(request: Request, body: dict = Body(...), user: auth.User = Depends(auth.need('admin'))):
    r = svc.save_settings(body)
    store.audit(user, 'appbackup.settings', {k: r[k] for k in ('actif', 'frequence', 'heure', 'jour', 'retention',
                                                               'options')}
                | {'destination': {k: v for k, v in r['destination'].items() if v not in ('', None)},
                   'password': 'changed' if body.get('password') is not None else 'unchanged',
                   'passphrase': 'changed' if body.get('passphrase') is not None else 'unchanged'}, ip(request))
    return svc.public_settings()


class TestIn(BaseModel):
    destination: dict | None = None
    password: str | None = Field(None, max_length=500)


@router.post('/api/appbackup/test')
def destination_test(request: Request, body: TestIn = Body(default=TestIn()),
                     user: auth.User = Depends(auth.need('admin'))):
    r = dict(svc.settings(), destination=body.destination) if body.destination else svc.settings()
    if not r['destination'].get('hote'):
        raise auth.kerr(409, 'sauvegarde.destination_absente')
    try:
        res = svc.destination(r, body.password).tester()
    except ab.ErreurSauvegarde as e:
        store.audit(user, 'appbackup.test.failed', {'error': e.message('en')}, ip(request))
        raise
    store.audit(user, 'appbackup.test', {'destination': res['destination']}, ip(request))
    return res


def _reglages(destination: dict | None) -> dict:
    """Destination donnée (assistant, autre partage) ou destination enregistrée."""
    if destination:
        return dict(ab.reglages_defaut(), destination=ab.valider_destination(destination))
    r = svc.settings()
    if not r['destination'].get('hote'):
        raise auth.kerr(409, 'sauvegarde.destination_absente')
    return r


@router.get('/api/appbackup/destination')
def destination_list(user: auth.User = Depends(auth.need('admin'))):
    dst = svc.destination(_reglages(None))
    return {'destination': dst.decrire(), 'files': dst.lister()}


@router.post('/api/appbackup/destination')
def destination_list_other(body: TestIn, user: auth.User = Depends(auth.need('admin'))):
    """Fichiers d'une autre destination (mot de passe donné, rien n'est enregistré)."""
    dst = svc.destination(_reglages(body.destination), body.password if body.destination else None)
    return {'destination': dst.decrire(), 'files': dst.lister()}


class RunIn(BaseModel):
    passphrase: str | None = Field(None, max_length=1024)
    send: bool = False                 # envoyer aussi à la destination
    cartridges: bool | None = None     # None : réglage enregistré
    wait: bool = False


@router.post('/api/appbackup/run')
def run(request: Request, body: RunIn = Body(default=RunIn()), user: auth.User = Depends(auth.need('admin'))):
    kw = {'phrase': body.passphrase or None, 'envoyer': body.send, 'cartouches': body.cartridges}
    if body.wait:
        return svc.lancer('manual', user, ip(request), **kw)
    if not (body.passphrase or svc.secrets().get('passphrase')):
        raise auth.kerr(409, 'sauvegarde.phrase_absente')
    svc.lancer_en_fond('manual', user, ip(request), **kw)
    return {'started': True}


@router.get('/api/appbackup/files/{name}')
def download(name: str, request: Request, user: auth.User = Depends(auth.need('admin'))):
    p = svc.local_path(name)
    store.audit(user, 'appbackup.download', {'file': name}, ip(request))
    return FileResponse(p, media_type='application/octet-stream', filename=name)


@router.delete('/api/appbackup/files/{name}')
def delete(name: str, request: Request, user: auth.User = Depends(auth.need('admin'))):
    os.unlink(svc.local_path(name))
    store.audit(user, 'appbackup.delete', {'file': name}, ip(request))
    return {'ok': True}


async def _recevoir(request: Request, name: str) -> dict:
    """Fichier envoyé par le navigateur (corps brut, en flux) rangé avec les sauvegardes locales."""
    nom = ab.nom_valide(name)
    cible = os.path.join(svc.local_dir(), nom)
    tmp = cible + '.partiel'
    n = 0
    try:
        with open(tmp, 'wb') as f:
            os.fchmod(f.fileno(), 0o600)
            async for morceau in request.stream():
                n += len(morceau)
                if n > UPLOAD_MAX:
                    raise ab.ErreurSauvegarde('champ', champ='taille')
                f.write(morceau)
        e = ab.lire_entete(tmp)
        ab.verifier_compatibilite(e, svc.APPLI, svc.__version__)
        os.replace(tmp, cible)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {'name': nom, 'size': n, 'header': {k: e.get(k) for k in ('app', 'version', 'created', 'host')}}


@router.post('/api/appbackup/upload')
async def upload(request: Request, name: str, user: auth.User = Depends(auth.need('admin'))):
    r = await _recevoir(request, name)
    store.audit(user, 'appbackup.upload', {'file': r['name'], 'size': r['size']}, ip(request))
    return r


class Source(BaseModel):
    source: str = Field('local', pattern=r'^(local|destination)$')
    name: str = Field(max_length=220)
    passphrase: str = Field(max_length=1024)
    destination: dict | None = None                 # destination donnée ; absente : destination enregistrée
    destination_password: str | None = Field(None, max_length=500)


def _chemin(body) -> str:
    if body.source == 'destination':
        return svc.recuperer(body.name, _reglages(body.destination),
                             (body.destination_password or '') if body.destination else None)
    return svc.local_path(body.name)


@router.post('/api/appbackup/preview')
def preview(body: Source, user: auth.User = Depends(auth.need('admin'))):
    return svc.apercu(_chemin(body), body.passphrase)


class RestoreIn(Source):
    totp: str | None = Field(None, max_length=8)
    password: str | None = Field(None, max_length=256)
    network: bool = False


@router.post('/api/appbackup/restore')
def restore(body: RestoreIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    auth.require_reauth(body.totp, body.password, ip(request), user)
    return svc.restaurer(_chemin(body), body.passphrase, user, ip(request), reseau=body.network)


# ---------------------------------------------------------------- assistant de premier démarrage

SESSION_TTL = 3600


class SessionIn(BaseModel):
    code: str | None = Field(None, max_length=64)
    username: str | None = Field(None, max_length=64)
    password: str | None = Field(None, max_length=256)


def _setup_ok(session: str | None):
    if auth.setup_mode() == 'done':
        raise auth.kerr(409, 'enrol.deja_fait')
    if not (auth.unsign(session) or {}).get('restore'):
        raise auth.kerr(409, 'enrol.expire')


@router.post('/api/setup/restore/session')
def setup_session(body: SessionIn, request: Request):
    """Droit de restaurer avant la création du compte : code d'enrôlement (console) ou compte reçu par l'OVF."""
    auth.throttle(ip(request))
    mode = auth.setup_mode()
    if mode == 'done':
        raise auth.kerr(409, 'enrol.deja_fait')
    if mode == 'code':
        expected = auth.setup_code()
        if not expected or not body.code or body.code.strip().upper() != expected.upper():
            auth.fail(ip(request))
            raise auth.kerr(401, 'enrol.code_faux')
    else:
        auth.check_credentials(body.username or '', body.password or '', ip(request))
    return {'session': auth.sign({'restore': 1, 'exp': int(time.time()) + SESSION_TTL})}


@router.post('/api/setup/restore/upload')
async def setup_upload(request: Request, name: str, session: str):
    _setup_ok(session)
    r = await _recevoir(request, name)
    store.audit('setup', 'appbackup.upload', {'file': r['name'], 'size': r['size']}, ip(request), method='setup')
    return r


class SetupDest(BaseModel):
    session: str = Field(max_length=500)
    destination: dict
    destination_password: str | None = Field(None, max_length=500)


@router.post('/api/setup/restore/destination')
def setup_destination(body: SetupDest, request: Request):
    _setup_ok(body.session)
    auth.throttle(ip(request))
    dst = svc.destination(_reglages(body.destination), body.destination_password or '')
    return {'destination': dst.decrire(), 'files': dst.lister()}


class SetupSource(Source):
    session: str = Field(max_length=500)
    network: bool = False


def _setup_chemin(body: SetupSource) -> str:
    if body.source == 'destination' and not body.destination:
        raise auth.kerr(409, 'sauvegarde.destination_absente')
    return _chemin(body)


@router.post('/api/setup/restore/preview')
def setup_preview(body: SetupSource, request: Request):
    _setup_ok(body.session)
    auth.throttle(ip(request))
    try:
        return svc.apercu(_setup_chemin(body), body.passphrase)
    except ab.ErreurSauvegarde as e:
        if e.code == 'phrase':
            auth.fail(ip(request))
        raise


@router.post('/api/setup/restore/apply')
def setup_apply(body: SetupSource, request: Request):
    _setup_ok(body.session)
    auth.throttle(ip(request))
    return svc.restaurer(_setup_chemin(body), body.passphrase, 'setup', ip(request), reseau=body.network)
