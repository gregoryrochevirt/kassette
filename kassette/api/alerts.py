"""Alertes par e-mail : problèmes en cours de l'appliance, envoi SMTP (relais, Gmail avec mot de passe
d'application, Microsoft 365 / Outlook.com en OAuth 2.0 XOAUTH2 par « device authorization grant »), rapport
programmé. Une tâche de fond relève les problèmes chaque minute et envoie un e-mail à leur apparition et à leur
résolution."""
from __future__ import annotations

import base64
import json
import os
import smtplib
import socket
import ssl
import threading
import time
import urllib.parse
import urllib.request
from email.message import EmailMessage

from .. import __version__
from ..model import Alerts
from . import agent, auth, store

PRESETS = {'gmail': ('smtp.gmail.com', 587, 'starttls'), 'm365': ('smtp.office365.com', 587, 'starttls'),
           'outlook': ('smtp-mail.outlook.com', 587, 'starttls')}
SCOPE = 'https://outlook.office.com/SMTP.Send offline_access'
_device: dict = {}


# ------------------------------------------------------------------ problèmes en cours
def problems() -> list[dict]:
    """Problèmes relevés : démons des bibliothèques, export iSCSI, espace des cartouches, chaîne d'audit, certificat,
    mise à jour disponible. Textes FR/EN (l'e-mail porte les deux langues)."""
    out = []
    cfg = store.load_config()
    try:
        st = agent.call('status', libraries=[{'id': l.id, 'serial': l.serial} for l in cfg.libraries], timeout=60)
        units = st.get('units', {})
        for lib in cfg.libraries:
            names = [f'vtllibrary@{lib.id}.service'] + [f'vtltape@{lib.id + n}.service' for n in range(1, lib.drives + 1)]
            down = [u for u in names if units.get(u) != 'running']
            if down:
                out.append({'id': f'lib-{lib.id}', 'level': 'error',
                            'fr': f'Bibliothèque {lib.name} : {len(down)} démon(s) arrêté(s) ({", ".join(down)})',
                            'en': f'Library {lib.name}: {len(down)} daemon(s) stopped ({", ".join(down)})'})
        if cfg.libraries and units.get('mhvtl-fabrics.service') not in ('running', 'exited', None):
            out.append({'id': 'fabrics', 'level': 'error', 'fr': 'Export iSCSI (mhvtl-fabrics) arrêté',
                        'en': 'iSCSI export (mhvtl-fabrics) stopped'})
    except agent.AgentError as e:
        out.append({'id': 'agent', 'level': 'error', 'fr': f'Moteur kassette-agent injoignable : {e}',
                    'en': f'kassette-agent engine unreachable: {e}'})
    try:
        s = os.statvfs(os.path.join(store.DIR, 'cartridges'))
        free = s.f_bavail / s.f_blocks if s.f_blocks else 1
        if free < 0.10:
            out.append({'id': 'disk', 'level': 'warning',
                        'fr': f'Espace des cartouches : {free:.0%} libre', 'en': f'Cartridge storage: {free:.0%} free'})
    except OSError:
        pass
    from . import appbackup_svc
    pb = appbackup_svc.problem()
    if pb:
        out.append(pb)
    if not store.audit_verify():
        out.append({'id': 'audit', 'level': 'error', 'fr': "Chaîne du journal d'audit rompue",
                    'en': 'Audit log chain broken'})
    days = cert_days_left()
    if days is not None and days < 30:
        out.append({'id': 'cert', 'level': 'warning', 'fr': f'Certificat HTTPS : expire dans {days} j',
                    'en': f'HTTPS certificate: expires in {days} d'})
    up = (store.read_json('updates-state.json') or {}).get('last') or {}
    if up.get('available'):
        out.append({'id': 'update', 'level': 'info', 'fr': f'Mise à jour disponible : {up.get("latest")}',
                    'en': f'Update available: {up.get("latest")}'})
    return out


def cert_days_left() -> int | None:
    try:
        from cryptography import x509
        c = x509.load_pem_x509_certificate(open(os.path.join(store.DIR, 'tls', 'cert.pem'), 'rb').read())
        return int((c.not_valid_after_utc.timestamp() - time.time()) // 86400)
    except Exception:
        return None


# ------------------------------------------------------------------ envoi
def _post(url: str, data: dict) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(),
                                 headers={'Accept': 'application/json', 'User-Agent': 'kassette'})
    try:
        with urllib.request.urlopen(req, timeout=20, context=ssl.create_default_context()) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except ValueError:
            return e.code, {}
    except OSError as e:
        raise auth.kerr(502, 'alertes.envoi', raison=str(e)) from None


def _token_url(tenant: str, what: str) -> str:
    return f'https://login.microsoftonline.com/{tenant}/oauth2/v2.0/{what}'


def _access_token(a: Alerts) -> str:
    sec = store.load_secrets()
    if not sec.smtp_oauth_refresh:
        raise auth.kerr(409, 'alertes.oauth_absent')
    code, r = _post(_token_url(a.smtp.oauth_tenant, 'token'),
                    {'grant_type': 'refresh_token', 'client_id': a.smtp.oauth_client_id,
                     'refresh_token': sec.smtp_oauth_refresh, 'scope': SCOPE})
    if code != 200 or not r.get('access_token'):
        raise auth.kerr(502, 'alertes.envoi', raison=r.get('error_description') or r.get('error') or f'HTTP {code}')
    if r.get('refresh_token') and r['refresh_token'] != sec.smtp_oauth_refresh:
        sec.smtp_oauth_refresh = r['refresh_token']
        store.save_secrets(sec)
    return r['access_token']


