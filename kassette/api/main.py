"""kassette-api : API REST et interface web (HTTPS), utilisateur kassette sans privilège."""
from __future__ import annotations

import os
import re
import socket
import ssl
import time

from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__, configfile, crypto, messages, mhvtl
from ..model import (BARCODE_RE, IQN_RE, NAME_RE, SUFFIX, USER_RE, Cartridge, Config, Initiator, Library, Secrets,
                     cartridge_range, json_schema)
from . import agent, auth, store

STATIC = os.path.join(os.path.dirname(__file__), 'static')
app = FastAPI(title='kassette', version=__version__, docs_url=None, redoc_url=None, openapi_url='/api/openapi.json')
_LIVE: dict[int, tuple[float, dict]] = {}


def _err(req: Request, detail, status: int, headers=None):
    body = {'detail': messages.localize(detail, messages.lang_of(req.headers))}
    if isinstance(detail, dict) and detail.get('key'):   # message commun : clé et paramètres pour l'interface
        body.update(key=detail['key'], params=detail.get('params') or {})
    return JSONResponse(body, status_code=status, headers=headers)


@app.exception_handler(agent.AgentError)
async def _agent_err(req, exc):
    return _err(req, str(exc), 409)


@app.exception_handler(configfile.ConfigFileError)
async def _cfg_err(req, exc):
    return _err(req, str(exc), 422)


@app.exception_handler(StarletteHTTPException)
async def _http_err(req, exc):
    return _err(req, exc.detail, exc.status_code, getattr(exc, 'headers', None))


@app.exception_handler(RequestValidationError)
async def _validation_err(req, exc):
    return _err(req, jsonable_encoder(exc.errors(), exclude={'input', 'ctx', 'url'}), 422)


@app.middleware('http')
async def _headers(request: Request, call_next):
    # API commune des appliances : /api/v1/… ; les chemins /api/… de la 0.1 restent servis (alias)
    if request.scope['path'].startswith('/api/v1/'):
        request.scope['path'] = '/api/' + request.scope['path'][len('/api/v1/'):]
        request.scope['raw_path'] = request.scope['path'].encode()
    resp = await call_next(request)
    resp.headers['Content-Security-Policy'] = ("default-src 'self'; img-src 'self' data:; style-src 'self'; "
                                               "script-src 'self'; frame-ancestors 'none'; base-uri 'none'")
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['Referrer-Policy'] = 'no-referrer'
    resp.headers['Strict-Transport-Security'] = 'max-age=31536000'
    if request.url.path.startswith('/api/'):
        resp.headers['Cache-Control'] = 'no-store'
    return resp


def ip(request: Request) -> str:
    return request.client.host if request.client else '?'


def machine_id() -> str:
    try:
        return open('/etc/machine-id').read().strip()
    except OSError:
        return '0000'


# ---------------------------------------------------------------- configuration et application

def sync_positions(cfg: Config) -> Config:
    """Recale l'emplacement des cartouches de la configuration sur l'état réel (le logiciel de sauvegarde déplace
    les cartouches). Une cartouche dans un lecteur compte pour son emplacement d'origine ; dans la porte, sans
    emplacement ; une cartouche vue dans la bibliothèque mais absente de la configuration y est ajoutée."""
    for lib in cfg.libraries:
        try:
            st = agent.call('status', libraries=[{'id': lib.id, 'serial': lib.serial}])['libraries'][0]
        except agent.AgentError:
            continue
        inv = st.get('inventory')
        if not inv:
            continue
        where: dict[str, int | None] = {}
        for s in inv['slots']:
            if s['full'] and s['barcode']:
                where[s['barcode']] = s['element']
        for d in inv['drives']:
            if d['full'] and d['barcode']:
                where[d['barcode']] = d['from_slot']
        for m in inv['map']:
            if m['full'] and m['barcode']:
                where[m['barcode']] = None
        known = {c.barcode for c in lib.cartridges}
        for c in lib.cartridges:
            c.slot = where.get(c.barcode)
        for bc, slot in where.items():
            if bc not in known:
                kind = 'clean' if bc.startswith('CLN') else ('worm' if bc[6:] == SUFFIX[lib.generation][1] else 'data')
                lib.cartridges.append(Cartridge(barcode=bc, slot=slot, type=kind))
        # deux cartouches revendiquant le même emplacement (cartouche dans un lecteur + autre posée depuis) :
        # la seconde perd son emplacement
        seen = set()
        for c in lib.cartridges:
            if c.slot is not None:
                if c.slot in seen or c.slot > lib.slots:
                    c.slot = None
                seen.add(c.slot)
    return Config.model_validate(cfg.model_dump())


def ensure_chap(cfg: Config, sec: Secrets) -> list[dict]:
    """Génère les secrets CHAP manquants ; retire ceux d'initiateurs supprimés. Renvoie les secrets créés."""
    created, keep = [], {}
    for lib in cfg.libraries:
        for i in lib.initiators:
            if not i.chap_user:
                continue
            k = f'{lib.id}/{i.iqn}'
            if k not in sec.chap:
                sec.chap[k] = crypto.chap_secret()
                created.append({'library': lib.name, 'iqn': i.iqn, 'chap_user': i.chap_user, 'secret': sec.chap[k]})
            keep[k] = sec.chap[k]
    sec.chap = keep
    return created


def apply(cfg: Config, actor: str, action: str, detail: dict, request: Request, force: bool = False) -> dict:
    cfg = Config.model_validate(cfg.model_dump())
    sec = store.load_secrets()
    created = ensure_chap(cfg, sec)
    for lib in cfg.libraries:
        if not lib.serial:
            lib.serial = mhvtl.serial_prefix(machine_id(), lib.id)
    rep = agent.call('apply', config=cfg.model_dump(mode='json'), chap=sec.chap, force=force)
    store.save_secrets(sec)
    store.save_config(cfg)
    _LIVE.clear()
    store.audit(actor, action, dict(detail, restart=rep.get('restart')), ip(request))
    return {'report': rep, 'chap_created': created}


def lib_or_404(cfg: Config, lib_id: int) -> Library:
    lib = cfg.library(lib_id)
    if not lib:
        raise HTTPException(404, 'library not found')
    return lib


# ---------------------------------------------------------------- première installation et session

class SetupStart(BaseModel):
    code: str | None = Field(None, max_length=64)
    username: str | None = Field(None, max_length=64)
    password: str | None = Field(None, max_length=256)
    password2: str | None = Field(None, max_length=256)
    totp_enabled: bool = True


class SetupFinish(BaseModel):
    totp: str = Field(max_length=8)


def check_new_account(username: str, password: str, password2: str | None):
    if not re.fullmatch(USER_RE, username or ''):
        raise auth.kerr(422, 'compte.identifiant')
    if len(password or '') < 12:
        raise auth.kerr(422, 'compte.mdp_court')
    if password2 is not None and password2 != password:
        raise auth.kerr(422, 'compte.mdp_differents')


def refresh_console():
    """Bannière de la console réécrite par le moteur root (code d'enrôlement retiré, compte affiché)."""
    try:
        agent.call('issue_refresh', timeout=30)
    except agent.AgentError:
        pass


def totp_offer(username: str) -> dict:
    """Secret TOTP proposé : QR code (SVG du serveur, obligatoire), secret, URI otpauth (noms de l'API commune :
    qr_svg, totp_secret, otpauth ; anciens noms qr, secret, uri gardés)."""
    secret = crypto.totp_new()
    uri = crypto.otpauth_uri(secret, username, socket.gethostname())
    svg = qr_svg(uri)
    return {'secret': secret, 'uri': uri, 'qr': svg, 'qr_svg': svg, 'totp_secret': secret, 'otpauth': uri}


SETUP_STEPS = ['code', 'account', 'totp', 'machine', 'access', 'done']


def _steps(mode: str, totp: bool) -> list[str]:
    """Frise de l'assistant (règle commune) : une étape sans objet est retirée."""
    return [s for s in SETUP_STEPS if not (s == 'code' and mode != 'code') and not (s == 'totp' and not totp)]


