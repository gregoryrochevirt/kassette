"""État de l'API : configuration désirée, compte admin, secrets, journal d'audit (fichiers sous /var/lib/kassette).

- config.json : document kassette-config sans secrets (0640) ;
- secrets.json : TOTP de l'admin et secrets CHAP (0600, utilisateur kassette) ;
- audit.jsonl : journal d'audit en ajout seul, chaîné par SHA-256 (chaque ligne porte l'empreinte de la précédente).
"""
from __future__ import annotations

import hashlib
import json
import socket
import re
import os
import threading
import time

from ..model import Config, Secrets

DIR = os.environ.get('KASSETTE_STATE', '/var/lib/kassette')
LOCK = threading.RLock()


def _path(name: str) -> str:
    return os.path.join(DIR, name)


def _atomic(path: str, data: str, mode: int):
    tmp = path + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def load_config() -> Config:
    with LOCK:
        try:
            return Config.model_validate_json(open(_path('config.json'), encoding='utf-8').read())
        except FileNotFoundError:
            # pas encore de configuration : partir du nom d'hôte réel de la machine
            cfg = Config()
            host = socket.gethostname().split('.')[0].lower()
            if re.fullmatch(r'[a-z][a-z0-9-]{0,62}', host):
                cfg.system.hostname = host
            return cfg


def save_config(cfg: Config):
    with LOCK:
        d = cfg.model_dump(mode='json', exclude_none=True)
        d.pop('secrets', None)
        _atomic(_path('config.json'), json.dumps(d, indent=1, ensure_ascii=False), 0o640)


def load_secrets() -> Secrets:
    with LOCK:
        try:
            return Secrets.model_validate_json(open(_path('secrets.json'), encoding='utf-8').read())
        except FileNotFoundError:
            return Secrets()


def save_secrets(sec: Secrets):
    with LOCK:
        _atomic(_path('secrets.json'), sec.model_dump_json(exclude_none=True), 0o600)


def read_json(name: str, default=None):
    try:
        return json.load(open(_path(name), encoding='utf-8'))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(name: str, data, mode: int = 0o600):
    with LOCK:
        _atomic(_path(name), json.dumps(data, indent=1, ensure_ascii=False), mode)


def remove(name: str):
    try:
        os.unlink(_path(name))
    except FileNotFoundError:
        pass


def audit(actor: str, action: str, detail: dict | None = None, ip: str | None = None, method: str | None = None):
    """Entrée du journal d'audit : acteur, méthode (local, oidc, ad, token, console, système), action, détail,
    résultat (failure pour auth.refus et les actions *.failed), adresse."""
    method = method or getattr(actor, 'method', None) or (detail or {}).get('method')
    result = 'failure' if action == 'auth.refus' or action.endswith('.failed') else 'success'
    actor = str(actor)
    with LOCK:
        p = _path('audit.jsonl')
        prev = '0' * 64
        try:
            with open(p, 'rb') as f:
                f.seek(0, 2)
                size = f.tell()
                f.seek(max(0, size - 8192))
                last = f.read().splitlines()
                if last:
                    prev = json.loads(last[-1]).get('hash', prev)
        except (FileNotFoundError, ValueError):
            pass
        e = {'ts': int(time.time()), 'actor': actor, 'method': method, 'action': action, 'detail': detail or {},
             'result': result, 'ip': ip, 'prev': prev}
        e['hash'] = hashlib.sha256(json.dumps(e, sort_keys=True).encode()).hexdigest()
        with open(p, 'a', encoding='utf-8') as f:
            f.write(json.dumps(e, ensure_ascii=False) + '\n')
        try:
            import syslog
            syslog.openlog('kassette-audit')
            syslog.syslog(syslog.LOG_INFO, f'{actor} {action} {json.dumps(detail or {}, ensure_ascii=False)}')
        except Exception:
            pass


def audit_tail(n: int = 200) -> list[dict]:
    try:
        lines = open(_path('audit.jsonl'), encoding='utf-8').read().splitlines()
    except FileNotFoundError:
        return []
    out = []
    for l in lines[-n:]:
        try:
            out.append(json.loads(l))
        except json.JSONDecodeError:
            pass
    return list(reversed(out))


def audit_verify() -> bool:
    prev = '0' * 64
    try:
        lines = open(_path('audit.jsonl'), encoding='utf-8').read().splitlines()
    except FileNotFoundError:
        return True
    for l in lines:
        e = json.loads(l)
        h = e.pop('hash')
        if e['prev'] != prev or hashlib.sha256(json.dumps(e, sort_keys=True).encode()).hexdigest() != h:
            return False
        prev = h
    return True
