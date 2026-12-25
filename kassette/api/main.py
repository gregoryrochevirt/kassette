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
from ..model import (BARCODE_RE, IQN_RE, NAME_RE, SUFFIX, Cartridge, Config, Initiator, Library, Secrets,
                     cartridge_range, json_schema)
from . import agent, auth, store

STATIC = os.path.join(os.path.dirname(__file__), 'static')
app = FastAPI(title='kassette', version=__version__, docs_url=None, redoc_url=None, openapi_url='/api/openapi.json')
_LIVE: dict[int, tuple[float, dict]] = {}


def _err(req: Request, detail, status: int, headers=None):
    return JSONResponse({'detail': messages.localize(detail, messages.lang_of(req.headers))}, status_code=status,
                        headers=headers)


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
    username: str = Field(pattern=r'^[a-z][a-z0-9._-]{0,31}$')
    password: str = Field(min_length=12, max_length=256)


class SetupFinish(BaseModel):
    totp: str = Field(pattern=r'^\d{6}$')


@app.get('/api/setup')
def setup_status(request: Request):
    fb = store.read_json('config-firstboot.json') or {}
    if fb.get('error'):
        fb['error'] = messages.localize(fb['error'], messages.lang_of(request.headers))
    return {'mode': auth.setup_mode(), 'hostname': socket.gethostname(), 'version': __version__,
            'username': store.load_config().admin.username,
            # compte rendu du fichier de configuration lu au premier démarrage (sans secret)
            'firstboot': {k: fb.get(k) for k in ('source', 'applied', 'error')} if fb.get('source') else None}


@app.post('/api/setup/start')
def setup_start(body: SetupStart, request: Request):
    auth.throttle(ip(request))
    mode = auth.setup_mode()
    cfg = store.load_config()
    if mode == 'done':
        raise HTTPException(409, 'already configured')
    if mode == 'code':
        expected = auth.setup_code()
        if not expected or not body.code or body.code.strip().upper() != expected.upper():
            auth.fail(ip(request))
            raise HTTPException(401, 'invalid setup code (shown on the appliance console)')
        pw_hash = crypto.hash_password(body.password)
    else:
        if body.username != cfg.admin.username or not crypto.check_password(body.password, cfg.admin.password_hash):
            auth.fail(ip(request))
            raise HTTPException(401, 'invalid username or password')
        pw_hash = cfg.admin.password_hash
    secret = crypto.totp_new()
    store.write_json('setup-pending.json', {'username': body.username, 'password_hash': pw_hash, 'totp': secret,
                                            'ts': int(time.time())})
    uri = crypto.otpauth_uri(secret, body.username, socket.gethostname())
    return {'secret': secret, 'uri': uri, 'qr': qr_svg(uri)}


@app.post('/api/setup/finish')
def setup_finish(body: SetupFinish, request: Request, response: Response):
    p = store.read_json('setup-pending.json')
    if not p or time.time() - p['ts'] > 900 or auth.setup_mode() == 'done':
        raise HTTPException(409, 'no setup in progress')
    if not crypto.totp_check(p['totp'], body.totp):
        auth.fail(ip(request))
        raise HTTPException(401, 'invalid TOTP code')
    cfg = store.load_config()
    cfg.admin.username = p['username']
    cfg.admin.password_hash = p['password_hash']
    store.save_config(cfg)
    sec = store.load_secrets()
    sec.admin_totp = p['totp']
    store.save_secrets(sec)
    store.remove('setup-pending.json')
    store.remove('setup-code')
    auth.bump_generation()
    auth.set_session(response, cfg.admin.username)
    store.audit(cfg.admin.username, 'auth.setup', {}, ip(request))
    return {'ok': True}


def qr_svg(data: str) -> str | None:
    try:
        import io

        import qrcode
        import qrcode.image.svg
        img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=8)
        b = io.BytesIO()
        img.save(b)
        return b.getvalue().decode()
    except Exception:
        return None


class Login(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)
    totp: str = Field(max_length=8)


@app.post('/api/login')
def login(body: Login, request: Request, response: Response):
    u = auth.login(body.username, body.password, body.totp, ip(request))
    auth.set_session(response, u)
    return {'user': u}


@app.post('/api/logout')
def logout(request: Request, response: Response):
    auth.clear_session(response)
    return {'ok': True}


@app.get('/api/me')
def me(user: str = Depends(auth.current)):
    return {'user': user, 'hostname': socket.gethostname(), 'version': __version__}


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
def status(request: Request, user: str = Depends(auth.current)):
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
def library_live(lib_id: int, request: Request, user: str = Depends(auth.current)):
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
def library_create(body: LibraryIn, request: Request, user: str = Depends(auth.current)):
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
def library_patch(lib_id: int, body: LibraryPatch, request: Request, user: str = Depends(auth.current)):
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


class Confirm(BaseModel):
    name: str
    totp: str = Field(pattern=r'^\d{6}$')
    force: bool = False
    purge: bool = True


@app.delete('/api/libraries/{lib_id}')
def library_delete(lib_id: int, body: Confirm, request: Request, user: str = Depends(auth.current)):
    cfg = store.load_config()
    lib = lib_or_404(cfg, lib_id)
    if body.name != lib.name:
        raise HTTPException(422, 'type the library name to confirm')
    auth.require_totp(body.totp)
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
def cartridges_add(lib_id: int, body: CartridgesIn, request: Request, user: str = Depends(auth.current)):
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
def cartridge_delete(lib_id: int, barcode: str, body: Confirm, request: Request, user: str = Depends(auth.current)):
    if not re.fullmatch(BARCODE_RE, barcode):
        raise HTTPException(422, 'invalid barcode')
    if body.name != barcode:
        raise HTTPException(422, 'type the barcode to confirm')
    auth.require_totp(body.totp)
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
def map_action(lib_id: int, body: MapIn, request: Request, user: str = Depends(auth.current)):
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


