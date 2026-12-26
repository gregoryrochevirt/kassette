"""Accès à kassette : sessions, rôles, comptes locaux (double authentification TOTP facultative), Keycloak (OIDC),
Active Directory (LDAPS), jetons d'API, première installation (code d'enrôlement affiché sur la console).

Rôles communs des appliances : reader (Lecture), operator (Opérateur), admin (Administrateur) ; chaque niveau inclut
le précédent. Le compte principal (Config.admin, créé à l'enrôlement, réinitialisé par « kassette-ctl reset-admin »)
est toujours administrateur ; les comptes locaux supplémentaires sont dans Config.access.accounts.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets as _secrets
import time

from fastapi import HTTPException, Request, Response

from .. import crypto
from ..model import ROLES
from . import store

COOKIE = 'kassette_session'
TTL = 8 * 3600
REAUTH_OIDC = 15 * 60          # session Keycloak : confirmation acceptée dans les 15 min qui suivent la connexion
_FAILS: dict[str, list[float]] = {}
RANK = {r: i for i, r in enumerate(ROLES, 1)}


class User(str):
    """Identité de la requête (une chaîne : l'identifiant, utilisé tel quel comme acteur du journal d'audit)."""
    role: str = 'admin'
    method: str = 'local'      # local, oidc, ad, token
    iat: int = 0

    def __new__(cls, name: str, role: str = 'admin', method: str = 'local', iat: int = 0):
        u = super().__new__(cls, name)
        u.role, u.method, u.iat = role, method, iat
        return u


def _key() -> bytes:
    p = os.path.join(store.DIR, 'session.key')
    try:
        return open(p, 'rb').read()
    except FileNotFoundError:
        k = os.urandom(32)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as f:
            f.write(k)
        return k


def sign(payload: dict) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(',', ':')).encode()).decode().rstrip('=')
    mac = hmac.new(_key(), raw.encode(), hashlib.sha256).hexdigest()
    return f'{raw}.{mac}'


def unsign(tok: str | None) -> dict | None:
    if not tok or '.' not in tok:
        return None
    raw, mac = tok.rsplit('.', 1)
    if not hmac.compare_digest(hmac.new(_key(), raw.encode(), hashlib.sha256).hexdigest(), mac):
        return None
    try:
        p = json.loads(base64.urlsafe_b64decode(raw + '=' * (-len(raw) % 4)))
    except ValueError:
        return None
    if p.get('exp', 0) < time.time():
        return None
    return p


def set_session(resp: Response, user: str, role: str | None = None, method: str | None = None):
    now = int(time.time())
    role = role or getattr(user, 'role', 'admin')
    method = method or getattr(user, 'method', 'local')
    resp.set_cookie(COOKIE, sign({'u': str(user), 'r': role, 'm': method, 'iat': now, 'exp': now + TTL,
                                  'gen': generation(), 'ug': user_generation(str(user))}),
                    max_age=TTL, httponly=True, secure=True, samesite='strict', path='/')
    if method in ('local', 'oidc', 'ad'):
        last = state().get('last_login', {})
        last[str(user)] = now
        set_state(last_login=last)


def clear_session(resp: Response):
    resp.delete_cookie(COOKIE, path='/')


def generation() -> int:
    """Incrémentée par reset-admin et l'enrôlement : invalide toutes les sessions ouvertes."""
    return int(state().get('generation', 1))


def bump_generation():
    set_state(generation=generation() + 1)


def user_generation(user: str) -> int:
    """Incrémentée à chaque changement de mot de passe / TOTP d'un compte : invalide ses sessions."""
    return int(state().get('ugen', {}).get(user, 0))


def bump_user(user: str):
    g = state().get('ugen', {})
    g[user] = int(g.get(user, 0)) + 1
    set_state(ugen=g)


MAX_FAILS = 5      # échecs admis par adresse en 5 minutes (règle commune des appliances)


def kerr(status: int, key: str, **params) -> HTTPException:
    """Erreur portant un message commun (kassette/messages.py, MSG) : l'interface le traduit par sa clé."""
    return HTTPException(status, {'key': key, 'params': params})


def throttle(ip: str):
    now = time.time()
    f = [t for t in _FAILS.get(ip, []) if now - t < 300]
    _FAILS[ip] = f
    if len(f) >= MAX_FAILS:
        raise kerr(429, 'auth.trop_essais')