@app.get('/api/setup')
@app.get('/api/setup/status')
def setup_status(request: Request):
    fb = store.read_json('config-firstboot.json') or {}
    if fb.get('error'):
        fb['error'] = messages.localize(fb['error'], messages.lang_of(request.headers))
    cfg = store.load_config()
    mode = auth.setup_mode()
    return {'mode': mode, 'needs_enrollment': mode == 'code', 'hostname': socket.gethostname(), 'version': __version__,
            'username': cfg.admin.username, 'admin_user': cfg.admin.username, 'totp': cfg.admin.totp,
            'totp_default': cfg.admin.totp if mode != 'code' else True, 'local': True,
            'steps': (auth.state().get('wizard_steps') if mode == 'done' and auth.state().get('wizard') == 'pending'
                      else None) or _steps(mode, cfg.admin.totp if mode != 'code' else True),
            'wizard_pending': auth.state().get('wizard') == 'pending',
            'methods': auth_methods(),
            # compte rendu du fichier de configuration lu au premier démarrage (sans secret)
            'firstboot': {k: fb.get(k) for k in ('source', 'applied', 'error')} if fb.get('source') else None}


def _code_ok(code: str | None, request: Request):
    expected = auth.setup_code()
    if not expected or not code or code.strip().upper() != expected.upper():
        auth.fail(ip(request))
        raise auth.kerr(401, 'enrol.code_faux')


def _create_primary(username: str, pw_hash: str, totp_secret: str | None, response: Response, request: Request,
                    mode: str = 'code'):
    with store.LOCK:
        cfg = store.load_config()
        cfg.admin.username, cfg.admin.password_hash, cfg.admin.totp = username, pw_hash, bool(totp_secret)
        store.save_config(cfg)
        sec = store.load_secrets()
        sec.admin_totp = totp_secret
        store.save_secrets(sec)
    for f in ('setup-code', 'setup-pending.json'):
        store.remove(f)
    auth.bump_generation()
    # frise gardée telle qu'elle était à l'enrôlement (étapes 4 à 6 à la suite, mêmes numéros)
    auth.set_state(wizard='pending', wizard_steps=_steps(mode, bool(totp_secret)))
    auth.set_session(response, auth.User(username, 'admin', 'local'))
    store.audit(username, 'auth.setup', {'totp': bool(totp_secret)}, ip(request))
    refresh_console()


@app.post('/api/setup/start')
def setup_start(body: SetupStart, request: Request, response: Response):
    """Étape 1 (API commune) : {code} seul → {session} (15 min). Forme combinée (0.2.0, gardée) : code d'enrôlement,
    identifiant, mot de passe, case TOTP ; ou, compte reçu par l'OVF, identifiant + mot de passe."""
    auth.throttle(ip(request))
    mode = auth.setup_mode()
    if mode == 'done':
        raise auth.kerr(409, 'enrol.deja_fait')
    if body.username is None:
        if mode != 'code':
            raise auth.kerr(409, 'enrol.deja_fait')
        _code_ok(body.code, request)
        return {'session': auth.sign({'setup': 1, 'exp': int(time.time()) + 900})}
    return _setup_account(body, None, request, response)


class SetupAccount(BaseModel):
    session: str | None = Field(None, max_length=500)
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)
    password2: str | None = Field(None, max_length=256)
    totp: bool = True


@app.post('/api/setup/account')
def setup_account(body: SetupAccount, request: Request, response: Response):
    """Étape 2 : compte administrateur. Double authentification cochée : QR code renvoyé (étape 3) ; décochée :
    compte créé, session ouverte."""
    auth.throttle(ip(request))
    if auth.setup_mode() == 'done':
        raise auth.kerr(409, 'enrol.deja_fait')
    return _setup_account(SetupStart(username=body.username, password=body.password, password2=body.password2,
                                     totp_enabled=body.totp), body.session, request, response)


def _setup_account(body: SetupStart, session: str | None, request: Request, response: Response):
    mode = auth.setup_mode()
    cfg = store.load_config()
    if mode == 'code':
        if session is not None:
            if not (auth.unsign(session) or {}).get('setup'):
                raise auth.kerr(409, 'enrol.expire')
        else:
            _code_ok(body.code, request)
        check_new_account(body.username, body.password, body.password2)
        pw_hash = crypto.hash_password(body.password)
        if not body.totp_enabled:
            _create_primary(body.username, pw_hash, None, response, request)
            return {'done': True}
    else:
        auth.check_credentials(body.username, body.password or '', ip(request))
        pw_hash = cfg.admin.password_hash
    offer = totp_offer(body.username)
    store.write_json('setup-pending.json', {'username': body.username, 'password_hash': pw_hash,
                                            'totp': offer['secret'], 'ts': int(time.time()), 'mode': mode})
    return dict(offer, done=False)


class SetupTotp(BaseModel):
    code: str | None = Field(None, max_length=8)
    totp: str | None = Field(None, max_length=8)
    session: str | None = Field(None, max_length=500)


@app.post('/api/setup/totp')
def setup_totp(body: SetupTotp, request: Request, response: Response):
    """Étape 3 : code à 6 chiffres de l'application ; le compte est créé, session ouverte."""
    auth.throttle(ip(request))
    p = store.read_json('setup-pending.json')
    if auth.setup_mode() == 'done':
        raise auth.kerr(409, 'enrol.deja_fait')
    if not p or time.time() - p['ts'] > 900:
        raise auth.kerr(409, 'enrol.expire')
    if not crypto.totp_check(p['totp'], (body.code or body.totp or '').strip()):
        auth.fail(ip(request))
        raise auth.kerr(401, 'auth.totp_faux')
    _create_primary(p['username'], p['password_hash'], p['totp'], response, request, p.get('mode', 'code'))
    return {'ok': True, 'key': 'totp.active'}


@app.post('/api/setup/finish')
def setup_finish(request: Request, response: Response, body: dict = Body(default={})):
    """Étape 6 « Terminé » (session administrateur) ; avec {totp} : forme 0.2.0 de l'étape 3, gardée."""
    if body.get('totp'):
        return setup_totp(SetupTotp(totp=str(body['totp'])[:8]), request, response)
    user = auth.need('admin')(request)
    auth.set_state(wizard=None, wizard_steps=None)
    store.audit(user, 'setup.finish', {}, ip(request))
    return {'ok': True}


class MachineIn(BaseModel):
    hostname: str = Field(max_length=63)
    timezone: str = Field(max_length=64)
    ntp: list[str] = Field(default_factory=list, max_length=8)