class Reveal(BaseModel):
    totp: str = Field(pattern=r'^\d{6}$')


@app.post('/api/libraries/{lib_id}/chap')
def chap_reveal(lib_id: int, body: Reveal, request: Request, user: str = Depends(auth.current)):
    auth.require_totp(body.totp)
    cfg = store.load_config()
    lib = lib_or_404(cfg, lib_id)
    sec = store.load_secrets()
    store.audit(user, 'chap.reveal', {'library': lib.name}, ip(request))
    return {'target': mhvtl.target_name(cfg, lib),
            'initiators': [{'iqn': i.iqn, 'chap_user': i.chap_user, 'secret': sec.chap.get(f'{lib.id}/{i.iqn}')}
                           for i in lib.initiators]}


# ---------------------------------------------------------------- journal et audit

@app.get('/api/journal')
def journal(lines: int = 300, since: str | None = None, hide_self: bool = True, user: str = Depends(auth.current)):
    return agent.call('journal', lines=lines, since=since, hide_self=hide_self)


@app.get('/api/audit')
def audit(user: str = Depends(auth.current)):
    return {'entries': store.audit_tail(300), 'chain_ok': store.audit_verify()}


# ---------------------------------------------------------------- fichier de configuration

class ExportIn(BaseModel):
    passphrase: str | None = Field(None, min_length=12, max_length=256)
    format: str = Field('yaml', pattern=r'^(yaml|json)$')
    comment: str = Field('', max_length=500)


@app.post('/api/config/file/export')
def config_export(body: ExportIn, request: Request, user: str = Depends(auth.current)):
    cfg = sync_positions(store.load_config())
    txt = configfile.export(cfg, store.load_secrets(), body.passphrase, socket.gethostname(), body.format, body.comment)
    store.audit(user, 'config.file.export', {'secrets': bool(body.passphrase), 'format': body.format}, ip(request))
    return PlainTextResponse(txt, media_type='application/yaml' if body.format == 'yaml' else 'application/json')


class FileIn(BaseModel):
    content: str = Field(max_length=4 << 20)
    passphrase: str | None = Field(None, max_length=256)


@app.post('/api/config/file/preview')
def config_preview(body: FileIn, user: str = Depends(auth.current)):
    new, sec = configfile.parse(body.content, body.passphrase or None)
    cur = sync_positions(store.load_config())
    return {'diff': configfile.diff(cur, new), 'secrets': {'admin_totp': bool(sec.admin_totp),
                                                           'chap': sorted(sec.chap)}}


class FileApply(FileIn):
    sections: list[str]
    totp: str = Field(pattern=r'^\d{6}$')
    force: bool = False


@app.post('/api/config/file/apply')
def config_apply(body: FileApply, request: Request, user: str = Depends(auth.current)):
    auth.require_totp(body.totp)
    new, nsec = configfile.parse(body.content, body.passphrase or None)
    cur = sync_positions(store.load_config())
    merged = configfile.merge(cur, new, body.sections)
    sec = store.load_secrets()
    if 'libraries' in body.sections:
        sec.chap.update(nsec.chap)
    if 'admin' in body.sections and nsec.admin_totp and new.admin.password_hash:
        sec.admin_totp = nsec.admin_totp
        auth.bump_generation()
    store.save_secrets(sec)
    result = {}
    if 'system' in body.sections or 'network' in body.sections:
        result['system'] = agent.call('system_apply', system=merged.system.model_dump(mode='json'),
                                      network=merged.network.model_dump(mode='json')
                                      if 'network' in body.sections else None)
    result.update(apply(merged, user, 'config.file.apply', {'sections': body.sections}, request, force=body.force))
    return result


@app.get('/api/config/file/schema')
def config_schema():
    return json_schema()


# ---------------------------------------------------------------- système

@app.get('/api/system')
def system(user: str = Depends(auth.current)):
    cfg = store.load_config()
    return {'info': agent.call('system_info'), 'system': cfg.system.model_dump(mode='json'),
            'network': cfg.network.model_dump(mode='json'), 'iscsi': cfg.iscsi.model_dump(mode='json'),
            'version': __version__}


class SystemIn(BaseModel):
    system: dict
    network: dict | None = None
    iscsi: dict | None = None
    totp: str = Field(pattern=r'^\d{6}$')


@app.put('/api/system')
def system_put(body: SystemIn, request: Request, user: str = Depends(auth.current)):
    auth.require_totp(body.totp)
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


class PowerIn(BaseModel):
    action: str = Field(pattern=r'^(reboot|poweroff)$')
    totp: str = Field(pattern=r'^\d{6}$')


@app.post('/api/system/power')
def system_power(body: PowerIn, request: Request, user: str = Depends(auth.current)):
    auth.require_totp(body.totp)
    store.audit(user, f'system.{body.action}', {}, ip(request))
    return {'action': agent.call('power', action=body.action)}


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
def ports_list():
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


def run():
    import uvicorn
    cert = os.environ.get('KASSETTE_TLS_CERT', '/var/lib/kassette/tls/cert.pem')
    key = os.environ.get('KASSETTE_TLS_KEY', '/var/lib/kassette/tls/key.pem')
    port = int(os.environ.get('KASSETTE_PORT', '443'))
    uvicorn.run(app, host=os.environ.get('KASSETTE_LISTEN', '0.0.0.0'), port=port, ssl_certfile=cert, ssl_keyfile=key,
                ssl_ciphers='ECDHE+AESGCM:ECDHE+CHACHA20', log_level='warning', proxy_headers=False,
                timeout_graceful_shutdown=5)