def fail(ip: str):
    _FAILS.setdefault(ip, []).append(time.time())


def state() -> dict:
    return store.read_json('auth.json', {}) or {}


def set_state(**kw):
    with store.LOCK:
        d = state()
        for k, v in kw.items():
            if v is None:
                d.pop(k, None)
            else:
                d[k] = v
        store.write_json('auth.json', d)


def configured() -> bool:
    """Compte principal utilisable : mot de passe, et secret TOTP si la double authentification est exigée."""
    cfg = store.load_config()
    if not cfg.admin.password_hash:
        return False
    return not cfg.admin.totp or bool(store.load_secrets().admin_totp)


def setup_mode() -> str:
    """« done » ; « password » : compte reçu (propriétés OVF ou fichier de configuration) avec double
    authentification à activer à la première connexion ; « code » : aucun compte, code d'enrôlement de la console."""
    if configured():
        return 'done'
    return 'password' if store.load_config().admin.password_hash else 'code'


def setup_code() -> str | None:
    try:
        return open(os.path.join(store.DIR, 'setup-code')).read().strip() or None
    except FileNotFoundError:
        return None


# ------------------------------------------------------------------ comptes locaux
def accounts() -> list[dict]:
    """Comptes locaux : le compte principal (administrateur) puis les comptes supplémentaires."""
    cfg, sec = store.load_config(), store.load_secrets()
    out = [{'username': cfg.admin.username, 'role': 'admin', 'password_hash': cfg.admin.password_hash,
            'totp': cfg.admin.totp, 'secret': sec.admin_totp, 'primary': True}] if cfg.admin.password_hash else []
    for a in cfg.access.accounts:
        out.append({'username': a.username, 'role': a.role, 'password_hash': a.password_hash, 'totp': a.totp,
                    'secret': sec.accounts_totp.get(a.username), 'primary': False})
    return out


def account(username: str) -> dict | None:
    for a in accounts():
        if a['username'] == username:
            return a
    return None


def account_update(username: str, password_hash: str | None = None, totp: bool | None = None,
                   secret: str | None | bool = False):
    """Modifie un compte local (principal ou supplémentaire). secret=False : inchangé ; None : effacé."""
    with store.LOCK:
        cfg, sec = store.load_config(), store.load_secrets()
        if username == cfg.admin.username and cfg.admin.password_hash:
            if password_hash:
                cfg.admin.password_hash = password_hash
            if totp is not None:
                cfg.admin.totp = totp
            if secret is not False:
                sec.admin_totp = secret
        else:
            a = next((x for x in cfg.access.accounts if x.username == username), None)
            if a is None:
                raise kerr(404, 'acces.compte_inconnu')
            if password_hash:
                a.password_hash = password_hash
            if totp is not None:
                a.totp = totp
            if secret is not False:
                if secret:
                    sec.accounts_totp[username] = secret
                else:
                    sec.accounts_totp.pop(username, None)
        store.save_config(cfg)
        store.save_secrets(sec)


def check_credentials(username: str, password: str, ip: str) -> dict:
    a = account(username)
    if not a or not crypto.check_password(password, a['password_hash']):
        fail(ip)
        store.audit(username or '?', 'auth.refus', {'method': 'local'}, ip)
        raise kerr(401, 'auth.refus')
    return a


def login(username: str, password: str, code: str, ip: str) -> User:
    """Compte local (mot de passe, et code TOTP si le compte l'exige), sinon Active Directory si activé.
    Un refus ne dit pas quel élément est faux."""
    throttle(ip)
    a = account(username)
    if a is None and store.load_config().access.ad.enabled:
        from . import sso
        try:
            role = sso.ad_login(username, password)
        except HTTPException:
            fail(ip)
            store.audit(username or '?', 'auth.refus', {'method': 'ad'}, ip)
            raise
        store.audit(username, 'auth.login', {'method': 'ad', 'role': role}, ip)
        return User(username, role, 'ad')
    a = check_credentials(username, password, ip)
    if a['totp']:
        if not (code or '').strip():
            raise kerr(401, 'auth.totp_requis')
        if not crypto.totp_check(a['secret'], code.strip()):
            fail(ip)
            store.audit(username, 'auth.refus', {'method': 'local', 'totp': True}, ip)
            raise kerr(401, 'auth.refus')
    store.audit(username, 'auth.login', {'method': 'local'}, ip)
    return User(username, a['role'], 'local')