def send(subject: str, body: str, a: Alerts | None = None, to: list[str] | None = None):
    a = a or store.load_config().alerts
    to = to or a.recipients
    if not a.smtp.host or not to:
        raise auth.kerr(409, 'alertes.incomplet')
    m = EmailMessage()
    m['Subject'] = subject
    m['From'] = a.smtp.sender or a.smtp.username or f'kassette@{socket.gethostname()}'
    m['To'] = ', '.join(to)
    m.set_content(body)
    ctx = ssl.create_default_context()
    try:
        if a.smtp.security == 'tls':
            s = smtplib.SMTP_SSL(a.smtp.host, a.smtp.port, timeout=30, context=ctx)
        else:
            s = smtplib.SMTP(a.smtp.host, a.smtp.port, timeout=30)
            if a.smtp.security == 'starttls':
                s.starttls(context=ctx)
        with s:
            if a.smtp.auth == 'password':
                s.login(a.smtp.username, store.load_secrets().smtp_password or '')
            elif a.smtp.auth == 'xoauth2':
                tok = _access_token(a)
                raw = base64.b64encode(f'user={a.smtp.username}\x01auth=Bearer {tok}\x01\x01'.encode()).decode()
                code, resp = s.docmd('AUTH', 'XOAUTH2 ' + raw)
                if code != 235:
                    raise smtplib.SMTPAuthenticationError(code, resp)
            s.send_message(m)
    except (smtplib.SMTPException, OSError) as e:
        raise auth.kerr(502, 'alertes.envoi', raison=str(e)) from None


def oauth_device_start(a: Alerts) -> dict:
    if a.smtp.auth != 'xoauth2' or not a.smtp.oauth_client_id:
        raise auth.kerr(409, 'alertes.oauth_absent')
    code, r = _post(_token_url(a.smtp.oauth_tenant, 'devicecode'), {'client_id': a.smtp.oauth_client_id, 'scope': SCOPE})
    if code != 200 or not r.get('device_code'):
        raise auth.kerr(502, 'alertes.envoi', raison=r.get('error_description') or f'HTTP {code}')
    _device.clear()
    _device.update(device_code=r['device_code'], expires=time.time() + int(r.get('expires_in') or 900),
                   interval=int(r.get('interval') or 5))
    return {'user_code': r['user_code'], 'verification_uri': r['verification_uri'],
            'expires_in': int(r.get('expires_in') or 900), 'interval': _device['interval']}


def oauth_device_poll(a: Alerts) -> dict:
    if not _device or time.time() > _device['expires']:
        _device.clear()
        raise auth.kerr(409, 'enrol.expire')
    code, r = _post(_token_url(a.smtp.oauth_tenant, 'token'),
                    {'grant_type': 'urn:ietf:params:oauth:grant-type:device_code', 'client_id': a.smtp.oauth_client_id,
                     'device_code': _device['device_code']})
    if code == 200 and r.get('refresh_token'):
        _device.clear()
        sec = store.load_secrets()
        sec.smtp_oauth_refresh = r['refresh_token']
        store.save_secrets(sec)
        return {'state': 'done'}
    if r.get('error') in ('authorization_pending', 'slow_down'):
        return {'state': 'pending', 'interval': _device['interval']}
    _device.clear()
    raise auth.kerr(502, 'alertes.envoi', raison=r.get('error_description') or r.get('error') or f'HTTP {code}')


# ------------------------------------------------------------------ tâche de fond
def _text(items: list[dict]) -> str:
    return '\n'.join(f'- [{p["level"]}] {p["fr"]} / {p["en"]}' for p in items) or '- (aucun / none)'


def tick(now: float | None = None):
    now = now or time.time()
    a = store.load_config().alerts
    st = store.read_json('alerts-state.json', {}) or {}
    cur = problems()
    ids = {p['id'] for p in cur}
    before = set(st.get('open', []))
    host = socket.gethostname()
    new = [p for p in cur if p['id'] not in before and p['level'] != 'info']
    solved = sorted(before - ids)
    if a.enabled and a.recipients:
        try:
            if new:
                send(f'kassette {host} : {len(new)} problème(s) / problem(s)',
                     f'kassette {__version__} — {host}\n\nNouveaux problèmes / new problems:\n{_text(new)}\n\n'
                     f'En cours / open:\n{_text(cur)}\n', a)
            if solved:
                send(f'kassette {host} : résolu / resolved ({", ".join(solved)})',
                     f'kassette {__version__} — {host}\n\nRésolus / resolved: {", ".join(solved)}\n\n'
                     f'En cours / open:\n{_text(cur)}\n', a)
            lt = time.localtime(now)
            day = time.strftime('%Y-%m-%d', lt)
            if a.report != 'off' and lt.tm_hour == a.report_hour and st.get('report_day') != day \
                    and (a.report == 'daily' or lt.tm_wday == 0):
                send(f'kassette {host} : rapport / report {day}',
                     f'kassette {__version__} — {host}\n\nProblèmes en cours / open problems:\n{_text(cur)}\n', a)
                st['report_day'] = day
            st.pop('error', None)
        except Exception as e:     # noté dans l'état (affiché sur la page Alertes), nouvel essai à la minute suivante
            st['error'] = str(getattr(e, 'detail', e))
            store.write_json('alerts-state.json', st)
            return
    st['open'] = sorted(ids)
    st['checked'] = int(now)
    store.write_json('alerts-state.json', st)


def scheduler():
    def loop():
        while True:
            try:
                tick()
            except Exception:
                pass
            time.sleep(60)
    threading.Thread(target=loop, name='kassette-alerts', daemon=True).start()