@app.put('/api/setup/machine')
@app.put('/api/system/host')
def system_host(body: MachineIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    """Nom d'hôte, fuseau horaire, serveurs NTP (étape 4 de l'assistant, carte « Réglages de la machine »)."""
    cfg = store.load_config()
    try:
        new = Config.model_validate(dict(cfg.model_dump(mode='json'),
                                         system={'hostname': body.hostname, 'timezone': body.timezone,
                                                 'ntp': body.ntp or cfg.system.ntp}))
    except Exception as e:
        raise HTTPException(422, f'invalid settings: {e}') from None
    res = agent.call('system_apply', system=new.system.model_dump(mode='json'), network=None)
    store.save_config(new)
    store.audit(user, 'system.host', new.system.model_dump(mode='json'), ip(request))
    refresh_console()
    return {'ok': True, 'system': res}


@app.put('/api/setup/access')
def setup_access(request: Request, body: dict = Body(...), user: auth.User = Depends(auth.need('admin'))):
    """Étape 5 « Accès centralisé » : {oidc?, ad?} (même schéma que la page Accès & sécurité)."""
    out = {}
    if body.get('oidc') is not None:
        out['oidc'] = access_oidc(OidcIn.model_validate(body['oidc']), request, user)
    if body.get('ad') is not None:
        out['ad'] = access_ad(AdIn.model_validate(body['ad']), request, user)
    return {'ok': True, **out}


def qr_svg(data: str) -> str:
    """QR code SVG (python3-qrcode, dépendance du paquet) : obligatoire, une erreur ici est un défaut de l'appliance."""
    import io

    import qrcode
    import qrcode.image.svg
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    b = io.BytesIO()
    img.save(b)
    return b.getvalue().decode()


class Login(BaseModel):
    username: str = Field(max_length=256)
    password: str = Field(max_length=256)
    totp: str = Field('', max_length=8)


def auth_methods() -> dict:
    a = store.load_config().access
    return {'local': True, 'oidc': a.oidc.enabled, 'ad': a.ad.enabled}


@app.get('/api/auth/methods')
def auth_methods_route():
    return auth_methods()


@app.post('/api/login')
@app.post('/api/auth/login')
def login(body: Login, request: Request, response: Response):
    u = auth.login(body.username, body.password, body.totp, ip(request))
    auth.set_session(response, u)
    return {'user': u, 'role': u.role, 'method': u.method}


@app.post('/api/logout')
@app.post('/api/auth/logout')
def logout(request: Request, response: Response):
    try:
        store.audit(auth.current(request), 'auth.logout', {}, ip(request))
    except HTTPException:
        pass
    auth.clear_session(response)
    return {'ok': True}


def _base(request: Request) -> str:
    host = request.headers.get('host') or request.url.netloc
    if not re.fullmatch(r'^[A-Za-z0-9.:\[\]-]{1,260}$', host):
        raise HTTPException(400, 'invalid host')
    return 'https://' + host


@app.get('/auth/oidc')
def oidc_login(request: Request):
    from . import sso
    url, cookie = sso.oidc_start(_base(request))
    r = Response(status_code=302, headers={'Location': url})
    # SameSite=Lax : le cookie doit revenir avec la redirection de Keycloak (navigation de premier niveau)
    r.set_cookie(sso.OIDC_COOKIE, cookie, max_age=600, httponly=True, secure=True, samesite='lax', path='/auth')
    return r


@app.get('/auth/callback')
def oidc_callback(request: Request, code: str = '', state: str = '', error: str = ''):
    from . import sso
    r = Response(status_code=302, headers={'Location': '/#/'})
    r.delete_cookie(sso.OIDC_COOKIE, path='/auth')
    try:
        if error:
            raise auth.kerr(401, 'acces.oidc_erreur', raison=error[:200])
        u = sso.oidc_finish(_base(request), code, state, request.cookies.get(sso.OIDC_COOKIE))
    except HTTPException as e:
        d = e.detail if isinstance(e.detail, dict) else {'key': 'auth.refus', 'params': {}}
        store.audit('?', 'auth.refus', {'method': 'oidc', 'key': d.get('key'), **(d.get('params') or {})}, ip(request))
        r.headers['Location'] = '/#/login?err=' + str(d.get('key', 'auth.refus'))
        return r
    auth.set_session(r, u)
    store.audit(u, 'auth.login', {'method': 'oidc', 'role': u.role}, ip(request))
    return r


@app.get('/api/me')
def me(user: auth.User = Depends(auth.current)):
    a = auth.account(user) if user.method == 'local' else None
    return {'user': user, 'role': user.role, 'method': user.method, 'local': a is not None,
            'primary': bool(a and a['primary']), 'hostname': socket.gethostname(), 'version': __version__,
            'totp': bool(a and a['totp']),
            'wizard_pending': user.role == 'admin' and auth.state().get('wizard') == 'pending',
            # mot de passe reçu par les propriétés OVF (lisible dans les options vApp) : changement proposé
            'ovf_password': bool(a and a['primary'] and auth.state().get('ovf_password'))}


# ---------------------------------------------------------------- Mon compte (comptes locaux)

def local_user(request: Request) -> auth.User:
    u = auth.current(request)
    if u.method != 'local' or not auth.account(u):
        raise auth.kerr(409, 'acces.pas_local')
    return u


class PasswordIn(BaseModel):
    current: str = Field(max_length=256)
    new: str = Field(max_length=256)
    new2: str = Field(max_length=256)


@app.post('/api/account/password')
@app.post('/api/me/password')
def account_password(body: PasswordIn, request: Request, response: Response, user: auth.User = Depends(local_user)):
    auth.throttle(ip(request))
    a = auth.account(user)
    if not crypto.check_password(body.current, a['password_hash']):
        auth.fail(ip(request))
        raise auth.kerr(403, 'compte.mdp_actuel')
    check_new_account(user, body.new, body.new2)
    auth.account_update(user, password_hash=crypto.hash_password(body.new))
    if a['primary']:
        auth.set_state(ovf_password=None)
    auth.bump_user(user)
    auth.set_session(response, user)
    store.audit(user, 'account.password', {}, ip(request))
    return {'ok': True, 'key': 'compte.mdp_change'}


@app.post('/api/account/ovf-password-kept')
def account_ovf_kept(request: Request, user: auth.User = Depends(local_user)):
    """« Plus tard » : le changement du mot de passe de l'OVF n'est plus proposé (non bloquant)."""
    auth.set_state(ovf_password=None)
    store.audit(user, 'account.password.kept', {}, ip(request))
    return {'ok': True}


class TotpStart(BaseModel):
    password: str = Field(max_length=256)


@app.post('/api/account/totp/start')
@app.post('/api/me/totp/start')
def account_totp_start(body: TotpStart, request: Request, user: auth.User = Depends(local_user)):
    auth.throttle(ip(request))
    a = auth.account(user)
    if a['totp']:
        raise auth.kerr(409, 'totp.active')
    if not crypto.check_password(body.password, a['password_hash']):
        auth.fail(ip(request))
        raise auth.kerr(403, 'compte.mdp_actuel')
    offer = totp_offer(user)
    store.write_json('totp-pending.json', {'user': str(user), 'totp': offer['secret'], 'ts': int(time.time())})
    return offer


@app.post('/api/account/totp/finish')
@app.post('/api/me/totp/enable')
def account_totp_finish(body: SetupFinish, request: Request, response: Response, user: auth.User = Depends(local_user)):
    auth.throttle(ip(request))
    p = store.read_json('totp-pending.json')
    if not p or time.time() - p['ts'] > 900 or p.get('user', str(user)) != str(user):
        raise auth.kerr(409, 'enrol.expire')
    if not crypto.totp_check(p['totp'], body.totp.strip()):
        auth.fail(ip(request))
        raise auth.kerr(401, 'auth.totp_faux')
    auth.account_update(user, totp=True, secret=p['totp'])
    store.remove('totp-pending.json')
    auth.bump_user(user)
    auth.set_session(response, user)
    store.audit(user, 'account.totp.enable', {}, ip(request))
    return {'ok': True, 'key': 'totp.active'}


@app.post('/api/account/totp/disable')
@app.post('/api/me/totp/disable')
def account_totp_disable(body: SetupFinish, request: Request, response: Response, user: auth.User = Depends(local_user)):
    """Désactivation : un code valide de l'application est exigé."""
    auth.require_reauth(body.totp, ip=ip(request), user=user)
    auth.account_update(user, totp=False, secret=None)
    auth.bump_user(user)
    auth.set_session(response, user)
    store.audit(user, 'account.totp.disable', {}, ip(request))
    return {'ok': True, 'key': 'totp.desactive'}


# ---------------------------------------------------------------- état

def lib_units(lib: Library) -> list[str]:
    return [f'vtllibrary@{lib.id}.service'] + [f'vtltape@{lib.id + n}.service' for n in range(1, lib.drives + 1)]


def live(lib: Library, max_age: float = 2.0) -> dict:
    now = time.time()
    c = _LIVE.get(lib.id)
    if c and now - c[0] < max_age:
        return c[1]
    full = agent.call('status', libraries=[{'id': lib.id, 'serial': lib.serial}], timeout=60)
    st = full['libraries'][0]
    # état des démons de la bibliothèque et de l'export : progression affichée pendant le démarrage
    names = lib_units(lib)
    st['units'] = {u: full['units'].get(u, 'dead') for u in names}
    st['fabrics_unit'] = full['units'].get('mhvtl-fabrics.service', 'dead')
    _LIVE[lib.id] = (now, st)
    return st


def loc_errors(obj, request: Request):
    """Champs « error » / « …_error » d'une réponse d'état traduits dans la langue de l'interface."""
    lang = messages.lang_of(request.headers)
    if lang != 'fr':
        return obj
    def walk(o):
        if isinstance(o, dict):
            return {k: (messages.to_fr(v) if isinstance(v, str) and (k == 'error' or k.endswith('_error')) else walk(v))
                    for k, v in o.items()}
        if isinstance(o, list):
            return [walk(x) for x in o]
        return o
    return walk(obj)


@app.get('/api/status')
def status(request: Request, user: auth.User = Depends(auth.need('reader'))):
    cfg = store.load_config()
    st = agent.call('status', libraries=[{'id': l.id, 'serial': l.serial} for l in cfg.libraries], timeout=60)
    info = agent.call('system_info')
    targets = {t['id']: t for t in st['fabrics'].get('targets', [])}
    libs = []
    for lib, ls in zip(cfg.libraries, st['libraries']):
        t = targets.get(lib.id, {})
        libs.append({'library': lib.model_dump(mode='json'), 'live': ls,
                     'target': mhvtl.target_name(cfg, lib), 'export': t,
                     'sessions': [i['name'] for i in t.get('initiators', []) if i.get('logged_in')],
                     'units': {u: s for u, s in st['units'].items()
                               if u == f'vtllibrary@{lib.id}.service' or
                               any(u == f'vtltape@{lib.id + n}.service' for n in range(1, lib.drives + 1))}})
    return loc_errors({'system': info, 'disk': st['disk'], 'units': st['units'], 'libraries': libs,
                       'mhvtl_version': st['mhvtl_version'], 'version': __version__, 'portal': portal_hint(cfg, info),
                       'base_name': mhvtl.base_name(cfg), 'iscsi': cfg.iscsi.model_dump(mode='json'),
                       'fabrics_error': st['fabrics'].get('error')}, request)


def portal_hint(cfg: Config, info: dict) -> list[str]:
    if cfg.iscsi.portals:
        return cfg.iscsi.portals
    return [f"{a['address'].split('/')[0]}:3260" for a in info.get('addresses', [])]


@app.get('/api/libraries/{lib_id}/live')
def library_live(lib_id: int, request: Request, user: auth.User = Depends(auth.need('reader'))):
    cfg = store.load_config()
    lib = lib_or_404(cfg, lib_id)
    st = live(lib)
    fab = agent.call('fabrics_status')
    t = next((x for x in fab.get('targets', []) if x.get('id') == lib.id), {})
    media = {m['barcode']: m['disk_bytes'] for m in agent.call('media_list', lib_id=lib.id)}
    return loc_errors({'library': lib.model_dump(mode='json'), 'live': st, 'export': t,
                       'sessions': [i['name'] for i in t.get('initiators', []) if i.get('logged_in')],
                       'media': media}, request)


# ---------------------------------------------------------------- bibliothèques

class InitiatorIn(BaseModel):
    iqn: str = Field(pattern=IQN_RE, max_length=223)
    chap: bool = True
    chap_user: str | None = Field(None, pattern=r'^[!-~]{1,255}$')
    comment: str = Field('', max_length=200)


class LibraryIn(BaseModel):
    name: str = Field(pattern=NAME_RE)
    profile: str = Field('ibm', pattern=r'^(ibm|generic)$')
    generation: str = Field('LTO9', pattern=r'^LTO(5|6|7|8|9|10)$')
    drives: int = Field(2, ge=1, le=8)
    slots: int = Field(24, ge=4, le=500)
    map_slots: int = Field(4, ge=1, le=16)
    capacity_mb: int = Field(51200, ge=100, le=40_000_000)
    compression: str = Field('zstd', pattern=r'^(zstd|lz4|lzo|zlib|off)$')
    barcode_prefix: str = Field('KAS', pattern=r'^[A-Z]{1,5}$')
    barcode_start: int = Field(1, ge=0)
    cartridges: int = Field(10, ge=0, le=500)
    cleaning: int = Field(1, ge=0, le=10)
    initiators: list[InitiatorIn] = Field(default_factory=list, max_length=32)
    demo_mode: bool = False


def to_initiators(lib_name: str, items: list[InitiatorIn], old: list[Initiator] | None = None) -> list[Initiator]:
    """Nom CHAP : celui donné, sinon celui déjà attribué à cet initiateur (le secret reste valable), sinon généré."""
    prev = {i.iqn: i for i in old or []}
    out = []
    for n, i in enumerate(items):
        user = None
        if i.chap:
            user = i.chap_user or (prev[i.iqn].chap_user if i.iqn in prev and prev[i.iqn].chap_user else None) \
                or f'kassette-{lib_name}-{n + 1}'
        out.append(Initiator(iqn=i.iqn, chap_user=user, comment=i.comment))
    return out


@app.post('/api/libraries')
def library_create(body: LibraryIn, request: Request, user: auth.User = Depends(auth.need('operator'))):
    cfg = sync_positions(store.load_config())
    if cfg.library(body.name):
        raise HTTPException(409, 'a library with this name already exists')
    used = {l.id for l in cfg.libraries}
    free = [i for i in range(10, 100, 10) if i not in used]
    if not free:
        raise HTTPException(409, 'nine libraries at most')
    lid = free[0]
    if body.cartridges + body.cleaning > body.slots:
        raise HTTPException(422, 'more cartridges than storage slots')
    bcs = cartridge_range(body.barcode_prefix, body.barcode_start, body.cartridges, body.generation) \
        if body.cartridges else []
    cln = cartridge_range('CLN', 1, body.cleaning, body.generation, 'clean') if body.cleaning else []
    taken = {c.barcode for l in cfg.libraries for c in l.cartridges}
    clash = sorted(set(bcs) & taken)
    if clash:
        raise HTTPException(409, f'barcodes already used: {", ".join(clash[:5])}')
    if set(cln) & taken:
        cln = []
    carts = [Cartridge(barcode=b, slot=i + 1) for i, b in enumerate(bcs)]
    carts += [Cartridge(barcode=b, slot=body.slots - i, type='clean') for i, b in enumerate(cln)]
    lib = Library(id=lid, name=body.name, profile=body.profile, generation=body.generation, drives=body.drives,
                  slots=body.slots, map_slots=body.map_slots, capacity_mb=body.capacity_mb,
                  compression=body.compression, serial=mhvtl.serial_prefix(machine_id(), lid), cartridges=carts,
                  initiators=to_initiators(body.name, body.initiators), demo_mode=body.demo_mode)
    cfg.libraries.append(lib)
    return apply(cfg, user, 'library.create', {'library': body.name, 'id': lid}, request)


class LibraryPatch(BaseModel):
    drives: int | None = Field(None, ge=1, le=8)
    slots: int | None = Field(None, ge=4, le=500)
    map_slots: int | None = Field(None, ge=1, le=16)
    capacity_mb: int | None = Field(None, ge=100, le=40_000_000)
    compression: str | None = Field(None, pattern=r'^(zstd|lz4|lzo|zlib|off)$')
    initiators: list[InitiatorIn] | None = None
    demo_mode: bool | None = None
    force: bool = False


@app.patch('/api/libraries/{lib_id}')
def library_patch(lib_id: int, body: LibraryPatch, request: Request, user: auth.User = Depends(auth.need('operator'))):
    cfg = sync_positions(store.load_config())
    lib = lib_or_404(cfg, lib_id)
    for k in ('drives', 'slots', 'map_slots', 'capacity_mb', 'compression', 'demo_mode'):
        v = getattr(body, k)
        if v is not None:
            setattr(lib, k, v)
    if body.initiators is not None:
        lib.initiators = to_initiators(lib.name, body.initiators, lib.initiators)
    try:
        cfg = Config.model_validate(cfg.model_dump())
    except Exception as e:
        raise HTTPException(422, f'invalid change: {e}') from None
    return apply(cfg, user, 'library.modify', {'library': lib.name, 'fields': body.model_dump(exclude_none=True,
                                                                                         exclude={'initiators'})},
                 request, force=body.force)


class Reauth(BaseModel):
    """Confirmation d'une action sensible : code TOTP (double authentification active) ou mot de passe du compte."""
    totp: str | None = Field(None, max_length=8)
    password: str | None = Field(None, max_length=256)


class Confirm(Reauth):
    name: str
    force: bool = False
    purge: bool = True


@app.delete('/api/libraries/{lib_id}')
def library_delete(lib_id: int, body: Confirm, request: Request, user: auth.User = Depends(auth.need('operator'))):
    cfg = store.load_config()
    lib = lib_or_404(cfg, lib_id)
    if body.name != lib.name:
        raise HTTPException(422, 'type the library name to confirm')
    auth.require_reauth(body.totp, body.password, ip(request), user)
    cfg.libraries = [l for l in cfg.libraries if l.id != lib_id]
    r = apply(cfg, user, 'library.delete', {'library': lib.name, 'purge': body.purge}, request, force=body.force)
    if body.purge:
        agent.call('library_purge', lib_id=lib_id)
    return r


class CartridgesIn(BaseModel):
    prefix: str = Field('KAS', pattern=r'^[A-Z]{1,5}$')
    start: int = Field(1, ge=0)
    count: int = Field(1, ge=1, le=500)
    kind: str = Field('data', pattern=r'^(data|worm|clean)$')
    force: bool = False


@app.post('/api/libraries/{lib_id}/cartridges')
def cartridges_add(lib_id: int, body: CartridgesIn, request: Request, user: auth.User = Depends(auth.need('operator'))):
    """Cartouches créées dans les emplacements libres (redémarrage de la bibliothèque, refusé si un initiateur est
    connecté : utiliser alors la porte d'import / export)."""
    cfg = sync_positions(store.load_config())
    lib = lib_or_404(cfg, lib_id)
    bcs = cartridge_range(body.prefix, body.start, body.count, lib.generation, body.kind)
    taken = {c.barcode for l in cfg.libraries for c in l.cartridges}
    clash = sorted(set(bcs) & taken)
    if clash:
        raise HTTPException(409, f'barcodes already used: {", ".join(clash[:5])}')
    used = {c.slot for c in lib.cartridges if c.slot}
    free = [s for s in range(1, lib.slots + 1) if s not in used]
    if len(free) < len(bcs):
        raise HTTPException(409, f'only {len(free)} free slots')
    for bc, s in zip(bcs, free):
        lib.cartridges.append(Cartridge(barcode=bc, slot=s, type=body.kind))
    return apply(cfg, user, 'cartridges.create', {'library': lib.name, 'barcodes': bcs}, request, force=body.force)


@app.delete('/api/libraries/{lib_id}/cartridges/{barcode}')
def cartridge_delete(lib_id: int, barcode: str, body: Confirm, request: Request, user: auth.User = Depends(auth.need('operator'))):
    if not re.fullmatch(BARCODE_RE, barcode):
        raise HTTPException(422, 'invalid barcode')
    if body.name != barcode:
        raise HTTPException(422, 'type the barcode to confirm')
    auth.require_reauth(body.totp, body.password, ip(request), user)
    cfg = sync_positions(store.load_config())
    lib = lib_or_404(cfg, lib_id)
    c = next((x for x in lib.cartridges if x.barcode == barcode), None)
    if not c:
        raise HTTPException(404, 'cartridge not found')
    lib.cartridges = [x for x in lib.cartridges if x.barcode != barcode]
    r = apply(cfg, user, 'cartridge.delete', {'library': lib.name, 'barcode': barcode}, request, force=body.force)
    agent.call('media_delete', lib_id=lib_id, barcode=barcode)
    return r


class MapIn(BaseModel):
    action: str = Field(pattern=r'^(open|close|load|empty)$')
    barcode: str | None = Field(None, pattern=BARCODE_RE)
    kind: str = Field('data', pattern=r'^(data|worm|clean)$')
    prefix: str | None = Field(None, pattern=r'^[A-Z]{1,5}$')
    start: int | None = Field(None, ge=0)


@app.post('/api/libraries/{lib_id}/map')
def map_action(lib_id: int, body: MapIn, request: Request, user: auth.User = Depends(auth.need('operator'))):
    cfg = store.load_config()
    lib = lib_or_404(cfg, lib_id)
    bc = body.barcode
    if body.action == 'load':
        if not bc and body.prefix is not None:
            bc = cartridge_range(body.prefix, body.start or 0, 1, lib.generation, body.kind)[0]
        if not bc:
            raise HTTPException(422, 'barcode required')
        other = next((l for l in cfg.libraries for c in l.cartridges if c.barcode == bc and l.id != lib.id), None)
        if other:
            raise HTTPException(409, f'{bc} belongs to library {other.name}')
        c = next((x for x in lib.cartridges if x.barcode == bc), None)
        if c and c.slot is not None:
            raise HTTPException(409, f'{bc} is already in the library (slot {c.slot})')
        if not c:
            Library.model_validate(dict(lib.model_dump(), cartridges=[{'barcode': bc, 'type': body.kind}]))
    out = agent.call('map', lib_id=lib.id, action=body.action, barcode=bc,
                     library=lib.model_dump(mode='json'), kind=body.kind)
    if body.action == 'load' and not any(x.barcode == bc for x in lib.cartridges):
        lib.cartridges.append(Cartridge(barcode=bc, slot=None, type=body.kind))
        store.save_config(Config.model_validate(cfg.model_dump()))
    _LIVE.pop(lib.id, None)
    store.audit(user, f'map.{body.action}', {'library': lib.name, 'barcode': bc, 'answer': out}, ip(request))
    return {'answer': out, 'barcode': bc}


class Reveal(Reauth):
    pass


@app.post('/api/libraries/{lib_id}/chap')
def chap_reveal(lib_id: int, body: Reveal, request: Request, user: auth.User = Depends(auth.need('admin'))):
    auth.require_reauth(body.totp, body.password, ip(request), user)
    cfg = store.load_config()
    lib = lib_or_404(cfg, lib_id)
    sec = store.load_secrets()
    store.audit(user, 'chap.reveal', {'library': lib.name}, ip(request))
    return {'target': mhvtl.target_name(cfg, lib),
            'initiators': [{'iqn': i.iqn, 'chap_user': i.chap_user, 'secret': sec.chap.get(f'{lib.id}/{i.iqn}')}
                           for i in lib.initiators]}


# ---------------------------------------------------------------- journal et audit

@app.get('/api/journal')
def journal(lines: int = 300, since: str | None = None, hide_self: bool = True, user: auth.User = Depends(auth.need('reader'))):
    return agent.call('journal', lines=lines, since=since, hide_self=hide_self)


@app.get('/api/audit')
def audit(limit: int = 500, user: auth.User = Depends(auth.need('reader'))):
    return {'entries': store.audit_tail(max(1, min(limit, 5000))), 'chain_ok': store.audit_verify()}


# ---------------------------------------------------------------- fichier de configuration

class ExportIn(BaseModel):
    passphrase: str | None = Field(None, min_length=12, max_length=256)
    format: str = Field('yaml', pattern=r'^(yaml|json)$')
    comment: str = Field('', max_length=500)


@app.post('/api/config/file/export')
@app.post('/api/config/export')
def config_export(body: ExportIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    cfg = sync_positions(store.load_config())
    txt = configfile.export(cfg, store.load_secrets(), body.passphrase, socket.gethostname(), body.format, body.comment)
    store.audit(user, 'config.file.export', {'secrets': bool(body.passphrase), 'format': body.format}, ip(request))
    return PlainTextResponse(txt, media_type='application/yaml' if body.format == 'yaml' else 'application/json')


class FileIn(BaseModel):
    content: str = Field(max_length=4 << 20)
    passphrase: str | None = Field(None, max_length=256)


@app.post('/api/config/file/preview')
@app.post('/api/config/preview')
def config_preview(body: FileIn, user: auth.User = Depends(auth.need('admin'))):
    new, sec = configfile.parse(body.content, body.passphrase or None)
    cur = sync_positions(store.load_config())
    return {'diff': configfile.diff(cur, new), 'secrets': {'admin_totp': bool(sec.admin_totp),
                                                           'chap': sorted(sec.chap)}}


class FileApply(FileIn, Reauth):
    sections: list[str]
    force: bool = False


@app.post('/api/config/file/apply')
@app.post('/api/config/apply')
def config_apply(body: FileApply, request: Request, user: auth.User = Depends(auth.need('admin'))):
    auth.require_reauth(body.totp, body.password, ip(request), user)
    new, nsec = configfile.parse(body.content, body.passphrase or None)
    cur = sync_positions(store.load_config())
    merged = configfile.merge(cur, new, body.sections)
    sec = store.load_secrets()
    if 'libraries' in body.sections:
        sec.chap.update(nsec.chap)
    if 'admin' in body.sections and nsec.admin_totp and new.admin.password_hash:
        sec.admin_totp = nsec.admin_totp
        auth.bump_generation()
    if 'access' in body.sections:
        sec.accounts_totp.update(nsec.accounts_totp)
        sec.oidc_secret = nsec.oidc_secret or sec.oidc_secret
        sec.ad_password = nsec.ad_password or sec.ad_password
    if 'alerts' in body.sections:
        sec.smtp_password = nsec.smtp_password or sec.smtp_password
        sec.smtp_oauth_refresh = nsec.smtp_oauth_refresh or sec.smtp_oauth_refresh
    store.save_secrets(sec)
    if 'syslog' in body.sections:
        agent.call('syslog_apply', syslog=merged.syslog.model_dump(mode='json'), timeout=90)
    if 'access' in body.sections:
        agent.call('ssh_keys_apply', access=merged.access.model_dump(mode='json'), timeout=30)
    result = {}
    if 'system' in body.sections or 'network' in body.sections:
        result['system'] = agent.call('system_apply', system=merged.system.model_dump(mode='json'),
                                      network=merged.network.model_dump(mode='json')
                                      if 'network' in body.sections else None)
    result.update(apply(merged, user, 'config.file.apply', {'sections': body.sections}, request, force=body.force))
    return result


@app.get('/api/config/file/schema')
@app.get('/api/config/schema')
def config_schema():
    return json_schema()


# ---------------------------------------------------------------- système

@app.get('/api/system')
def system(user: auth.User = Depends(auth.need('reader'))):
    cfg = store.load_config()
    return {'info': agent.call('system_info'), 'system': cfg.system.model_dump(mode='json'),
            'network': cfg.network.model_dump(mode='json'), 'iscsi': cfg.iscsi.model_dump(mode='json'),
            'version': __version__}


class SystemIn(BaseModel):
    system: dict
    network: dict | None = None
    iscsi: dict | None = None
    totp: str | None = Field(None, max_length=8)
    password: str | None = Field(None, max_length=256)


@app.put('/api/system')
def system_put(body: SystemIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    auth.require_reauth(body.totp, body.password, ip(request), user)
    cfg = store.load_config()
    try:
        new = Config.model_validate(dict(cfg.model_dump(mode='json'), system=body.system,
                                         network=body.network if body.network is not None else
                                         cfg.network.model_dump(mode='json'),
                                         iscsi=body.iscsi if body.iscsi is not None else
                                         cfg.iscsi.model_dump(mode='json')))
    except Exception as e:
        raise HTTPException(422, f'invalid settings: {e}') from None
    res = agent.call('system_apply', system=new.system.model_dump(mode='json'),
                     network=new.network.model_dump(mode='json') if body.network is not None else None)
    out = apply(new, user, 'system.modify', {'hostname': new.system.hostname}, request)
    out['system'] = res
    return out


class PowerIn(Reauth):
    action: str = Field(pattern=r'^(reboot|poweroff)$')


@app.post('/api/system/power')
def system_power(body: PowerIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    auth.require_reauth(body.totp, body.password, ip(request), user)
    store.audit(user, f'system.{body.action}', {}, ip(request))
    return {'action': agent.call('power', action=body.action)}


# ---------------------------------------------------------------- Accès & sécurité

def _access_public() -> dict:
    cfg, sec = store.load_config(), store.load_secrets()
    a = cfg.access
    last = auth.state().get('last_login', {})
    loc = [{'username': x['username'], 'role': x['role'], 'totp': x['totp'], 'primary': x['primary'],
            'last_login': last.get(x['username'])} for x in auth.accounts()]
    try:
        keys = agent.call('ssh_keys_list', timeout=30)
    except agent.AgentError:
        keys = []
    return {'oidc': dict(a.oidc.model_dump(mode='json'), secret_set=bool(sec.oidc_secret)),
            'ad': dict(a.ad.model_dump(mode='json'), password_set=bool(sec.ad_password)),
            'local': loc, 'tokens': auth.token_list(), 'ssh': {'keys': keys}, 'roles': list(auth.RANK)}


@app.get('/api/access')
def access_get(user: auth.User = Depends(auth.need('admin'))):
    return _access_public()


class OidcIn(BaseModel):
    enabled: bool = False
    issuer: str = Field('', max_length=500)
    client_id: str = Field('kassette', max_length=200)
    secret: str | None = Field(None, max_length=500)     # None : inchangé ; '' : effacé
    scopes: str = Field('openid profile email', max_length=300)
    groups_claim: str = Field('groups', max_length=100)
    username_claim: str = Field('preferred_username', max_length=100)
    groups: dict = Field(default_factory=dict)


def _save_access(user, request, what: str | None, **kw):
    """Enregistre une partie de la section access ; what=None : l'appelant écrit lui-même l'entrée d'audit."""
    cfg = store.load_config()
    try:
        acc = cfg.access.model_copy(update=kw)
        new = Config.model_validate(dict(cfg.model_dump(mode='json'), access=acc.model_dump(mode='json')))
    except Exception as e:
        raise HTTPException(422, f'invalid settings: {e}') from None
    store.save_config(new)
    if what:
        store.audit(user, f'access.{what}', {k: (v.model_dump(mode='json') if hasattr(v, 'model_dump') else v)
                                              for k, v in kw.items() if k != 'accounts'}, ip(request))
    return new


@app.put('/api/access/oidc')
def access_oidc(body: OidcIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    from ..model import Oidc
    try:
        o = Oidc.model_validate(body.model_dump(exclude={'secret'}))
    except Exception as e:
        raise HTTPException(422, f'invalid settings: {e}') from None
    if body.secret is not None:
        sec = store.load_secrets()
        sec.oidc_secret = body.secret or None
        store.save_secrets(sec)
    _save_access(user, request, 'oidc', oidc=o)
    return {'ok': True}


@app.post('/api/access/oidc/test')
def access_oidc_test(body: OidcIn | None = None, user: auth.User = Depends(auth.need('admin'))):
    from ..model import Oidc
    from . import sso
    o = Oidc.model_validate(body.model_dump(exclude={'secret'})) if body else store.load_config().access.oidc
    return sso.oidc_test(o)


class AdIn(BaseModel):
    enabled: bool = False
    servers: list[str] = Field(default_factory=list)
    base_dn: str = Field('', max_length=500)
    bind_dn: str = Field('', max_length=500)
    password: str | None = Field(None, max_length=500)
    user_attribute: str = Field('sAMAccountName', max_length=64)
    ca_pem: str = Field('', max_length=20000)
    groups: dict = Field(default_factory=dict)
    test_user: str | None = Field(None, max_length=256)
    test_password: str | None = Field(None, max_length=256)


def _ad_model(body: AdIn):
    from ..model import Ad
    try:
        return Ad.model_validate(body.model_dump(exclude={'password', 'test_user', 'test_password'}))
    except Exception as e:
        raise HTTPException(422, f'invalid settings: {e}') from None


@app.put('/api/access/ad')
def access_ad(body: AdIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    a = _ad_model(body)
    if body.password is not None:
        sec = store.load_secrets()
        sec.ad_password = body.password or None
        store.save_secrets(sec)
    _save_access(user, request, 'ad', ad=a)
    return {'ok': True}


@app.post('/api/access/ad/test')
def access_ad_test(body: AdIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    from . import sso
    a = _ad_model(body)
    pw = body.password if body.password else (store.load_secrets().ad_password or '')
    r = sso.ad_test(a, pw, body.test_user, body.test_password)
    store.audit(user, 'access.ad.test', {'user': body.test_user, 'ok': True}, ip(request))
    return r


@app.get('/api/access/local')
def access_local(user: auth.User = Depends(auth.need('admin'))):
    return _access_public()['local']


class LocalIn(BaseModel):
    username: str = Field(max_length=64)
    role: str = Field(pattern=r'^(reader|operator|admin)$')
    password: str = Field(max_length=256)
    password2: str | None = Field(None, max_length=256)


@app.post('/api/access/local')
def access_local_add(body: LocalIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    from ..model import Account
    check_new_account(body.username, body.password, body.password2)
    if auth.account(body.username):
        raise auth.kerr(409, 'acces.compte_existe')
    cfg = store.load_config()
    accs = cfg.access.accounts + [Account(username=body.username, role=body.role,
                                          password_hash=crypto.hash_password(body.password))]
    _save_access(user, request, None, accounts=accs)
    store.audit(user, 'account.create', {'username': body.username, 'role': body.role}, ip(request))
    return {'ok': True}


@app.post('/api/access/local/{username}/totp-reset')
def access_local_totp_reset(username: str, request: Request, user: auth.User = Depends(auth.need('admin'))):
    """Réinitialiser le TOTP : double authentification désactivée et secret effacé (l'utilisateur la réactive
    depuis Mon compte)."""
    if not auth.account(username):
        raise auth.kerr(404, 'acces.compte_inconnu')
    auth.account_update(username, totp=False, secret=None)
    auth.bump_user(username)
    store.audit(user, 'account.totp.reset', {'username': username}, ip(request))
    return {'ok': True}


@app.delete('/api/access/local/{username}')
def access_local_delete(username: str, request: Request, body: Reauth = Body(default=None),
                        user: auth.User = Depends(auth.need('admin'))):
    a = auth.account(username)
    if not a:
        raise auth.kerr(404, 'acces.compte_inconnu')
    if a['primary']:
        raise auth.kerr(409, 'acces.dernier_admin')
    b = body or Reauth()
    auth.require_reauth(b.totp, b.password, ip(request), user)
    cfg = store.load_config()
    _save_access(user, request, None, accounts=[x for x in cfg.access.accounts if x.username != username])
    sec = store.load_secrets()
    sec.accounts_totp.pop(username, None)
    store.save_secrets(sec)
    auth.bump_user(username)
    store.audit(user, 'account.delete', {'username': username}, ip(request))
    return {'ok': True}


class TokenIn(BaseModel):
    name: str = Field(pattern=r'^[A-Za-z0-9 ._-]{1,64}$')
    role: str = Field(pattern=r'^(reader|operator|admin)$')
    days: int | None = Field(90, ge=1, le=3650)


@app.get('/api/access/tokens')
def tokens_list(user: auth.User = Depends(auth.need('admin'))):
    return auth.token_list()


@app.post('/api/access/tokens')
def tokens_create(body: TokenIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    t, value = auth.token_create(body.name, body.role, body.days, user)
    store.audit(user, 'token.create', {'id': t['id'], 'name': t['name'], 'role': t['role']}, ip(request))
    return dict(t, value=value)


@app.delete('/api/access/tokens/{tid}')
def tokens_revoke(tid: str, request: Request, user: auth.User = Depends(auth.need('admin'))):
    if not re.fullmatch(r'^[0-9a-f]{12}$', tid) or not auth.token_revoke(tid):
        raise HTTPException(404, 'token not found')
    store.audit(user, 'token.revoke', {'id': tid}, ip(request))
    return {'ok': True}


class SshIn(BaseModel):
    keys: list[str] = Field(default_factory=list, max_length=32)


@app.put('/api/access/ssh')
def access_ssh(body: SshIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    keys = [k.strip() for k in body.keys if k.strip()]
    new = _save_access(user, request, 'ssh', ssh_keys=keys)
    agent.call('ssh_keys_apply', access=new.access.model_dump(mode='json'), timeout=30)
    return {'ok': True, 'keys': agent.call('ssh_keys_list', timeout=30)}


# ---------------------------------------------------------------- Réglages (propres à kassette : export iSCSI)

class SettingsIn(BaseModel):
    iscsi: dict


@app.get('/api/settings')
def settings_get(user: auth.User = Depends(auth.need('reader'))):
    return {'iscsi': store.load_config().iscsi.model_dump(mode='json')}


@app.put('/api/settings')
def settings_put(body: SettingsIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    cfg = store.load_config()
    try:
        new = Config.model_validate(dict(cfg.model_dump(mode='json'), iscsi=body.iscsi))
    except Exception as e:
        raise HTTPException(422, f'invalid settings: {e}') from None
    return apply(new, user, 'settings.iscsi', new.iscsi.model_dump(mode='json'), request)


# ---------------------------------------------------------------- Système : réseau, certificat

class NetworkIn(Reauth):
    network: dict


@app.put('/api/system/network')
def system_network(body: NetworkIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    auth.require_reauth(body.totp, body.password, ip(request), user)
    cfg = store.load_config()
    try:
        new = Config.model_validate(dict(cfg.model_dump(mode='json'), network=body.network))
    except Exception as e:
        raise HTTPException(422, f'invalid settings: {e}') from None
    res = agent.call('system_apply', system=new.system.model_dump(mode='json'),
                     network=new.network.model_dump(mode='json'))
    store.save_config(new)
    store.audit(user, 'system.network', new.network.model_dump(mode='json'), ip(request))
    refresh_console()
    return {'ok': True, 'system': res}


def tls_info() -> dict:
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        pem = open(os.environ.get('KASSETTE_TLS_CERT', os.path.join(store.DIR, 'tls', 'cert.pem')), 'rb').read()
        c = x509.load_pem_x509_certificate(pem)
        try:
            san = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        except x509.ExtensionNotFound:
            san = []
        return {'subject': c.subject.rfc4514_string(), 'issuer': c.issuer.rfc4514_string(),
                'not_before': int(c.not_valid_before_utc.timestamp()), 'not_after': int(c.not_valid_after_utc.timestamp()),
                'sha256': c.fingerprint(hashes.SHA256()).hex(':').upper(), 'san': san,
                'self_signed': c.subject == c.issuer}
    except (OSError, ValueError):
        return {}


@app.get('/api/system/tls')
def system_tls(user: auth.User = Depends(auth.need('reader'))):
    return tls_info()


class TlsIn(Reauth):
    cert: str = Field(max_length=100_000)
    key: str = Field(max_length=20_000)


@app.put('/api/system/tls')
def system_tls_put(body: TlsIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    auth.require_reauth(body.totp, body.password, ip(request), user)
    r = agent.call('tls_import', cert_pem=body.cert, key_pem=body.key, timeout=60)
    store.audit(user, 'system.tls.import', {}, ip(request))
    return r


@app.post('/api/system/tls/selfsigned')
def system_tls_selfsigned(body: Reauth, request: Request, user: auth.User = Depends(auth.need('admin'))):
    auth.require_reauth(body.totp, body.password, ip(request), user)
    r = agent.call('tls_selfsigned', timeout=60)
    store.audit(user, 'system.tls.selfsigned', {}, ip(request))
    return r


# ---------------------------------------------------------------- Mises à jour

@app.get('/api/updates')
def updates_get(user: auth.User = Depends(auth.need('reader'))):
    from . import updates
    st = store.read_json('updates-state.json', {}) or {}
    return {'current': __version__, 'source': store.load_config().updates.model_dump(mode='json'),
            'last': st.get('last'), 'uploaded': st.get('uploaded'), 'log': updates.install_log()}


@app.post('/api/updates/check')
def updates_check(request: Request, user: auth.User = Depends(auth.need('reader'))):
    from . import updates
    r = updates.check()
    store.audit(user, 'update.check', {'latest': r.get('latest'), 'available': r.get('available')}, ip(request))
    return r


class UpdSource(BaseModel):
    source: str = Field(pattern=r'^(github|gitlab|http|file)$')
    url: str = Field('', max_length=500)


@app.put('/api/updates/source')
def updates_source(body: UpdSource, request: Request, user: auth.User = Depends(auth.need('admin'))):
    cfg = store.load_config()
    try:
        new = Config.model_validate(dict(cfg.model_dump(mode='json'), updates=body.model_dump()))
    except Exception as e:
        raise HTTPException(422, f'invalid settings: {e}') from None
    store.save_config(new)
    store.audit(user, 'update.source', body.model_dump(), ip(request))
    return {'ok': True}


@app.post('/api/updates/upload')
async def updates_upload(request: Request, name: str, user: auth.User = Depends(auth.need('admin'))):
    from . import updates
    data = await request.body()
    r = updates.save_upload(name, data)
    store.audit(user, 'update.upload', {'name': r['name'], 'sha256': r['sha256']}, ip(request))
    return r


class UpdApply(Reauth):
    name: str | None = Field(None, max_length=80)     # paquet déposé ; absent : version disponible de la source


@app.post('/api/updates/apply')
def updates_apply(body: UpdApply, request: Request, user: auth.User = Depends(auth.need('admin'))):
    from . import updates
    auth.require_reauth(body.totp, body.password, ip(request), user)
    if body.name:
        name = body.name
    else:
        name = updates.download(updates.check())
    r = agent.call('update_install', name=name, timeout=60)
    store.audit(user, 'update.apply', {'name': name}, ip(request))
    return r


# ---------------------------------------------------------------- Alertes

@app.get('/api/alerts')
def alerts_get(user: auth.User = Depends(auth.need('admin'))):
    from . import alerts
    sec = store.load_secrets()
    return {'settings': store.load_config().alerts.model_dump(mode='json'), 'problems': alerts.problems(),
            'state': store.read_json('alerts-state.json', {}) or {}, 'presets': alerts.PRESETS,
            'password_set': bool(sec.smtp_password), 'oauth_set': bool(sec.smtp_oauth_refresh)}


@app.put('/api/alerts')
def alerts_put(request: Request, body: dict = Body(...), user: auth.User = Depends(auth.need('admin'))):
    cfg = store.load_config()
    try:
        new = Config.model_validate(dict(cfg.model_dump(mode='json'), alerts=body))
    except Exception as e:
        raise HTTPException(422, f'invalid settings: {e}') from None
    store.save_config(new)
    store.audit(user, 'alerts.modify', new.alerts.model_dump(mode='json'), ip(request))
    return {'ok': True}


class SecretIn(BaseModel):
    password: str | None = Field(None, max_length=500)


@app.put('/api/alerts/secret')
def alerts_secret(body: SecretIn, request: Request, user: auth.User = Depends(auth.need('admin'))):
    sec = store.load_secrets()
    sec.smtp_password = body.password or None
    store.save_secrets(sec)
    store.audit(user, 'alerts.secret', {'set': bool(body.password)}, ip(request))
    return {'ok': True}


class TestMail(BaseModel):
    to: list[str] = Field(default_factory=list, max_length=8)


@app.post('/api/alerts/test')
def alerts_test(body: TestMail, request: Request, user: auth.User = Depends(auth.need('admin'))):
    from . import alerts
    a = store.load_config().alerts
    to = body.to or a.recipients
    alerts.send(f'kassette {socket.gethostname()} : e-mail d\'essai / test e-mail',
                f'kassette {__version__} — {socket.gethostname()}\n\nE-mail d\'essai demandé par {user} / '
                f'test e-mail requested by {user}.\n', a, to)
    store.audit(user, 'alerts.test', {'to': to}, ip(request))
    return {'ok': True, 'to': to}


@app.post('/api/alerts/oauth/device')
def alerts_oauth_device(request: Request, user: auth.User = Depends(auth.need('admin'))):
    from . import alerts
    return alerts.oauth_device_start(store.load_config().alerts)


@app.post('/api/alerts/oauth/poll')
def alerts_oauth_poll(request: Request, user: auth.User = Depends(auth.need('admin'))):
    from . import alerts
    r = alerts.oauth_device_poll(store.load_config().alerts)
    if r['state'] == 'done':
        store.audit(user, 'alerts.oauth', {}, ip(request))
    return r


@app.delete('/api/alerts/oauth')
def alerts_oauth_forget(request: Request, user: auth.User = Depends(auth.need('admin'))):
    sec = store.load_secrets()
    sec.smtp_oauth_refresh = None
    store.save_secrets(sec)
    store.audit(user, 'alerts.oauth.forget', {}, ip(request))
    return {'ok': True}


# ---------------------------------------------------------------- Journaux

@app.get('/api/logs/syslog')
def logs_syslog(user: auth.User = Depends(auth.need('admin'))):
    return store.load_config().syslog.model_dump(mode='json')


@app.put('/api/logs/syslog')
def logs_syslog_put(request: Request, body: dict = Body(...), user: auth.User = Depends(auth.need('admin'))):
    cfg = store.load_config()
    try:
        new = Config.model_validate(dict(cfg.model_dump(mode='json'), syslog=body))
    except Exception as e:
        raise HTTPException(422, f'invalid settings: {e}') from None
    r = agent.call('syslog_apply', syslog=new.syslog.model_dump(mode='json'), timeout=90)
    store.save_config(new)
    store.audit(user, 'logs.syslog', new.syslog.model_dump(mode='json', exclude={'ca_pem'}), ip(request))
    return r


@app.post('/api/logs/syslog/test')
def logs_syslog_test(request: Request, user: auth.User = Depends(auth.need('admin'))):
    r = agent.call('syslog_test', actor=str(user), timeout=30)
    store.audit(user, 'logs.syslog.test', {}, ip(request))
    return r


@app.get('/api/logs/bundle')
def logs_bundle(request: Request, user: auth.User = Depends(auth.need('admin'))):
    """Paquet de logs pour le support : journal système, état, configuration sans secrets, journal d'audit."""
    import io
    import json as _json
    import tarfile
    host = socket.gethostname()
    stamp = time.strftime('%Y%m%d-%H%M%S')
    files = {'version.txt': f'kassette {__version__}\n',
             'config.json': _json.dumps(store.load_config().model_dump(mode='json'), indent=1),
             'audit.jsonl': ''.join(_json.dumps(e, ensure_ascii=False) + '\n' for e in reversed(store.audit_tail(5000)))}
    for name, op, kw in (('journal.json', 'journal', {'lines': 5000, 'hide_self': False}), ('system.json', 'system_info', {}),
                         ('status.json', 'status', {})):
        try:
            files[name] = _json.dumps(agent.call(op, timeout=120, **kw), indent=1, ensure_ascii=False)
        except agent.AgentError as e:
            files[name] = _json.dumps({'error': str(e)})
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as tar:
        for n, txt in files.items():
            data = txt.encode()
            ti = tarfile.TarInfo(f'kassette-{host}-{stamp}/{n}')
            ti.size, ti.mtime = len(data), int(time.time())
            tar.addfile(ti, io.BytesIO(data))
    store.audit(user, 'logs.bundle', {}, ip(request))
    return Response(buf.getvalue(), media_type='application/gzip',
                    headers={'Content-Disposition': f'attachment; filename="kassette-{host}-{stamp}.tar.gz"'})


@app.get('/api/audit/verify')
def audit_verify(user: auth.User = Depends(auth.need('reader'))):
    return {'chain_ok': store.audit_verify()}


LICENSE_PATHS = ['/usr/share/kassette/LICENSE', os.path.join(os.path.dirname(__file__), '..', '..', 'LICENSE')]
APPLIANCE_RELEASE = '/etc/kassette/appliance.json'


@app.get('/api/about')
def about():
    """À propos : accessible sans connexion (licence AGPL §13 : le code source est proposé à tout utilisateur)."""
    appliance = None
    try:
        import json
        with open(APPLIANCE_RELEASE) as f:
            appliance = json.load(f)
    except (OSError, ValueError):
        pass
    return {'name': 'kassette', 'version': __version__, 'appliance': appliance,
            'authors': 'Gregory Roche, Claude Code', 'license': 'AGPL-3.0-or-later', 'license_url': '/LICENSE',
            'source_url': f'/source/kassette-{__version__}.tar.gz',
            'repository_url': 'https://github.com/gregoryrochevirt/kassette',
            'engine': 'mhVTL (GPL-2.0), https://github.com/markh794/mhvtl — corresponding source: '
                      '/usr/share/kassette/sources/'}


@app.get('/LICENSE')
def license_text():
    for p in LICENSE_PATHS:
        if os.path.exists(p):
            return FileResponse(p, media_type='text/plain; charset=utf-8')
    raise HTTPException(404, 'license file not found')


@app.get('/source/kassette-{version}.tar.gz')
def source_archive(version: str):
    """Code source complet de la version en service (AGPL-3.0 §13) : paquet Python kassette, LICENSE et fichiers de
    l'appliance installés, archivés à la demande."""
    import io
    import tarfile
    if version != __version__:
        raise HTTPException(404, 'version not available')
    pkg = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    buf = io.BytesIO()
    root = f'kassette-{__version__}'
    with tarfile.open(fileobj=buf, mode='w:gz') as tar:
        def keep(ti):
            return None if '__pycache__' in ti.name or ti.name.endswith('.pyc') else ti
        tar.add(pkg, arcname=f'{root}/kassette', filter=keep)
        for extra in LICENSE_PATHS[:1] + ['/usr/share/kassette/kassette.nft', '/usr/share/kassette/kassette-config.schema.json',
                                          '/usr/sbin/kassette-ctl']:
            if os.path.exists(extra):
                tar.add(extra, arcname=f'{root}/{os.path.basename(extra)}')
        for unit in sorted(os.listdir('/lib/systemd/system')) if os.path.isdir('/lib/systemd/system') else []:
            if unit.startswith('kassette-'):
                tar.add(os.path.join('/lib/systemd/system', unit), arcname=f'{root}/systemd/{unit}')
    return Response(buf.getvalue(), media_type='application/gzip',
                    headers={'Content-Disposition': f'attachment; filename="{root}.tar.gz"'})


@app.get('/api/ports')
def ports_list(user: auth.User = Depends(auth.need('reader'))):
    """Flux réseau de l'appliance (source unique kassette/ports.py) et règles de pare-feu prêtes à copier."""
    from .. import ports
    nft = ''
    for p in ('/usr/share/kassette/kassette.nft',
              os.path.join(os.path.dirname(__file__), '..', '..', 'packaging', 'debian', 'kassette.nft')):
        if os.path.exists(p):
            nft = open(p, encoding='utf-8').read()
            break
    return {'flows': ports.FLOWS, 'notes': ports.NOTES, 'appliance_nft': nft,
            'zones_nft': ports.nftables_rules(), 'windows': ports.windows_rules()}


# ---------------------------------------------------------------- interface

app.mount('/static', StaticFiles(directory=STATIC), name='static')


@app.get('/')
def index():
    return FileResponse(os.path.join(STATIC, 'index.html'), headers={'Cache-Control': 'no-cache'})


@app.get('/favicon.svg')
def favicon():
    return FileResponse(os.path.join(STATIC, 'favicon.svg'))


@app.on_event('startup')
def _startup():
    if os.environ.get('KASSETTE_SCHEDULER', '1') == '1':
        from . import alerts
        alerts.scheduler()


def run():
    import uvicorn
    cert = os.environ.get('KASSETTE_TLS_CERT', '/var/lib/kassette/tls/cert.pem')
    key = os.environ.get('KASSETTE_TLS_KEY', '/var/lib/kassette/tls/key.pem')
    port = int(os.environ.get('KASSETTE_PORT', '443'))
    uvicorn.run(app, host=os.environ.get('KASSETTE_LISTEN', '0.0.0.0'), port=port, ssl_certfile=cert, ssl_keyfile=key,
                ssl_ciphers='ECDHE+AESGCM:ECDHE+CHACHA20', log_level='warning', proxy_headers=False,
                timeout_graceful_shutdown=5)