# ------------------------------------------------------------------ jetons d'API
def _tokens() -> list[dict]:
    return store.read_json('tokens.json', []) or []


def token_create(name: str, role: str, days: int | None, actor: str) -> tuple[dict, str]:
    value = 'kst_' + _secrets.token_urlsafe(32)
    now = int(time.time())
    t = {'id': _secrets.token_hex(6), 'name': name, 'role': role, 'created': now, 'created_by': str(actor),
         'expires': now + days * 86400 if days else None, 'last_used': None,
         'hash': hashlib.sha256(value.encode()).hexdigest()}
    with store.LOCK:
        store.write_json('tokens.json', _tokens() + [t])
    return {k: v for k, v in t.items() if k != 'hash'}, value


def token_list() -> list[dict]:
    return [{k: v for k, v in t.items() if k != 'hash'} for t in _tokens()]


def token_revoke(tid: str) -> bool:
    with store.LOCK:
        ts = _tokens()
        rest = [t for t in ts if t['id'] != tid]
        store.write_json('tokens.json', rest)
    return len(rest) != len(ts)


def _token_user(value: str) -> User | None:
    h = hashlib.sha256(value.encode()).hexdigest()
    with store.LOCK:
        ts = _tokens()
        for t in ts:
            if hmac.compare_digest(t['hash'], h):
                if t['expires'] and t['expires'] < time.time():
                    return None
                now = int(time.time())
                if not t['last_used'] or now - t['last_used'] > 60:
                    t['last_used'] = now
                    store.write_json('tokens.json', ts)
                return User('token:' + t['name'], t['role'], 'token')
    return None


# ------------------------------------------------------------------ identité de la requête
def current(request: Request) -> User:
    authz = request.headers.get('authorization', '')
    if authz.lower().startswith('bearer '):
        u = _token_user(authz[7:].strip())
        if u is None:
            raise kerr(401, 'auth.session')
        return u
    p = unsign(request.cookies.get(COOKIE))
    if not p or p.get('gen') != generation() or not configured():
        raise kerr(401, 'auth.session')
    name, method = p['u'], p.get('m', 'local')
    if method == 'local':
        a = account(name)
        if not a or p.get('ug', 0) != user_generation(name):
            raise kerr(401, 'auth.session')
        return User(name, a['role'], 'local', p.get('iat', 0))
    if method in ('oidc', 'ad') and p.get('r') in RANK:
        cfg = store.load_config().access
        if (method == 'oidc' and not cfg.oidc.enabled) or (method == 'ad' and not cfg.ad.enabled):
            raise kerr(401, 'auth.session')
        return User(name, p['r'], method, p.get('iat', 0))
    raise kerr(401, 'auth.session')


def need(role: str):
    """Dépendance FastAPI : session (ou jeton) avec au moins ce rôle."""
    def dep(request: Request) -> User:
        u = current(request)
        if RANK.get(u.role, 0) < RANK[role]:
            raise kerr(403, 'acces.role', role=role)
        return u
    dep.__name__ = f'need_{role}'
    return dep


def require_reauth(code: str | None, password: str | None = None, ip: str | None = None, user: User | None = None):
    """Confirmation d'une action sensible : code TOTP si le compte local a la double authentification, sinon mot de
    passe du compte ; Active Directory : mot de passe AD ; Keycloak : connexion de moins de 15 min ; jeton : accepté."""
    if ip:
        throttle(ip)
    method = getattr(user, 'method', 'local')
    if method == 'token':
        return
    if method == 'oidc':
        if time.time() - getattr(user, 'iat', 0) > REAUTH_OIDC:
            raise kerr(401, 'auth.reauth')
        return
    if method == 'ad':
        from . import sso
        try:
            sso.ad_login(str(user), password or '')
        except HTTPException:
            if ip:
                fail(ip)
            raise kerr(403, 'compte.mdp_actuel') from None
        return
    a = account(str(user)) if user is not None else account(store.load_config().admin.username)
    if a is None:
        raise kerr(401, 'auth.session')
    if a['totp']:
        if not crypto.totp_check(a['secret'], (code or '').strip()):
            if ip:
                fail(ip)
            raise kerr(403, 'auth.totp_faux' if code else 'auth.totp_requis')
    elif not crypto.check_password(password or '', a['password_hash']):
        if ip:
            fail(ip)
        raise kerr(403, 'compte.mdp_actuel')
