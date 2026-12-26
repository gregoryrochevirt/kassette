"""Accès centralisé : Keycloak (OIDC, flux « authorization code » + PKCE, id_token vérifié par signature JWKS,
émetteur, audience, nonce) et Active Directory (LDAPS : compte de liaison pour trouver l'utilisateur, liaison avec son
mot de passe, groupes imbriqués résolus par LDAP_MATCHING_RULE_IN_CHAIN). Le rôle vient des groupes (Groupes → rôles).
Secrets (secret du client, mot de passe de liaison) : Secrets, jamais renvoyés par l'API."""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import ssl
import time
import urllib.parse
import urllib.request

from ..model import Ad, GroupRoles, Oidc
from . import auth, store

OIDC_COOKIE = 'kassette_oidc'
_DISCO: dict[str, tuple[float, dict]] = {}


def role_of(groups: list[str], gr: GroupRoles) -> str | None:
    """Rôle le plus haut accordé par les groupes (comparaison sans casse, nom simple ou DN complet)."""
    def norm(g: str) -> set[str]:
        g = g.strip().lower()
        out = {g, g.lstrip('/')}
        if g.startswith('cn='):
            out.add(g.split(',', 1)[0][3:])
        return out
    have = set().union(*[norm(g) for g in groups]) if groups else set()
    for role in ('admin', 'operator', 'reader'):
        if any(norm(g) & have for g in getattr(gr, role)):
            return role
    return None


# ------------------------------------------------------------------ Keycloak (OIDC)
def _get_json(url: str, data: dict | None = None, timeout: int = 15) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data else None,
                                 headers={'Accept': 'application/json', 'User-Agent': 'kassette'})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            d = json.load(e)
            msg = d.get('error_description') or d.get('error') or str(e)
        except Exception:
            msg = str(e)
        raise auth.kerr(502, 'acces.oidc_erreur', raison=msg) from None
    except (OSError, ValueError) as e:
        raise auth.kerr(502, 'acces.oidc_erreur', raison=str(e)) from None


def discovery(o: Oidc) -> dict:
    if not o.issuer:
        raise auth.kerr(409, 'acces.oidc_incomplet')
    c = _DISCO.get(o.issuer)
    if c and time.time() - c[0] < 600:
        return c[1]
    d = _get_json(o.issuer.rstrip('/') + '/.well-known/openid-configuration')
    if d.get('issuer') != o.issuer.rstrip('/') and d.get('issuer') != o.issuer:
        raise auth.kerr(502, 'acces.oidc_erreur', raison='issuer mismatch: ' + str(d.get('issuer')))
    _DISCO[o.issuer] = (time.time(), d)
    return d


def oidc_test(o: Oidc) -> dict:
    _DISCO.pop(o.issuer, None)
    d = discovery(o)
    return {'issuer': d['issuer'], 'authorization_endpoint': d.get('authorization_endpoint'),
            'token_endpoint': d.get('token_endpoint'), 'jwks_uri': d.get('jwks_uri')}


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip('=')


def oidc_start(base: str) -> tuple[str, str]:
    """URL d'autorisation et cookie signé (state, nonce, vérificateur PKCE ; 10 min)."""
    o = store.load_config().access.oidc
    if not o.enabled:
        raise auth.kerr(409, 'acces.oidc_inactif')
    d = discovery(o)
    st, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    q = {'response_type': 'code', 'client_id': o.client_id, 'redirect_uri': base + '/auth/callback',
         'scope': o.scopes, 'state': st, 'nonce': nonce,
         'code_challenge': _b64(hashlib.sha256(verifier.encode()).digest()), 'code_challenge_method': 'S256'}
    cookie = auth.sign({'s': st, 'n': nonce, 'v': verifier, 'exp': int(time.time()) + 600})
    return d['authorization_endpoint'] + '?' + urllib.parse.urlencode(q), cookie


