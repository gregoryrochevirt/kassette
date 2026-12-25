"""Sessions, compte admin local avec TOTP, première installation (code affiché sur la console)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

from fastapi import HTTPException, Request, Response

from .. import crypto
from . import store

COOKIE = 'kassette_session'
TTL = 8 * 3600
_FAILS: dict[str, list[float]] = {}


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


def set_session(resp: Response, user: str):
    now = int(time.time())
    resp.set_cookie(COOKIE, sign({'u': user, 'iat': now, 'exp': now + TTL, 'gen': generation()}), max_age=TTL,
                    httponly=True, secure=True, samesite='strict', path='/')


def clear_session(resp: Response):
    resp.delete_cookie(COOKIE, path='/')


def generation() -> int:
    """Incrémentée à chaque changement de mot de passe / TOTP : invalide les sessions ouvertes."""
    return int((store.read_json('auth.json', {}) or {}).get('generation', 1))


def bump_generation():
    d = store.read_json('auth.json', {}) or {}
    d['generation'] = int(d.get('generation', 1)) + 1
    store.write_json('auth.json', d)


def throttle(ip: str):
    now = time.time()
    f = [t for t in _FAILS.get(ip, []) if now - t < 300]
    _FAILS[ip] = f
    if len(f) >= 8:
        raise HTTPException(429, 'too many failed attempts, retry in a few minutes')


def fail(ip: str):
    _FAILS.setdefault(ip, []).append(time.time())


def configured() -> bool:
    cfg = store.load_config()
    return bool(cfg.admin.password_hash) and bool(store.load_secrets().admin_totp)


def setup_mode() -> str:
    """« done », « password » (compte reçu par le fichier de configuration, TOTP à enrôler) ou « code »."""
    if configured():
        return 'done'
    return 'password' if store.load_config().admin.password_hash else 'code'


def setup_code() -> str | None:
    try:
        return open(os.path.join(store.DIR, 'setup-code')).read().strip() or None
    except FileNotFoundError:
        return None


def login(username: str, password: str, code: str, ip: str) -> str:
    throttle(ip)
    cfg = store.load_config()
    sec = store.load_secrets()
    ok = (username == cfg.admin.username and crypto.check_password(password, cfg.admin.password_hash)
          and crypto.totp_check(sec.admin_totp, code))
    if not ok:
        fail(ip)
        store.audit(username or '?', 'auth.login.failed', {}, ip)
        raise HTTPException(401, 'invalid username, password or code')
    store.audit(username, 'auth.login', {}, ip)
    return username


def current(request: Request) -> str:
    p = unsign(request.cookies.get(COOKIE))
    if not p or p.get('gen') != generation() or not configured():
        raise HTTPException(401, 'authentication required')
    return p['u']


def require_totp(code: str | None):
    if not crypto.totp_check(store.load_secrets().admin_totp, code or ''):
        raise HTTPException(403, 'a valid TOTP code is required for this action')