def oidc_finish(base: str, code: str, state: str, cookie: str | None) -> auth.User:
    import jwt
    c = auth.unsign(cookie)
    if not c or not secrets.compare_digest(c.get('s', ''), state or ''):
        raise auth.kerr(400, 'acces.oidc_erreur', raison='state')
    cfg = store.load_config().access.oidc
    if not cfg.enabled:
        raise auth.kerr(409, 'acces.oidc_inactif')
    d = discovery(cfg)
    tok = _get_json(d['token_endpoint'], {'grant_type': 'authorization_code', 'code': code,
                                          'redirect_uri': base + '/auth/callback', 'client_id': cfg.client_id,
                                          'client_secret': store.load_secrets().oidc_secret or '',
                                          'code_verifier': c['v']})
    idt = tok.get('id_token')
    if not idt:
        raise auth.kerr(502, 'acces.oidc_erreur', raison='no id_token')
    try:
        key = jwt.PyJWKClient(d['jwks_uri'], timeout=15).get_signing_key_from_jwt(idt)
        claims = jwt.decode(idt, key.key, algorithms=['RS256', 'RS384', 'RS512', 'ES256', 'ES384', 'PS256'],
                            audience=cfg.client_id, issuer=d['issuer'], leeway=60)
    except jwt.PyJWTError as e:
        raise auth.kerr(502, 'acces.oidc_erreur', raison=str(e)) from None
    if claims.get('nonce') != c['n']:
        raise auth.kerr(502, 'acces.oidc_erreur', raison='nonce')
    groups = claims.get(cfg.groups_claim) or []
    if isinstance(groups, str):
        groups = [groups]
    name = str(claims.get(cfg.username_claim) or claims.get('sub'))
    role = role_of([str(g) for g in groups], cfg.groups)
    if not role:
        raise auth.kerr(403, 'acces.aucun_groupe', utilisateur=name)
    return auth.User(name, role, 'oidc', int(time.time()))


# ------------------------------------------------------------------ Active Directory (LDAPS)
def _pool(a: Ad):
    from ldap3 import FIRST, Server, ServerPool, Tls
    if not a.servers or not a.base_dn:
        raise auth.kerr(409, 'acces.ad_incomplet')
    tls = Tls(validate=ssl.CERT_REQUIRED, version=ssl.PROTOCOL_TLS_CLIENT, ca_certs_data=a.ca_pem or None)
    srv = []
    for u in a.servers:
        hp = u[len('ldaps://'):]
        host, _, port = hp.partition(':')
        srv.append(Server(host, port=int(port or 636), use_ssl=True, tls=tls, connect_timeout=8))
    return ServerPool(srv, FIRST, active=1, exhaust=30)


def _bind(pool, who: str, password: str):
    from ldap3 import Connection
    from ldap3.core.exceptions import LDAPBindError, LDAPException
    try:
        return Connection(pool, user=who, password=password, auto_bind=True, receive_timeout=15, read_only=True)
    except LDAPBindError:
        return None
    except LDAPException as e:
        raise auth.kerr(502, 'acces.ad_erreur', raison=str(e)) from None


def ad_authenticate(a: Ad, bind_password: str, username: str, password: str) -> tuple[str, list[str]]:
    """(DN, groupes) de l'utilisateur ; refus = auth.refus."""
    from ldap3 import SUBTREE
    from ldap3.utils.conv import escape_filter_chars
    if not username or not password:
        raise auth.kerr(401, 'auth.refus')
    pool = _pool(a)
    c = _bind(pool, a.bind_dn, bind_password)
    if c is None:
        raise auth.kerr(502, 'acces.ad_erreur', raison='bind account refused')
    f = f'(&(objectClass=user)({a.user_attribute}={escape_filter_chars(username)}))'
    c.search(a.base_dn, f, SUBTREE, attributes=['distinguishedName'], size_limit=2)
    if len(c.entries) != 1:
        c.unbind()
        raise auth.kerr(401, 'auth.refus')
    dn = c.entries[0].entry_dn
    # groupes, imbrication comprise (règle LDAP_MATCHING_RULE_IN_CHAIN)
    c.search(a.base_dn, f'(member:1.2.840.113556.1.4.1941:={escape_filter_chars(dn)})', SUBTREE,
             attributes=['cn'], size_limit=500)
    groups = [str(e.entry_dn) for e in c.entries] + [str(e.cn) for e in c.entries if 'cn' in e]
    c.unbind()
    u = _bind(pool, dn, password)
    if u is None:
        raise auth.kerr(401, 'auth.refus')
    u.unbind()
    return dn, groups


def ad_login(username: str, password: str) -> str:
    a = store.load_config().access.ad
    if not a.enabled:
        raise auth.kerr(401, 'auth.refus')
    _, groups = ad_authenticate(a, store.load_secrets().ad_password or '', username, password)
    role = role_of(groups, a.groups)
    if not role:
        raise auth.kerr(403, 'acces.aucun_groupe', utilisateur=username)
    return role


def ad_test(a: Ad, bind_password: str, username: str | None, password: str | None) -> dict:
    pool = _pool(a)
    c = _bind(pool, a.bind_dn, bind_password)
    if c is None:
        raise auth.kerr(502, 'acces.ad_erreur', raison='bind account refused')
    server = str(c.server.host)
    c.unbind()
    out = {'bind': True, 'server': server}
    if username:
        dn, groups = ad_authenticate(a, bind_password, username, password or '')
        out.update(user=dn, groups=groups[:50], role=role_of(groups, a.groups))
    return out
